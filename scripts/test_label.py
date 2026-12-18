import json
import re
import unittest
from unittest.mock import patch

import label
from label import decide


class Decide(unittest.TestCase):
    def test_official_version_and_index_companions(self):
        files = [
            "corpus/法律/××法/versions/2015-12-03.md",
            "corpus/法律/××法/README.md",
            "corpus/法律/××法/metadata.yaml",
            "corpus/INDEX.md",
            "DASHBOARD.md",
            "REGISTRY.md",
            "history/README.md",
            "history/馆藏版本.tsv",
            "dist/article_index.jsonl",
        ]
        self.assertEqual(decide("补全 3 份官方原文（20261215 批）", files), ["官方原文"])

    def test_companion_without_version_still_requires_review(self):
        self.assertEqual(decide("更正文献元数据", ["corpus/法律/××法/metadata.yaml"]),
                         ["需人工复核"])
        self.assertEqual(decide("手工更新馆藏表", ["history/馆藏版本.tsv"]),
                         ["需人工复核"])

    def test_governance_only_and_high_impact(self):
        self.assertEqual(decide("新增 issue 模板",
                                [".github/pull_request_template.md", "CONTRIBUTING.md"]),
                         ["治理"])
        self.assertEqual(decide("更新 Agent 入口与审查技能",
                                ["AGENTS.md", ".agents/skills/law-review/SKILL.md"]),
                         ["治理", "高影响基建"])
        self.assertEqual(decide("label.yml: 补定时对账",
                                [".github/workflows/label.yml"]),
                         ["治理", "工具脚本", "高影响基建"])

    def test_tool_title_prefix_and_high_impact_scripts(self):
        self.assertEqual(decide("automerge:拒绝加密 zip", ["scripts/automerge.py"]),
                         ["工具脚本", "高影响基建", "需人工复核"])
        self.assertEqual(decide("label.py: PR 按路径与标题自动打标", []),
                         ["工具脚本"])
        self.assertEqual(decide("board.py: sync 卡片", []),
                         ["工具脚本"])
        self.assertEqual(decide("数据批次直述标题", ["scripts/check.py"]),
                         ["工具脚本", "高影响基建", "需人工复核"])
        self.assertEqual(decide("locate: 修复检索排序", ["scripts/locate.py"]),
                         ["工具脚本", "需人工复核"])

    def test_mixed_data_and_nav(self):
        self.assertEqual(decide("补全官方原文及配套映射",
                                ["corpus/法律/××法/versions/2015-12-03.md",
                                 "collections/B101/book.json"]),
                         ["官方原文", "需人工复核"])

    def test_registry_and_rawdata_outside_whitelist(self):
        self.assertEqual(decide("上传原件", ["rawdata/x.zip"]),
                         ["需人工复核"])
        self.assertEqual(decide("更新收集计划", ["registry/法律/plan.json"]),
                         ["高影响基建", "需人工复核"])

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
                         ["官方原文", "高影响基建", "需人工复核"])

    def test_official_paths_align_with_automerge_versions(self):
        # 与 automerge.eligible 的版本路径正则（scripts/automerge.py）等价：均要求 corpus/<2+ 段>/versions/<日期>.md
        autover = re.compile(r"corpus/(?:[^/]+/){2,}versions/\d{4}-\d\d-\d\d.md")
        for path in ("corpus/法律/××法/versions/2015-12-03.md",
                     "corpus/法律/民法商法/××法/versions/2015-12-03.md",
                     "corpus/法律/versions/2020-01-01.md",
                     "corpus/法律/××法/versions/2020-1-1.md"):
            self.assertEqual(bool(label.OFFICIAL_PATHS.fullmatch(path)),
                             bool(autover.fullmatch(path)), path)
        self.assertEqual(decide("补全官方原文", ["corpus/法律/versions/2020-01-01.md"]), ["需人工复核"])

    def test_conventional_prefix_titles_are_not_tool_scripts(self):
        self.assertEqual(decide("fix: 修复文档错字", []), [])
        self.assertEqual(decide("ci: 调整缓存", []), [])
        self.assertEqual(decide("check.py: 收紧校验", []), ["工具脚本"])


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
                return "corpus/法律/××法/versions/2015-12-03.md\ncollections/B101/book.json"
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
                    "labels": [{"name": "治理"}, {"name": "工具脚本"}, {"name": "高影响基建"}],
                })
            return ".github/workflows/label.yml"

        with patch.object(label, "run", side_effect=fake_run), \
             patch("sys.argv", ["label.py", "12"]):
            label.main()

        self.assertEqual(len(calls), 2)

    def test_sha_matches_stacked_pr_and_dry_run_never_posts(self):
        sha = "a" * 40
        calls = []

        def fake_run(*args, input_text=None):
            calls.append((args, input_text))
            if "--slurp" in args:
                return json.dumps([[
                    {"number": 160, "title": "补全广东法规", "labels": [],
                     "base": {"ref": "work/official-sources-20261220-18"},
                     "head": {"sha": sha}},
                    {"number": 161, "title": "另一条", "labels": [],
                     "base": {"ref": "main"},
                     "head": {"sha": "b" * 40}},
                ]])
            return "corpus/地方性法规/广东省/示例/versions/2020-01-01.md"

        with patch.object(label, "run", side_effect=fake_run), \
             patch("sys.argv", ["label.py", "--sha", sha, "--dry-run"]):
            label.main()

        self.assertEqual(len(calls), 2)
        self.assertIn("pulls?state=open&per_page=100", calls[0][0][-1])
        self.assertNotIn("base=main", calls[0][0][-1])
        self.assertIn("pulls/160/files?per_page=100", calls[1][0][3])

    def test_all_open_continues_after_single_pr_error(self):
        posted = []

        def fake_run(*args, input_text=None):
            if "--slurp" in args:
                return json.dumps([[
                    {"number": 50, "title": "冲突 PR", "labels": []},
                    {"number": 51, "title": "正常 PR", "labels": []},
                ]])
            if "pulls/50/files" in args[3]:
                raise OSError("network")
            if "pulls/51/files" in args[3]:
                return "rawdata/a.zip"
            if "-X" in args:
                posted.append((args[4], json.loads(input_text)))
                return "[]"
            return ""

        with patch.object(label, "run", side_effect=fake_run), \
             patch("sys.argv", ["label.py", "--all-open"]):
            label.main()

        self.assertEqual(posted, [(f"repos/{label.REPO}/issues/51/labels", {"labels": ["需人工复核"]})])

    def test_single_pr_error_skips_without_raising(self):
        def fake_run(*args, input_text=None):
            if args[:3] == ("gh", "api", f"repos/{label.REPO}/pulls/85"):
                return json.dumps({"title": "补全官方原文", "labels": []})
            raise OSError("network")

        with patch.object(label, "run", side_effect=fake_run), \
             patch("sys.argv", ["label.py", "85"]), \
             patch("sys.stdout", new_callable=__import__("io").StringIO) as out:
            label.main()
        self.assertIn("打标跳过", out.getvalue())


if __name__ == "__main__":
    unittest.main()
