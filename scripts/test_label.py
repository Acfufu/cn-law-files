import io
import json
import re
import subprocess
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

        sub_calls = []

        def sub_run(cmd, input=None, **kw):
            sub_calls.append((tuple(cmd), input))
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with patch.object(label, "run", side_effect=fake_run), \
             patch.object(label.subprocess, "run", side_effect=sub_run), \
             patch("sys.argv", ["label.py", "85"]):
            label.main()

        self.assertEqual(calls[1][0], (
            "gh", "api", "--paginate",
            f"repos/{label.REPO}/pulls/85/files?per_page=100",
            "--jq", ".[].filename",
        ))
        # 打标之外不得有多余的写调用：唯一的 subprocess 调用就是补标签的 POST。
        self.assertEqual(len(sub_calls), 1)
        self.assertEqual(sub_calls[0][0][:6], (
            "gh", "api", "-X", "POST",
            f"repos/{label.REPO}/issues/85/labels", "--input"))
        self.assertEqual(json.loads(sub_calls[0][1]), {"labels": ["需人工复核"]})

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
             patch.object(label.subprocess, "run") as sub, \
             patch("sys.argv", ["label.py", "12"]):
            label.main()

        self.assertEqual(len(calls), 2)
        # 无需写入时连权限探针都不发起：重跑保持幂等且零副作用。
        sub.assert_not_called()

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
             patch.object(label.subprocess, "run") as sub, \
             patch("sys.argv", ["label.py", "--sha", sha, "--dry-run"]):
            label.main()

        self.assertEqual(len(calls), 2)
        self.assertIn("pulls?state=open&per_page=100", calls[0][0][-1])
        self.assertNotIn("base=main", calls[0][0][-1])
        self.assertIn("pulls/160/files?per_page=100", calls[1][0][3])
        sub.assert_not_called()

    def test_all_open_fails_job_after_single_pr_error(self):
        # 债务①：旧行为是 ⚠️ 打标跳过 后 exit 0；现在必须继续写完其余 PR 后非零退出。
        posted = []

        def fake_run(*args, input_text=None):
            if "--slurp" in args:
                return json.dumps([[
                    {"number": 50, "title": "冲突 PR", "labels": []},
                    {"number": 51, "title": "正常 PR", "labels": []},
                ]])
            if "pulls/50/files" in args[3]:
                raise OSError("network")
            return "rawdata/a.zip"

        def sub_run(cmd, input=None, **kw):
            cmd = tuple(cmd)
            if "issues/51/labels" in cmd[4]:
                posted.append((cmd[4], json.loads(input)))
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with patch.object(label, "run", side_effect=fake_run), \
             patch.object(label.subprocess, "run", side_effect=sub_run), \
             patch("sys.argv", ["label.py", "--all-open"]), \
             patch("sys.stderr", new_callable=io.StringIO) as err:
            with self.assertRaises(SystemExit) as ctx:
                label.main()

        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("[label-write-failure] pr=#50 call=pr-data", err.getvalue())
        self.assertEqual(posted, [(f"repos/{label.REPO}/issues/51/labels",
                                   {"labels": ["需人工复核"]})])

    def test_single_pr_error_fails_job(self):
        def fake_run(*args, input_text=None):
            if args[:3] == ("gh", "api", f"repos/{label.REPO}/pulls/85"):
                return json.dumps({"title": "补全官方原文", "labels": []})
            raise OSError("network")

        with patch.object(label, "run", side_effect=fake_run), \
             patch("sys.argv", ["label.py", "85"]), \
             patch("sys.stderr", new_callable=io.StringIO) as err:
            with self.assertRaises(SystemExit) as ctx:
                label.main()

        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("[label-write-failure] pr=#85 call=pr-data", err.getvalue())
        self.assertNotIn("打标跳过", err.getvalue())


class WriteFailureVisibility(unittest.TestCase):
    """债务①核心：写调用 403/500 必须让整体失败，并输出可检索的 PR/调用/状态清单。"""

    def _fail_write(self, stderr):
        def sub_run(cmd, input=None, **kw):
            cmd = tuple(cmd)
            if "POST" in cmd:
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr=stderr)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return sub_run

    def run_all_open(self, sub_run, prs=None):
        prs = prs or [{"number": 7, "title": "board.py: sync 卡片", "labels": []}]
        with patch.object(label, "open_pulls", return_value=prs), \
             patch.object(label, "pull_files", return_value=["scripts/board.py"]), \
             patch.object(label.subprocess, "run", side_effect=sub_run), \
             patch("sys.argv", ["label.py", "--all-open"]), \
             patch("sys.stderr", new_callable=io.StringIO) as err:
            with self.assertRaises(SystemExit) as ctx:
                label.main()
        return ctx.exception.code, err.getvalue()

    def test_write_500_fails_job_and_reports_status(self):
        code, log = self.run_all_open(self._fail_write("gh: Server Error (500)"))
        self.assertEqual(code, 1)
        self.assertIn("[label-write-failure] pr=#7 call=add-labels status=500", log)
        self.assertIn("汇总：1/1", log)

    def test_write_403_aborts_sweep_and_names_the_permission(self):
        calls = []

        def sub_run(cmd, input=None, **kw):
            calls.append(tuple(cmd))
            return subprocess.CompletedProcess(
                cmd, 1, stdout="",
                stderr="gh: Resource not accessible by integration (403)")

        code, log = self.run_all_open(
            sub_run, prs=[{"number": n, "title": "board.py: sync 卡片", "labels": []}
                           for n in (7, 8, 9)])
        self.assertEqual(code, 3)
        self.assertIn("[label-write-failure] pr=#7 call=add-labels status=403", log)
        self.assertIn("pull-requests: write", log)
        # 权限缺失即中断：只写过一次，其余开放 PR 不再重复撞 403。
        self.assertEqual(len([c for c in calls if "POST" in c]), 1)

    def test_http_status_extraction(self):
        self.assertEqual(label.http_status(
            "gh: Resource not accessible by integration (403)"), "403")
        self.assertEqual(label.http_status("HTTP 422: Invalid request"), "422")
        self.assertEqual(label.http_status("no code here"), "")


if __name__ == "__main__":
    unittest.main()
