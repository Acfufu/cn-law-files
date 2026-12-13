import json
from pathlib import Path
import tempfile
import unittest

from progress import bar, catalog, counts


class Coverage(unittest.TestCase):
    def setUp(self):
        self.target = {"任务": "L001", "优先级": "P0", "名称": "示例法", "文献编号": "CN-FL-示例法",
                       "目录依据": "https://example.org", "类别": "法律", "部门": "民法商法",
                       "已知版本": [{"日期": day, "依据": "https://example.org"} for day in ("2000-01-01", "2020-03-01")],
                       "独立文件": [{"文献编号": "CN-FL-示例法修正案", "名称":"示例法修正案",
                                     "日期": "2020-03-01", "依据": "https://example.org"}]}

    def test_denominators(self):
        actual = {"CN-FL-示例法修正案@2020-03-01", "CN-FL-其他@2020-03-01"}
        self.assertEqual(counts([self.target], actual), [(0,1), (0,2), (1,1)])
        actual.add("CN-FL-示例法@2000-01-01")
        self.assertEqual(counts([self.target], actual), [(1,1), (1,2), (1,1)])
        actual.add("CN-FL-示例法@2020-03-01")
        self.assertEqual(counts([self.target], actual), [(1,1), (2,2), (1,1)])
        self.assertEqual(bar(0,0), "—")

    def test_duplicate(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "a.json").write_text(json.dumps(self.target))
            self.assertEqual(list(catalog(root)), ["L001"])
            (root / "b.json").write_text(json.dumps(self.target))
            with self.assertRaises(ValueError):
                catalog(root)

    def test_card_keeps_notes_and_uses_published_registry(self):
        import board
        from unittest.mock import patch
        base = "https://github.com/lean-cn-law/cn-law-files/blob/abc/"
        md = "# 清单\n## L001\n[正文](corpus/file.md)\n## L002\n其他文献"
        old = f"[版本清单]({board.BASE}REGISTRY.md#l001) · [目录依据](https://example.org)\n个人备注"
        with patch.object(Path, "read_text", return_value=md):
            body = board.law_body("L001", self.target, base, old)
            self.assertIn(base + "REGISTRY.md#l001", body)
            self.assertIn(base + "corpus/file.md", body)
            self.assertIn("个人备注", body)
            self.assertNotIn("其他文献", body)
            self.assertEqual(board.law_body("L001", self.target, base, body), body)
            self.assertIn(board.BASE + "REGISTRY.md#l001",
                          board.law_body("L001", self.target, board.BASE, body))
