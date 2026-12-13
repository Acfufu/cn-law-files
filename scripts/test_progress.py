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
