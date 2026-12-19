import unittest
from unittest.mock import patch, MagicMock

import app
import medal


class DownloaderTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()

    def test_existing_providers(self):
        for host, name in [("youtu.be", "youtube"), ("instagram.com", "instagram"),
                           ("www.tiktok.com", "tiktok"), ("x.com", "twitter")]:
            with self.subTest(host=host), patch("app.extract_info", return_value={"height": 1080}):
                data = self.client.post("/api/info", json={"url": f"https://{host}/abc"}).get_json()
                self.assertEqual(data["platform"], name)
                self.assertTrue(data["qualities"]["1080"])
                self.assertNotIn("original", data["qualities"])

    def test_invalid(self):
        for url in ("https://medal.tv.evil.test/clips/a", "https://medal.tv/clips/",
                    "https://medal.tv/profile/a", "https://medal.tv@evil.test/clips/a"):
            for endpoint in ("info", "download"):
                response = self.client.post("/api/" + endpoint, json={"url": url, "quality": "original"})
                self.assertEqual(response.status_code, 400)

    def test_no_download(self):
        url = "https://medal.tv/clips/abc"
        with patch("medal.sync_playwright"), patch("medal.official_link", side_effect=medal.Error("missing")), \
                patch("medal.requests.get") as fetch:
            self.assertEqual(self.client.post("/api/info", json={"url": url}).status_code, 422)
            with self.assertRaises(ValueError):
                medal.medal_info(url, MagicMock())
            fetch.assert_not_called()

    def test_wrong_clip(self):
        page = MagicMock()
        page.url = "https://medal.tv/clips/abc"
        option = page.locator.return_value.filter.return_value
        option.get_attribute.return_value = "https://cdn.medal.tv/mediap/social/other.mp4"
        with self.assertRaises(ValueError):
            medal.official_link(page, page.url)

    def test_external_redirect(self):
        with patch("medal.requests.get") as fetch:
            fetch.return_value.is_redirect = True
            fetch.return_value.headers = {"Location": "https://other.example/video.mp4"}
            with self.assertRaises(ValueError):
                medal.open_download("https://cdn.medal.tv/mediap/social/abc.mp4")
            self.assertEqual(fetch.call_count, 1)
