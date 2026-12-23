import unittest
from pathlib import Path
import cast_bridge as bridge


class VideoTests(unittest.TestCase):
    def test_addresses(self):
        for value in ("127.0.0.1", "example.org", "192.168.1.2:5555", "10.0.0.1/other", "https://user@10.0.0.2"):
            self.assertIsNone(bridge.cast_url(value))
        self.assertEqual(bridge.cast_url("10.0.0.1"), "http://10.0.0.1:3342/cast")

    def test_target(self):
        direct = dict(online=True, paired=True, headsetToken="a", headsetAddress="192.168.1.1")
        self.assertIsNone(bridge.verified_address(dict(token="b"), direct))
        self.assertEqual(bridge.verified_address({}, direct), "http://192.168.1.1:3342/cast")
        status = dict(vendor="pico", online=True, endpoint="10.0.0.2:5555")
        self.assertEqual(bridge.verified_address(status, {}), "http://10.0.0.2:3342/cast")

    def test_video_only(self):
        path = Path(__file__).parent
        for file in (path/"assistant.py", path.parent.parent/"deploy/desk.py"):
            self.assertNotIn("live_frames", file.read_text(encoding="utf8"))
