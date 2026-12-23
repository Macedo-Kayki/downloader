import unittest
from online import public_link, safe_metadata
class OnlineTests(unittest.TestCase):
    def test_public_link(self):
        self.assertTrue(public_link("https://www.youtube.com/watch?v=12345678901","youtube"))
        self.assertTrue(public_link("https://medal.tv/games/valorant/clips/abcd123","medal"))
        self.assertTrue(public_link("https://www.instagram.com/reel/abc/","instagram"))
        for url, platform in [
            ("https://youtube.com/redirect?q=http://127.0.0.1","youtube"),
            ("https://youtube.com.evil.test/watch?v=12345678901","youtube"),
            ("http://youtube.com/watch?v=12345678901","youtube"),
            ("https://youtube.com:8080/watch?v=12345678901","youtube"),
            ("https://www.instagram.com/stories/abc/123","instagram"),
            ("https://a@youtube.com/watch?v=12345678901","youtube"),
        ]:
            self.assertFalse(public_link(url,platform))
    def test_duration(self):
        safe_metadata({"duration":30})
        with self.assertRaises(ValueError): safe_metadata({"duration":721})
        with self.assertRaises(ValueError): safe_metadata({"is_live":True})
if __name__ == "__main__":
    unittest.main()

class OnlineRouteTests(unittest.TestCase):
    def test_stream_and_cleanup(self):
        import app as mod
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        from threading import BoundedSemaphore
        with TemporaryDirectory() as path, patch.object(mod,"ONLINE",True), patch.object(mod,"DOWNLOAD_DIR",Path(path)), patch.object(mod,"online_slot",BoundedSemaphore(1)):
            def fixture(job_id, url, quality, platform):
                job_dir=Path(path)/job_id
                job_dir.mkdir()
                video=job_dir/"example.mp4"
                video.write_bytes(b"synthetic")
                mod.update_job(job_id,status="done",file=str(video),filename=video.name,size=video.stat().st_size)
            with patch.object(mod,"run_job",fixture):
                client=mod.app.test_client()
                body={"url":"https://www.youtube.com/watch?v=12345678901","quality":"720"}
                headers={"Origin":"http://localhost"}
                self.assertEqual(client.post("/api/download",json=body,headers=headers).status_code,400)
                self.assertEqual(client.post("/api/download",json={**body,"rights":True},headers={"Origin":"https://evil.test"}).status_code,403)
                response=client.post("/api/download",json={**body,"rights":True},headers=headers)
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.get_data(),b"synthetic")
                response.close()
                self.assertEqual(list(Path(path).iterdir()),[])
