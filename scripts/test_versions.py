from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from versions import folder_name, navigation


class Navigation(unittest.TestCase):
    def test_portable_folder(self):
        self.assertEqual(folder_name("示例法"), "示例法")
        prefix = "示例" * 60
        self.assertLessEqual(len(folder_name(prefix).encode()), 255)
        self.assertNotEqual(folder_name(prefix + "甲"), folder_name(prefix + "乙"))
        self.assertNotIn("/", folder_name("示/例"))

    def test_pages(self):
        with tempfile.TemporaryDirectory() as tmp, patch("versions.ROOT", Path(tmp)):
            root = Path(tmp)
            entries = [(root / "法律" / t, t, "机关", 1) for t in ("甲", "乙")]
            navigation({"法律": entries}, 2, 2, True, size=1)
            page = root / "索引/法律/2/README.md"
            self.assertIn("[乙](../../../", page.read_text())
            self.assertIn("2/README.md", (root / "INDEX.md").read_text())
            navigation({"法律": entries}, 2, 2, True)
            self.assertFalse(page.exists())
            navigation({"法律": entries}, 2, 2, False)
