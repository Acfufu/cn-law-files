import json
import unittest
from unittest.mock import patch

import label
from label import decide


class Decide(unittest.TestCase):
    def test_official_version_files(self):
        self.assertEqual(decide("补全 3 份官方原文（20261215 批）",
                                ["corpus/法律/××法/versions/2015-12-03.md"]),
                         ["官方原文"])

    def test_governance_only(self):
        self.assertEqual(decide("新增 issue 模板",
                                [".github/pull_request_template.md", "CONTRIBUTING.md"]),
                         ["治理"])

    def test_tool_title_prefix(self):
        self.assertEqual(decide("automerge:拒绝加密 zip", ["scripts/automerge.py"]),
                         ["工具脚本", "需人工复核"])
        self.assertEqual(decide("label.py: PR 按路径与标题自动打标", []),
                         ["工具脚本"])
        self.assertEqual(decide("board.py: sync 卡片", []),
                         ["工具脚本"])
        self.assertEqual(decide("数据批次直述标题", ["scripts/check.py"]),
                         ["工具脚本", "需人工复核"])

    def test_mixed_data_and_nav(self):
        self.assertEqual(decide("补全官方原文及配套映射",
                                ["corpus/法律/××法/versions/2015-12-03.md",
                                 "collections/B101/book.json"]),
                         ["官方原文", "需人工复核"])

    def test_registry_and_rawdata_outside_whitelist(self):
        self.assertEqual(decide("上传原件", ["rawdata/x.zip"]),
                         ["需人工复核"])

    def test_legacy_dist_paths_need_review(self):
        self.assertEqual(decide("补全 3 份官方原文（20261215 批）",
                                ["corpus/法律/××法/versions/2015-12-03.md",
                                 "dist/article_index.jsonl"]),
                         ["官方原文", "需人工复核"])
        self.assertEqual(decide("重建条级索引", ["dist/summary.json"]),
                         ["需人工复核"])

    def test_additive_with_existing(self):
        self.assertEqual(decide("纠错：更正机关", ["corpus/法律/××法/versions/2015-12-03.md",
                                                   "registry/plan.tsv"]),
                         ["官方原文", "需人工复核"])


class Main(unittest.TestCase):
    def test_uses_filename_field_and_posts_missing_labels(self):
        calls = []

        def fake_run(*args, input_text=None):
            calls.append((args, input_text))
            if args[:3] == ("gh", "api", f"repos/{label.REPO}/pulls/85"):
                return json.dumps({
                    "title": "补全 5 部法律（20261215 批）",
                    "labels": [{"name": "官方原文"}],
                })
            if args[:3] == ("gh", "api", "--paginate"):
                return "corpus/法律/××法/versions/2015-12-03.md\nhistory/馆藏版本.tsv"
            return "[]"

        with patch.object(label, "run", side_effect=fake_run), \
             patch("sys.argv", ["label.py", "85"]):
            label.main()

        self.assertEqual(calls[1][0], (
            "gh", "api", "--paginate",
            f"repos/{label.REPO}/pulls/85/files?per_page=100",
            "--jq", ".[].filename",
        ))
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[2][0], (
            "gh", "api", "-X", "POST",
            f"repos/{label.REPO}/issues/85/labels",
            "--input", "-",
        ))
        self.assertEqual(json.loads(calls[2][1]), {"labels": ["需人工复核"]})

    def test_noop_when_labels_already_present(self):
        calls = []

        def fake_run(*args, input_text=None):
            calls.append((args, input_text))
            if args[:3] == ("gh", "api", f"repos/{label.REPO}/pulls/12"):
                return json.dumps({
                    "title": "label.yml: 改用 workflow_run",
                    "labels": [{"name": "治理"}, {"name": "工具脚本"}],
                })
            return ".github/workflows/label.yml"

        with patch.object(label, "run", side_effect=fake_run), \
             patch("sys.argv", ["label.py", "12"]):
            label.main()

        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
