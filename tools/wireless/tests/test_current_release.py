import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("current_release", Path(__file__).resolve().parents[1] / "current_release.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class CurrentReleaseTest(unittest.TestCase):
    def test_selects_exact_version_and_preserves_body(self):
        text = "# 更新日志\n\n## 0.84.0 · 更新\n\n- 功能一\n\n## 0.83.9 · 旧版\n\n- 旧内容\n"
        self.assertEqual(module.current_release("0.84.0", text), "- 功能一")
        self.assertEqual(module.current_release("0.83.9", text), "- 旧内容")

    def test_linked_heading(self):
        self.assertEqual(module.current_release("0.83.7", "## [0.83.7](https://example.com) · 更新\n\n- 内容\n"), "- 内容")

    def test_missing_empty_or_duplicate_rejected(self):
        for text in ("## 0.84.1\n- 内容", "## 0.84.0\n\n## 0.83.0\n- 内容", "## 0.84.0\n- 一\n## 0.84.0\n- 二"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                module.current_release("0.84.0", text)


if __name__ == "__main__":
    unittest.main()
