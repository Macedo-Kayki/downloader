"""
Baixador de vídeos — Instagram (reels/stories), TikTok (sem marca d'água),
YouTube e Twitter/X. Backend Flask + yt-dlp + ffmpeg.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from urllib.parse import quote
from collections import defaultdict, deque
from online import public_link, safe_metadata, ensure_budget, cleanup_job, MAX_BYTES, MAX_DURATION
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp
from medal import medal_info, clip_id
from flask import Flask, Response, abort, jsonify, request, send_file, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
ONLINE = os.environ.get("DOWNLOADER_ONLINE") == "1"
DOWNLOAD_DIR = Path("/tmp/downloader-jobs") if ONLINE else BASE_DIR / "downloads"
COOKIES_FILE = BASE_DIR / "cookies.txt"
JOB_TTL_SECONDS = 30 * 60  # arquivos ficam disponíveis por 30 minutos

# Opcional: ler cookies direto do navegador (ex.: "firefox"). Necessário para
# stories do Instagram quando não existe cookies.txt.
COOKIES_FROM_BROWSER = os.environ.get("COOKIES_FROM_BROWSER", "").strip()

QUALITIES = {"mp3": None, "1080": 1080, "720": 720, "480": 480}

PLATFORMS = {
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "instagram": ("instagram.com",),
    "tiktok": ("tiktok.com",),
    "twitter": ("twitter.com", "x.com"),
}

app = Flask(__name__, static_folder="static", static_url_path="/static")

jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()
online_slot = threading.BoundedSemaphore(1)
recent = defaultdict(deque)
app.config["MAX_CONTENT_LENGTH"] = 4096 if ONLINE else None


# ----------------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------------
def detect_platform(url: str) -> str | None:
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if clip_id(url):
        return "medal"
    for name, domains in PLATFORMS.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return name
    return None


def base_opts() -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "windowsfilenames": True,
        # YouTube exige um runtime JavaScript; aceita deno ou node.
        "js_runtimes": {"deno": {}, "node": {}},
    }
    if ONLINE:
        opts.update({"socket_timeout": 15, "retries": 1, "fragment_retries": 1, "max_filesize": MAX_BYTES, "allowed_extractors": ["youtube", "Instagram", "TikTok", "Twitter"], "cachedir": False, "js_runtimes": {"node": {}}})
    elif COOKIES_FILE.exists():
        opts["cookiefile"] = str(COOKIES_FILE)
    elif COOKIES_FROM_BROWSER:
        opts["cookiesfrombrowser"] = (COOKIES_FROM_BROWSER,)
    return opts


def is_watermarked(f: dict) -> bool:
    text = f"{f.get('format_id', '')} {f.get('format_note', '')}".lower()
    return "watermark" in text


def short_side(f: dict) -> int | None:
    w, h = f.get("width"), f.get("height")
    if w and h:
        return min(w, h)
    return h or None


def video_formats(info: dict) -> list[dict]:
    """Formatos com vídeo, sem marca d'água e com resolução conhecida."""
    out = []
    for f in info.get("formats") or []:
        if f.get("vcodec") in (None, "none"):
            continue
        if is_watermarked(f):
            continue
        if (f.get("protocol") or "").startswith("mhtml"):  # storyboards
            continue
        if short_side(f):
            out.append(f)
    return out


def has_audio(f: dict) -> bool:
    return f.get("acodec") not in (None, "none")


def pick_format(info: dict, target: int) -> tuple[str, int | None]:
    """
    Escolhe o melhor formato de vídeo cuja menor dimensão seja <= target
    (assim 1080x1920 de um vídeo vertical conta como 1080p).
    Devolve (format_spec, resolução_real).
    """
    vfs = video_formats(info)
    if not vfs:
        # Sem metadados de resolução: deixa o yt-dlp filtrar por altura.
        spec = (f"bv*[height<={target}][format_note!*=watermark]+ba/"
                f"b[height<={target}][format_note!*=watermark]/b")
        return spec, None

    below = [f for f in vfs if short_side(f) <= target]
    if below:
        best_res = max(short_side(f) for f in below)
        pool = [f for f in below if short_side(f) == best_res]
    else:  # nada abaixo do alvo: usa o menor disponível
        best_res = min(short_side(f) for f in vfs)
        pool = [f for f in vfs if short_side(f) == best_res]

    def rank(f):
        vcodec = (f.get("vcodec") or "").lower()
        h264 = vcodec.startswith(("avc1", "h264"))  # mais compatível em .mp4
        return (h264, has_audio(f), f.get("tbr") or 0)

    chosen = max(pool, key=rank)
    fid = chosen["format_id"]
    if has_audio(chosen):
        return fid, best_res
    return f"{fid}+ba[ext=m4a]/{fid}+ba/{fid}", best_res


def dedupe_format_ids(info: dict) -> None:
    """IDs repetidos (comum no TikTok) impedem selecionar o formato pelo ID."""
    formats = info.get("formats") or []
    counts: dict[str, int] = {}
    for f in formats:
        counts[f.get("format_id")] = counts.get(f.get("format_id"), 0) + 1
    seen: dict[str, int] = {}
    for f in formats:
        fid = f.get("format_id")
        if fid is not None and counts[fid] > 1:
            f["format_id"] = f"{fid}-{seen.get(fid, 0)}"
            seen[fid] = seen.get(fid, 0) + 1


def audio_available(info: dict) -> bool:
    """False só quando todos os formatos declaram explicitamente não ter áudio."""
    formats = info.get("formats")
    if not formats:
        return info.get("acodec") != "none"
    return any(f.get("acodec") != "none" for f in formats)


def probe_streams(path: Path) -> dict:
    """Devolve {'video': (codec, pix_fmt), 'audio': (codec, profile)} do arquivo."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,profile,pix_fmt", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=20 if ONLINE else None)
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe não conseguiu ler o arquivo: {out.stderr.strip()[:200]}")
    result = {}
    for s in json.loads(out.stdout or "{}").get("streams", []):
        kind = s.get("codec_type")
        if kind == "video" and "video" not in result:
            result["video"] = (s.get("codec_name"), s.get("pix_fmt"))
        elif kind == "audio" and "audio" not in result:
            result["audio"] = (s.get("codec_name"), s.get("profile"))
    return result


def needs_conversion(path: Path) -> tuple[bool, bool]:
    """
    (converter_vídeo, converter_áudio). O padrão aceito por Twitter/X, WhatsApp,
    Instagram e qualquer player é H.264 (yuv420p) + AAC-LC. O Instagram e o
    YouTube às vezes entregam VP9/AV1/HEVC e HE-AAC/Opus, que são recusados.
    """
    s = probe_streams(path)
    v, a = s.get("video"), s.get("audio")
    bad_video = bool(v) and (v[0] != "h264" or v[1] != "yuv420p")
    bad_audio = bool(a) and not (a[0] == "aac" and a[1] == "LC")
    return bad_video, bad_audio


def make_compatible(path: Path, convert_video: bool, convert_audio: bool) -> Path:
    """Converte só o que for preciso; o que já está compatível é copiado sem perda."""
    out = path.with_name(path.stem + ".conv.mp4")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(path), "-map", "0:v:0", "-map", "0:a:0?"]
    if convert_video:
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-profile:v", "high", "-pix_fmt", "yuv420p"]
    else:
        cmd += ["-c:v", "copy"]
    if convert_audio:
        cmd += ["-c:a", "aac", "-profile:a", "aac_low", "-b:a", "192k", "-ar", "48000"]
    else:
        cmd += ["-c:a", "copy"]
    cmd += ["-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=100 if ONLINE else None)
    path.unlink()
    final = path.with_suffix(".mp4")
    out.rename(final)
    return final


def available_qualities(info: dict) -> dict:
    vfs = video_formats(info)
    sides = [short_side(f) for f in vfs]
    max_res = max(sides) if sides else (info.get("height") or 0)
    has_video = bool(vfs) or bool(info.get("height"))
    return {
        "mp3": audio_available(info),
        "1080": max_res >= 1080,
        "720": has_video,
        "480": has_video,
        "max_resolution": max_res or None,
    }


def friendly_error(exc: Exception, platform: str | None) -> str:
    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(exc))
    msg = msg.replace("ERROR: ", "")
    low = msg.lower()
    if ONLINE:
        if "login" in low or "cookies" in low or "sign in" in low or "bot" in low or "private" in low:
            return "A plataforma exige login ou bloqueia este acesso. Use a opção oficial; a versão online não usa contas nem cookies."
        if isinstance(exc, ValueError):
            return msg[:220]
        return "A plataforma não entregou o arquivo ou o processamento excedeu o limite. Confira o link e tente um vídeo menor."
    if platform == "instagram" and ("login" in low or "cookies" in low or "story" in low):
        return ("O Instagram exigiu login para este conteúdo (stories sempre exigem). "
                "Coloque um arquivo cookies.txt da sua conta na pasta do projeto "
                "ou defina COOKIES_FROM_BROWSER=firefox. Veja o README.")
    if "private" in low:
        return "Este conteúdo é privado e não pode ser baixado."
    if "unsupported url" in low:
        return "Link não suportado. Verifique se é um link de vídeo válido."
    if "sign in to confirm" in low:
        return ("O YouTube pediu confirmação de que você não é um robô. "
                "Adicione um cookies.txt (veja o README) e tente de novo.")
    return msg[:400]


def extract_info(url: str) -> dict:
    with yt_dlp.YoutubeDL(base_opts()) as ydl:
        info = ydl.extract_info(url, download=False)
    if info.get("_type") == "playlist":
        entries = [e for e in (info.get("entries") or []) if e]
        if not entries:
            raise yt_dlp.utils.DownloadError("Nenhum vídeo encontrado no link.")
        info = entries[0]
    return info


# ----------------------------------------------------------------------------
# Trabalhos de download (rodam em threads, com progresso)
# ----------------------------------------------------------------------------
def update_job(job_id: str, **fields):
    with jobs_lock:
        if job_id in jobs:
            jobs[job_id].update(fields)


def run_job(job_id: str, url: str, quality: str, platform: str):
    job_dir = DOWNLOAD_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    stage = {"n": 0}
    started = time.monotonic()

    def hook(d):
        if ONLINE: ensure_budget(job_dir, started)
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            pct = (done / total * 100) if total else None
            update_job(job_id, status="downloading", progress=pct,
                       speed=d.get("speed"), eta=d.get("eta"),
                       stage=stage["n"] + 1)
        elif d["status"] == "finished":
            stage["n"] += 1
            update_job(job_id, status="processing", progress=100)

    def pp_hook(d):
        if d["status"] == "started":
            update_job(job_id, status="processing")

    try:
        update_job(job_id, status="analyzing")
        if platform == "medal":
            final = job_dir / f"Medal-{clip_id(url)}.mp4"
            def medal_progress(pct):
                if ONLINE: ensure_budget(job_dir, started)
                update_job(job_id, status="downloading", progress=pct)
            medal_info(url, final, medal_progress)
            if ONLINE: ensure_budget(job_dir, started)
            if "video" not in probe_streams(final):
                raise ValueError("Arquivo do Medal sem vídeo.")
            update_job(job_id, status="done", progress=100, file=str(final),
                       filename=final.name, size=final.stat().st_size, resolution=None)
            return
        opts = base_opts()
        opts.update({
            "outtmpl": str(job_dir / "%(title).80B [%(id)s].%(ext)s"),
            "progress_hooks": [hook],
            "postprocessor_hooks": [pp_hook],
        })

        if quality == "mp3":
            opts["postprocessors"] = [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                 "preferredquality": "192"},
                {"key": "FFmpegMetadata"},
            ]
        else:
            opts["merge_output_format"] = "mp4"
            opts["postprocessors"] = [
                {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"},
            ]

        resolution = None
        # Análise e download na MESMA instância: o YouTube amarra os links
        # dos formatos à sessão que os extraiu (senão dá HTTP 403).
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False, process=False)
            if info.get("_type") in ("url", "url_transparent"):
                if ONLINE and not public_link(info["url"],detect_platform(info["url"])):
                    raise ValueError("Destino não suportado na versão online.")
                info = ydl.extract_info(info["url"], download=False, process=False)
            if info.get("_type") == "playlist":
                entries = [e for e in (info.get("entries") or []) if e]
                if not entries:
                    raise yt_dlp.utils.DownloadError("Nenhum vídeo encontrado no link.")
                info = entries[0]

            if ONLINE: safe_metadata(info)
            dedupe_format_ids(info)
            if quality == "mp3":
                if not audio_available(info):
                    raise yt_dlp.utils.DownloadError("Este vídeo não possui áudio.")
                spec = "ba[ext=m4a]/ba/b"
            else:
                target = QUALITIES[quality]
                if target == 1080 and not available_qualities(info)["1080"]:
                    raise yt_dlp.utils.DownloadError(
                        "Este vídeo não possui versão em 1080p. Escolha 720p ou 480p.")
                spec, resolution = pick_format(info, target)
            # o yt-dlp monta o seletor na criação da instância; refaz com o escolhido
            ydl.params["format"] = spec
            ydl.format_selector = ydl.build_format_selector(spec)
            ydl.process_ie_result(info, download=True)

        files = [p for p in job_dir.iterdir()
                 if p.is_file() and not p.name.endswith((".part", ".ytdl"))]
        if not files:
            raise RuntimeError("O download terminou sem gerar arquivo.")
        final = max(files, key=lambda p: p.stat().st_size)
        if quality != "mp3":
            conv_video, conv_audio = needs_conversion(final)
            if conv_video or conv_audio:
                update_job(job_id, status="converting")
                final = make_compatible(final, conv_video, conv_audio)
        if ONLINE: ensure_budget(job_dir, started)
        update_job(job_id, status="done", progress=100, file=str(final),
                   filename=final.name, size=final.stat().st_size,
                   resolution=resolution)
    except Exception as exc:  # noqa: BLE001
        update_job(job_id, status="error", error=friendly_error(exc, platform))


def cleanup_loop():
    while True:
        time.sleep(60)
        now = time.time()
        with jobs_lock:
            expired = [j for j, v in jobs.items() if now - v["created"] > JOB_TTL_SECONDS]
            for j in expired:
                jobs.pop(j, None)
        for j in expired:
            shutil.rmtree(DOWNLOAD_DIR / j, ignore_errors=True)


# ----------------------------------------------------------------------------
# Rotas
# ----------------------------------------------------------------------------
@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/config")
def api_config():
    return jsonify(online=ONLINE, max_bytes=MAX_BYTES if ONLINE else None, max_duration=MAX_DURATION if ONLINE else None)

def online_validate(url, platform):
    if not ONLINE:
        return None
    # Only calls originating in the browser UI, no cookies or browser accounts.
    if request.headers.get("Origin") != "https://" + request.host and request.headers.get("Origin") != "http://" + request.host:
        return jsonify(error="Origem inválida."), 403
    if not public_link(url, platform):
        return jsonify(error="Use um link HTTPS direto para um vídeo público. Stories e links de redirecionamento não são aceitos online."), 400
    key = request.headers.get("x-vercel-forwarded-for", request.remote_addr or "local")
    now = time.monotonic()
    with jobs_lock:
        for k in list(recent):
            if not recent[k] or now - recent[k][-1] > 60:
                recent.pop(k)
        if len(recent) > 3000:
            return jsonify(error="Servidor ocupado."), 429
        times = recent[key]
        if len(times) >= 8:
            return jsonify(error="Aguarde um minuto antes de tentar novamente."), 429
        times.append(now)
    return None

@app.post("/api/info")
def api_info():
    data = request.get_json(silent=True) or {}
    url = data.get("url") if isinstance(data,dict) else None
    url = url.strip() if isinstance(url,str) else ""
    platform = detect_platform(url)
    if not platform:
        return jsonify(error="Cole um link do YouTube, Instagram, TikTok, Twitter/X ou Medal."), 400
    rejected = online_validate(url, platform)
    if rejected: return rejected
    try:
        if platform == "medal":
            return jsonify(medal_info(url))
        info = extract_info(url)
        if ONLINE: safe_metadata(info)
    except Exception as exc:  # noqa: BLE001
        return jsonify(error=friendly_error(exc, platform)), 422

    return jsonify(
        platform=platform,
        title=info.get("title") or info.get("description") or "Sem título",
        uploader=info.get("uploader") or info.get("channel") or info.get("uploader_id"),
        duration=info.get("duration"),
        thumbnail=info.get("thumbnail"),
        qualities=available_qualities(info),
    )


@app.post("/api/download")
def api_download():
    data = request.get_json(silent=True) or {}
    if not isinstance(data,dict): return jsonify(error="Pedido inválido."), 400
    url = data.get("url")
    url = url.strip() if isinstance(url,str) else ""
    quality = str(data.get("quality") or "")
    platform = detect_platform(url)
    if not platform:
        return jsonify(error="Link inválido."), 400
    if quality not in (("original",) if platform == "medal" else QUALITIES):
        return jsonify(error="Qualidade inválida."), 400

    rejected = online_validate(url, platform)
    if rejected: return rejected
    if ONLINE:
        if data.get("rights") is not True:
            return jsonify(error="Confirme que possui permissão para baixar este conteúdo."), 400
        if not online_slot.acquire(blocking=False):
            return jsonify(error="Servidor ocupado. Tente novamente em instantes."), 429
    job_id = uuid.uuid4().hex
    with jobs_lock:
        jobs[job_id] = {"status": "queued", "progress": 0, "created": time.time()}
    if ONLINE:
        job_dir = DOWNLOAD_DIR / job_id
        cleaned = False
        def cleanup():
            nonlocal cleaned
            if cleaned:return
            cleaned = True
            cleanup_job(job_dir)
            with jobs_lock: jobs.pop(job_id, None)
            online_slot.release()
        try:
            run_job(job_id, url, quality, platform)
            with jobs_lock: job = dict(jobs.get(job_id) or {})
            if job.get("status") != "done":
                cleanup()
                return jsonify(error=job.get("error", "Download indisponível.")), 422
            path = Path(job["file"])
            def stream():
                try:
                    with path.open("rb") as src:
                        while block := src.read(128*1024): yield block
                finally:
                    cleanup()
            response = Response(stream(), mimetype="audio/mpeg" if quality=="mp3" else "video/mp4",
                headers={"Content-Disposition": "attachment; filename*=UTF-8''"+quote(job["filename"]), "Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-File-Size":str(job["size"])})
            response.call_on_close(cleanup)
            return response
        except Exception:
            cleanup()
            return jsonify(error="Não foi possível preparar o arquivo."), 422
    threading.Thread(target=run_job, args=(job_id, url, quality, platform),
                     daemon=True).start()
    return jsonify(job_id=job_id)


@app.get("/api/jobs/<job_id>")
def api_job(job_id):
    if ONLINE: abort(404)
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return jsonify(error="Download não encontrado ou expirado."), 404
        public = {k: v for k, v in job.items() if k not in ("file", "created")}
    return jsonify(public)


@app.get("/api/jobs/<job_id>/file")
def api_job_file(job_id):
    if ONLINE: abort(404)
    with jobs_lock:
        job = dict(jobs.get(job_id) or {})
    if job.get("status") != "done":
        abort(404)
    return send_file(job["file"], as_attachment=True, download_name=job["filename"])


if __name__ == "__main__":
    shutil.rmtree(DOWNLOAD_DIR, ignore_errors=True)
    DOWNLOAD_DIR.mkdir(exist_ok=True)
    if not ONLINE: threading.Thread(target=cleanup_loop, daemon=True).start()

    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8765"))
    print(f"\n  Baixador rodando em http://{host}:{port}\n")
    from waitress import serve
    serve(app, host=host, port=port, threads=8)
