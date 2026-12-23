"""Bounded, credential-free operation for the online deployment."""
from urllib.parse import urlsplit, parse_qs
import re
from pathlib import Path
import time
import os

MAX_BYTES = 100_000_000
MAX_DURATION = 12 * 60
MAX_URL = 1500

def public_link(url, platform):
    # Do not expose the generic extractor, redirects, user profiles or
    # login-protected stories as an arbitrary network proxy.
    if not isinstance(url, str) or len(url) > MAX_URL:
        return False
    try:
        p = urlsplit(url)
        if p.scheme != 'https' or p.username or p.password or p.port not in (None, 443):
            return False
        host, path = p.hostname, p.path
    except ValueError:
        return False
    if platform == 'youtube':
        if host == 'youtu.be':
            return bool(re.fullmatch(r'/[A-Za-z0-9_-]{11}/?', path))
        if host in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
            if path == '/watch':
                return bool(re.fullmatch(r'[A-Za-z0-9_-]{11}', parse_qs(p.query).get('v', [''])[0]))
            return bool(re.fullmatch(r'/(?:shorts|live)/[A-Za-z0-9_-]{11}/?', path))
    if platform == 'instagram' and host in ('instagram.com', 'www.instagram.com'):
        return bool(re.fullmatch(r'/(?:reel|p|tv)/[\w-]+/?', path, re.ASCII))
    if platform == 'tiktok' and host in ('tiktok.com', 'www.tiktok.com'):
        return bool(re.fullmatch(r'/@[\w.-]+/video/\d+/?', path, re.ASCII))
    if platform == 'twitter' and host in ('twitter.com','www.twitter.com','x.com','www.x.com'):
        return bool(re.fullmatch(r'/(?:[\w]+/status|i/web/status)/\d+/?',path,re.ASCII))
    if platform == 'medal' and host in ('medal.tv','www.medal.tv'):
        return bool(re.fullmatch(r'/(?:games/[\w-]+/)?clips/[\w-]+/?',path,re.ASCII))
    return False

def safe_metadata(info):
    duration = info.get('duration')
    if info.get('is_live') or info.get('live_status') in ('is_live','is_upcoming'):
        raise ValueError('Transmissões ao vivo não são suportadas.')
    if duration is not None and (duration <= 0 or duration > MAX_DURATION):
        raise ValueError('A versão online aceita vídeos de até 12 minutos.')

def ensure_budget(directory, started):
    if time.monotonic() - started > 200:
        raise ValueError('O processamento demorou demais. Tente um vídeo menor.')
    if sum(p.stat().st_size for p in directory.iterdir() if p.is_file()) > MAX_BYTES:
        raise ValueError('A versão online aceita arquivos de até 100 MB.')

def cleanup_job(directory):
    import shutil
    shutil.rmtree(directory, ignore_errors=True)
