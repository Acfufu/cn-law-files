import unittest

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

    def test_generated_dist_not_review_signal(self):
        self.assertEqual(decide("补全 3 份官方原文（20261215 批）",
                                ["corpus/法律/××法/versions/2015-12-03.md",
                                 "dist/article_index.jsonl"]),
                         ["官方原文"])
        self.assertEqual(decide("重建条级索引", ["dist/summary.json"]),
                         [])

    def test_additive_with_existing(self):
        self.assertEqual(decide("纠错：更正机关", ["corpus/法律/××法/versions/2015-12-03.md",
                                                   "registry/plan.tsv"]),
                         ["官方原文", "需人工复核"])


if __name__ == "__main__":
    unittest.main()
