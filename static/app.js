const $ = (id) => document.getElementById(id);
const form = $("form"), input = $("url"), go = $("go"), msg = $("msg");
const result = $("result"), progress = $("progress"), fill = $("fill"), statusEl = $("pstatus");
const opts = [...document.querySelectorAll(".opt")];

const NAMES = { youtube: "YouTube", instagram: "Instagram", tiktok: "TikTok", twitter: "Twitter", medal: "Medal" };
let current = null;
let busy = false;
let online = false;
const config = fetch("/api/config").then(r=>r.json()).then(v=>{
  online=!!v.online;
  $("online-notice").hidden=!online;
}).catch(()=>{});

const medalClean = $("medal-clean"), medalLocal = $("medal-local");
const medalClip = (value) => /^https:\/\/(?:www\.)?medal\.tv\/(?:games\/[\w-]+\/)?clips\/[\w-]+\/?(?:[?#]\S*)?$/.test(value || "");
function updateMedalClean(url) {
  const isClip = medalClip(url);
  medalClean.hidden = !isClip;
  medalClean.open = false;
  $("medal-copy-status").textContent = "";
  if (isClip) {
    const clean = new URL(url);
    clean.search = clean.hash = "";
    $("medal-open").href = clean.href;
  }
}

medalLocal.addEventListener("change", () => {
  const video = medalLocal.files[0];
  medalLocal.value = "";
  if (!video) return;
  if (!video.size || !/\.(mp4|m4v|mov|mkv|webm|avi)$/i.test(video.name)) {
    $("medal-copy-status").textContent = "Escolha um arquivo de vídeo válido."; return;
  }
  const href = URL.createObjectURL(video);
  saveFile(href, video.name);
  setTimeout(() => URL.revokeObjectURL(href), 60_000);
  $("medal-copy-status").textContent = "Cópia enviada para os downloads do navegador. O arquivo não foi alterado.";
});

const duration = (s) => {
  if (!s) return "";
  s = Math.round(s);
  const m = Math.floor(s / 60), sec = String(s % 60).padStart(2, "0");
  return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
};

const size = (b) => {
  if (!b) return "";
  if (b < 1024 * 1024) return `${Math.round(b / 1024)} KB`;
  return `${(b / 1024 / 1024).toFixed(1).replace(".", ",")} MB`;
};

function error(text) {
  msg.textContent = text || "";
  msg.hidden = !text;
}

function setBusy(on) {
  busy = on;
  go.disabled = on;
  opts.forEach((b) => (b.disabled = on || b.dataset.off === "1"));
}

function setStatus(pct, text, kind = "") {
  fill.classList.toggle("wait", pct == null);
  fill.classList.toggle("done", kind === "ok");
  fill.style.width = pct == null ? "" : `${pct}%`;
  statusEl.className = "status" + (kind ? " " + kind : "");
  statusEl.textContent = text;
  $("ppct").textContent = pct != null && !kind ? `${Math.round(pct)}%` : "";
}

function setActive(quality) {
  opts.forEach((b) => b.classList.toggle("active", b.dataset.q === quality));
}

// colar um link já faz a busca
input.addEventListener("paste", () => setTimeout(() => form.requestSubmit(), 0));

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (busy || !input.value.trim()) return;
  error("");
  result.hidden = true;
  updateMedalClean(input.value.trim());
  progress.hidden = true;
  go.textContent = "Buscando…";
  setBusy(true);
  try {
    const url = input.value.trim();
    const res = await fetch("/api/info", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Não consegui ler esse link.");
    current = { url, info: data };
    show(data);
  } catch (err) {
    error(err.message);
  } finally {
    go.textContent = "Buscar";
    setBusy(false);
  }
});

function show(info) {
  $("title").textContent = info.title;
  $("meta").textContent = [NAMES[info.platform], info.uploader, duration(info.duration)]
    .filter(Boolean).join(" · ");
  const thumb = $("thumb");
  thumb.hidden = !info.thumbnail;
  if (info.thumbnail) thumb.src = info.thumbnail;

  const q = info.qualities;
  opts.forEach((b) => {
    b.style.display = (b.dataset.q === "original") === (info.platform === "medal") ? "" : "none";
    const ok = !!q[b.dataset.q];
    b.dataset.off = ok ? "0" : "1";
    b.disabled = !ok;
    b.title = ok ? "" : b.dataset.q === "mp3" ? "esse vídeo não tem áudio" : "não disponível nesse vídeo";
  });
  result.hidden = false;
  updateMedalClean(info.platform === "medal" ? current.url : "");
}

opts.forEach((b) => b.addEventListener("click", () => download(b.dataset.q)));

async function download(quality) {
  if (!current || busy) return;
  await config;
  if(online&&!$("media-rights").checked){error("Confirme que você tem autorização para baixar o conteúdo.");return;}
  setBusy(true);
  setActive(quality);
  progress.hidden = false;
  setStatus(null, "Começando…");
  try {
    const res = await fetch("/api/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: current.url, quality, rights: online && $("media-rights").checked }),
    });
    if(online){
      if(!res.ok){const data=await res.json().catch(()=>({}));throw new Error(data.error||"O servidor não conseguiu preparar o arquivo.")}
      const total=Number(res.headers.get("X-File-Size"))||0;
      const disposition=res.headers.get("Content-Disposition")||"";
      const encoded=disposition.match(/filename\*=UTF-8''(.+)$/i);
      let filename="video."+ (quality==="mp3"?"mp3":"mp4");
      if(encoded){try{filename=decodeURIComponent(encoded[1]);}catch{}}
      const reader=res.body?.getReader();let bytes=0,blob;
      if(reader){
        const parts=[];
        for(;;){const {value,done}=await reader.read();if(done)break;parts.push(value);bytes+=value.byteLength;setStatus(total?Math.min(100,100*bytes/total):null,"Recebendo arquivo…");}
        if(total&&bytes!==total)throw new Error("Download incompleto. Tente novamente.");
        blob=new Blob(parts,{type:res.headers.get("Content-Type")||"application/octet-stream"});
      }else blob=await res.blob();
      if(!blob.size)throw new Error("Arquivo vazio.");
      const href=URL.createObjectURL(blob);saveFile(href,filename);setTimeout(()=>URL.revokeObjectURL(href),60000);
      addHistory({url:current.url,info:current.info,quality,size:blob.size,at:Date.now()});
      setStatus(100,"Pronto · "+size(blob.size),"ok");
    }else{
      const data = await res.json();
      if (!res.ok) throw new Error(data.error);
      await poll(data.job_id, quality);
    }
  } catch (err) {
    setStatus(0, err.message || "Deu erro no download.", "err");
  } finally {
    setActive(null);
    setBusy(false);
  }
}

async function poll(id, quality) {
  for (;;) {
    await new Promise((r) => setTimeout(r, 700));
    const res = await fetch(`/api/jobs/${id}`);
    const job = await res.json();
    if (!res.ok) throw new Error(job.error);

    switch (job.status) {
      case "error":
        throw new Error(job.error);
      case "done": {
        const file = `/api/jobs/${id}/file`;
        addHistory({
          url: current.url,
          info: current.info,
          quality,
          resolution: job.resolution,
          size: job.size,
          jobId: id,
          at: Date.now(),
        });
        const parts = [job.resolution ? `${job.resolution}p` : null, size(job.size)].filter(Boolean);
        setStatus(100, `Pronto · ${parts.join(" · ")} · `, "ok");
        const a = document.createElement("a");
        a.href = file;
        a.textContent = "baixar de novo";
        statusEl.append(a);
        const auto = Object.assign(document.createElement("a"), { href: file, download: job.filename });
        document.body.append(auto);
        auto.click();
        auto.remove();
        return;
      }
      case "downloading": {
        const speed = job.speed ? ` · ${size(job.speed)}/s` : "";
        setStatus(job.progress, `Baixando${speed}`);
        break;
      }
      case "processing":
        setStatus(null, quality === "mp3" ? "Convertendo para MP3…" : "Juntando vídeo e áudio…");
        break;
      case "converting":
        setStatus(null, "Convertendo para H.264…");
        break;
      default:
        setStatus(null, "Analisando…");
    }
  }
}

// ---------------------------------------------------------------------------
// Histórico (guardado no navegador)
// ---------------------------------------------------------------------------
const HIST_KEY = "downloader.history";
const HIST_MAX = 50;
const histSection = $("history"), histList = $("hist-list");

const ICONS = {
  download: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.5v8M4.5 7 8 10.5 11.5 7M3 13.5h10"/></svg>',
  open: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M9.5 2.5h4v4M13.5 2.5 7.5 8.5M12 9.5v3a1 1 0 0 1-1 1H3.5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h3"/></svg>',
  remove: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="m4 4 8 8M12 4l-8 8"/></svg>',
};

function loadHistory() {
  try {
    return JSON.parse(localStorage.getItem(HIST_KEY)) || [];
  } catch {
    return [];
  }
}

function saveHistory(list) {
  localStorage.setItem(HIST_KEY, JSON.stringify(list.slice(0, HIST_MAX)));
  renderHistory();
}

function addHistory(entry) {
  // o mesmo link no mesmo formato aparece uma vez só, no topo
  const list = loadHistory().filter((e) => !(e.url === entry.url && e.quality === entry.quality));
  saveHistory([entry, ...list]);
}

function ago(ts) {
  const s = (Date.now() - ts) / 1000;
  if (s < 60) return "agora";
  if (s < 3600) return `há ${Math.floor(s / 60)} min`;
  if (s < 86400) return `há ${Math.floor(s / 3600)} h`;
  if (s < 172800) return "ontem";
  return new Date(ts).toLocaleDateString("pt-BR", { day: "numeric", month: "short" });
}

const qualityLabel = (q) => (q === "original" ? "MP4" : q === "mp3" ? "MP3" : `${q}p`);

function renderHistory() {
  const list = loadHistory();
  histSection.hidden = list.length === 0;
  histList.replaceChildren(
    ...list.map((e, i) => {
      const li = document.createElement("li");
      li.className = "h-item";

      const thumb = document.createElement("div");
      thumb.className = "h-thumb";
      thumb.textContent = (NAMES[e.info.platform] || "?")[0];
      if (e.info.thumbnail) {
        const img = new Image();
        img.referrerPolicy = "no-referrer";
        img.alt = "";
        img.loading = "lazy";
        img.onerror = () => img.remove(); // links de capa do Instagram/TikTok expiram
        img.src = e.info.thumbnail;
        thumb.append(img);
      }

      const info = document.createElement("div");
      info.className = "h-info";
      const title = document.createElement("p");
      title.className = "h-title";
      title.textContent = e.info.title;
      title.title = e.info.title;
      const meta = document.createElement("p");
      meta.className = "h-meta";
      const tag = document.createElement("span");
      tag.className = "tag";
      tag.textContent = qualityLabel(e.quality);
      meta.append(tag, ` ${[NAMES[e.info.platform], size(e.size), ago(e.at)].filter(Boolean).join(" · ")}`);
      info.append(title, meta);

      const actions = document.createElement("div");
      actions.className = "h-actions";
      const again = button("download", "Baixar de novo", () => redownload(e));
      const open = document.createElement("a");
      open.className = "h-btn";
      open.href = e.url;
      open.target = "_blank";
      open.rel = "noopener noreferrer";
      open.title = "Abrir o post original";
      open.setAttribute("aria-label", open.title);
      open.innerHTML = ICONS.open;
      const del = button("remove", "Remover do histórico", () => {
        const l = loadHistory();
        l.splice(i, 1);
        saveHistory(l);
      });
      del.classList.add("del");
      actions.append(again, open, del);

      li.append(thumb, info, actions);
      return li;
    })
  );
}

function button(icon, label, onClick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "h-btn";
  b.title = label;
  b.setAttribute("aria-label", label);
  b.innerHTML = ICONS[icon];
  b.addEventListener("click", onClick);
  return b;
}

function saveFile(href, filename) {
  const a = Object.assign(document.createElement("a"), { href, download: filename || "" });
  document.body.append(a);
  a.click();
  a.remove();
}

async function redownload(entry) {
  if (busy) return;
  // se o arquivo ainda está no servidor (fica 30 min), baixa direto
  try {
    if(!entry.jobId)throw Error();
    const res = await fetch(`/api/jobs/${entry.jobId}`);
    if (res.ok && (await res.json()).status === "done") {
      saveFile(`/api/jobs/${entry.jobId}/file`);
      return;
    }
  } catch { /* servidor reiniciou ou arquivo expirou: baixa de novo */ }

  input.value = entry.url;
  error("");
  current = { url: entry.url, info: entry.info };
  show(entry.info);
  window.scrollTo({ top: 0, behavior: "smooth" });
  download(entry.quality);
}

$("clear").addEventListener("click", () => {
  if (confirm("Apagar todo o histórico?")) saveHistory([]);
});

// mantém o "há X min" atualizado
setInterval(renderHistory, 60_000);
renderHistory();
