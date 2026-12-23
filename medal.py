"""Use only the download action in Medal's public clip menu."""
import os
import re
from urllib.parse import urljoin, urlsplit

import requests
from playwright.sync_api import Error, sync_playwright


def clip_id(url):
    match = re.fullmatch(
        r"https://(?:www\.)?medal\.tv/(?:games/[\w-]+/)?clips/([\w-]+)/?(?:[?#]\S*)?",
        url, re.ASCII)
    return match[1] if match else None


def official_link(page, url):
    page.set_default_timeout(12000)
    page.goto(url.split("?")[0].split("#")[0], wait_until="domcontentloaded", timeout=30000)
    web = page.get_by_text("Open on web", exact=True).first
    try:
        web.click(timeout=5000)
    except Error:
        if web.is_visible():
            raise
    if clip_id(page.url) != clip_id(url):
        raise ValueError("O Medal não abriu o clipe solicitado.")
    page.locator('[aria-label="Clip Options"]').first.click()
    option = page.locator('a[href^="https://cdn.medal.tv/"]:visible').filter(
        has_text=re.compile("Download", re.I))
    option.wait_for(state="visible")
    link = option.get_attribute("href")
    if (not option.is_enabled() or not link or
            urlsplit(link).netloc != "cdn.medal.tv" or
            urlsplit(link).path != f"/mediap/social/{clip_id(url)}.mp4"):
        raise ValueError("O Medal não oferece download para este clipe.")
    return page.title().split(" - Clipped")[0], link


def open_download(link):
    # The official CDN can redirect the signed download to another CDN path.
    for _ in range(4):
        parts = urlsplit(link)
        if parts.scheme != "https" or parts.netloc != "cdn.medal.tv":
            raise ValueError("Destino de download inesperado.")
        response = requests.get(link, stream=True, allow_redirects=False, timeout=30)
        if not response.is_redirect:
            return response
        response.close()
        link = urljoin(link, response.headers["Location"])
    raise ValueError("Redirecionamentos demais no Medal.")


def medal_info(url, destination=None, progress=None):
    if not clip_id(url):
        raise ValueError("Link de clipe inválido.")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ["MEDAL_CHROME_PATH"]) if os.environ.get("MEDAL_CHROME_PATH") else pw.chromium.launch(channel="msedge")
            try:
                title, link = official_link(browser.new_page(locale="en-US"), url)
            finally:
                browser.close()
    except Error:
        raise ValueError("Download indisponível no Medal. Confira se o menu oficial oferece download para o clipe.") from None
    if destination:
        try:
            with open_download(link) as response:
                mime = response.headers.get("Content-Type", "").split(";")[0]
                if response.status_code != 200 or mime not in ("video/mp4", "application/octet-stream"):
                    raise ValueError("O Medal recusou o download.")
                total = int(response.headers.get("Content-Length") or 0)
                with destination.open("wb") as output:
                    for chunk in response.iter_content(262144):
                        output.write(chunk)
                        progress(output.tell() * 100 / total if total else None)
        except requests.RequestException:
            raise ValueError("Falha ao baixar o arquivo do Medal.") from None
    return {"title": title, "platform": "medal", "qualities": {"original": True}}
