import io
import json
import unittest

from internet_backend import RELEASE_URL, latest_release


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def geturl(self):
        return RELEASE_URL


class ReleaseTests(unittest.TestCase):
    def payload(self):
        return {
            "tag_name": "v3.0.1",
            "html_url": "https://github.com/ludufre/sd2snes/releases/tag/v3.0.1",
            "assets": [{
                "name": "sd2snes_firmware_v3.0.1.zip",
                "browser_download_url": "https://github.com/ludufre/sd2snes/releases/download/v3.0.1/sd2snes_firmware_v3.0.1.zip",
                "digest": "sha256:" + "a" * 64,
            }],
        }

    def check(self, data):
        def fake_open(request, timeout):
            self.assertEqual(request.full_url, RELEASE_URL)
            self.assertEqual(timeout, 8)
            return FakeResponse(json.dumps(data).encode())
        return latest_release(opener=fake_open)

    def test_release(self):
        self.assertEqual(self.check(self.payload()).version, "v3.0.1")

    def test_reject_noncanonical_archive(self):
        data = self.payload()
        data["assets"][0]["browser_download_url"] = "https://example.com/file.zip"
        with self.assertRaises(ValueError):
            self.check(data)

    def test_require_checksum(self):
        data = self.payload()
        data["assets"][0]["digest"] = ""
        with self.assertRaises(ValueError):
            self.check(data)


if __name__ == "__main__":
    unittest.main()
