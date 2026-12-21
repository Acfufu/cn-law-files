import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import prereview as pre


SAMPLE_OFFICIAL = """---
名称: "示例法"
版本: "2020-01-01"
日期依据: "公布日期"
公布日期: "2020-01-01"
来源: "https://flk.npc.gov.cn/detail?id=ab12"
获取方式: "官方原文"
获取日期: "2026-12-22"
校对状态: "机器校验"
---
# 示例法

2020年1月1日通过

### 第一条

正文内容。
"""


def make_pr(**overrides):
    base = {
        "number": 200,
        "title": "补全示例法官方原文",
        "body": "核对国家法律法规数据库同版官方原文，已通过 check.py 校验，首末条完整。",
        "draft": False,
        "mergeable": True,
        "mergeable_state": "clean",
        "base": {"ref": "main", "sha": "1" * 40},
        "head": {"ref": "work/official-test", "sha": "2" * 40, "repo": {"full_name": pre.REPO}},
        "labels": [],
    }
    base.update(overrides)
    return base


class DiagnoseAutomerge(unittest.TestCase):
    path = "corpus/法律/示例法/versions/2020-01-01.md"

    def test_clean_official_add_passes_offline(self):
        pr = make_pr()
        files = {
            self.path: "added",
            "corpus/法律/示例法/README.md": "added",
            "corpus/法律/示例法/metadata.yaml": "added",
            "corpus/INDEX.md": "modified",
            "DASHBOARD.md": "modified",
            "history/馆藏版本.tsv": "modified",
            "dist/article_index.jsonl": "modified",
        }
        diag = pre.diagnose_automerge(pr, files, lambda _: "", lambda _: SAMPLE_OFFICIAL)
        self.assertTrue(diag["eligible_offline"])
        self.assertEqual(diag["reasons"], [])

    def test_outside_file_and_non_main_base_reported(self):
        pr = make_pr(base={"ref": "work/official-20261220-01", "sha": "1" * 40})
        files = {
            self.path: "added",
            "history/官方原文补全-20261214-01.md": "added",
        }
        diag = pre.diagnose_automerge(pr, files, lambda _: "", lambda _: SAMPLE_OFFICIAL)
        self.assertFalse(diag["eligible_offline"])
        joined = "\n".join(diag["reasons"])
        self.assertIn("work/official-20261220-01", joined)
        self.assertIn("history/官方原文补全-20261214-01.md", joined)

    def test_replacement_date_basis_change_and_multi_date_caption(self):
        url = "https://flk.npc.gov.cn/detail?id=ab12"
        old = (f'---\n名称: "示例法"\n版本: "2020-01-01"\n日期依据: "文件名日期"\n'
               f'官网链接: "{url}"\n来源: "旧稿"\n获取方式: "文本提取"\n校对状态: "待核验"\n---\n# 示例法\n旧文\n')
        # Case 1: 日期依据 upgraded -> immutable field changed
        new_basis = old.replace("文件名日期", "公布日期").replace('来源: "旧稿"',
            f'原来源: "旧稿"\n来源: "{url}"\n获取日期: "2026-12-22"').replace(
            "文本提取", "官方原文").replace("待核验", "机器校验").replace("旧文", "2020年1月1日通过\n第一条 正文")
        diag = pre.diagnose_automerge(make_pr(), {self.path: "modified"}, lambda _: old, lambda _: new_basis)
        self.assertFalse(diag["eligible_offline"])
        self.assertIn("版本依据或其他信息变化需另行处理", "\n".join(diag["reasons"]))

        # Case 2: immutable fields preserved, but caption has two dates
        old2 = old.replace("文件名日期", "公布日期")
        new_multi = old2.replace('来源: "旧稿"',
            f'原来源: "旧稿"\n来源: "{url}"\n获取日期: "2026-12-22"').replace(
            "文本提取", "官方原文").replace("待核验", "机器校验").replace(
            "旧文", "2020年1月1日通过 2024年1月1日修订\n第一条 正文")
        diag2 = pre.diagnose_automerge(make_pr(), {self.path: "modified"}, lambda _: old2, lambda _: new_multi)
        self.assertFalse(diag2["eligible_offline"])
        self.assertIn("题注日期不唯一或与版本不符", "\n".join(diag2["reasons"]))


class HygieneAndSecurity(unittest.TestCase):
    def test_hygiene_signals_stacked_children_conflict_and_high_impact(self):
        pr = make_pr(
            number=140,
            body="简短说明，修改了校验脚本逻辑，调整了字段校验范围。",
            mergeable=False,
            mergeable_state="dirty",
            base={"ref": "work/parent-branch", "sha": "1" * 40},
            head={"ref": "work/child-parent", "sha": "2" * 40, "repo": {"full_name": pre.REPO}},
        )
        all_open = [
            pr,
            {"number": 141, "base": {"ref": "work/child-parent"}, "head": {"ref": "work/leaf"}},
        ]
        children = pre.find_child_prs(pr, all_open)
        self.assertEqual(children, [141])
        notes = pre.check_hygiene(pr, ["scripts/check.py"], ["工具与治理"], True, children)
        joined = "\n".join(notes)
        self.assertIn("unittest", joined)
        self.assertIn("高影响基建", joined)
        self.assertIn("合并冲突", joined)
        self.assertIn("work/parent-branch", joined)
        self.assertIn("#141", joined)

    def test_fork_metacharacters_and_comment_breakout_safe(self):
        pr = make_pr(
            title="fix: $(id) `rm -rf /`",
            body="说明足够长，用于测试恶意字符 --> 不会破坏 HTML 注释或执行命令。",
            base={"ref": "work/weird`-->branch", "sha": "1" * 40},
            head={"ref": "fork-branch", "sha": "2" * 40, "repo": {"full_name": "evil/cn-law-files"}},
        )
        self.assertEqual(pre.find_child_prs(pr, [pr]), [])
        meta = pre.build_meta(pr, [])
        body = pre.render_comment(pr, ["工具脚本"], ["工具与治理"], False, None, [], meta)
        # Meta HTML comment must only carry hashes/safe primitives and parse cleanly.
        self.assertEqual(pre.parse_existing_meta({"body": body}), meta)
        self.assertNotIn("-->branch", body.splitlines()[1])

    def test_ignores_non_bot_spoofed_marker_comment(self):
        fake_comments = json.dumps([[
            {"id": 1, "user": {"login": "attacker"}, "body": pre.MARKER + "\nfake"},
            {"id": 2, "user": {"login": pre.BOT_LOGIN}, "body": pre.MARKER + "\nreal"},
        ]])
        with patch.object(pre, "run", return_value=fake_comments):
            found = pre.find_existing_comment(99)
        self.assertEqual(found["id"], 2)


class CommentLifecycle(unittest.TestCase):
    path = "corpus/法律/示例法/versions/2020-01-01.md"

    def test_clean_official_pr_stays_silent_when_no_prior_comment(self):
        pr = make_pr()
        with patch.object(pre, "run", side_effect=[
                json.dumps(pr),
                json.dumps([[]]),
                json.dumps([[{"filename": self.path, "status": "added"}]]),
             ]) as api_call, \
             patch.object(pre, "fetch_pr_blobs", return_value=(lambda _: "", lambda _: SAMPLE_OFFICIAL)):
            result = pre.inspect_pr(200, [pr], dry_run=False)
        self.assertEqual(result["comment_action"], "silent")
        self.assertEqual(api_call.call_count, 3)

    def test_clean_official_pr_updates_existing_stale_warning_comment(self):
        pr = make_pr()
        existing = {"id": 77, "user": {"login": pre.BOT_LOGIN}, "body": pre.MARKER + "\n旧告警"}
        calls = []

        def fake_run(*args, input_text=None):
            calls.append((args, input_text))
            if args[-1] == f"repos/{pre.REPO}/pulls/200":
                return json.dumps(pr)
            if "issues/200/comments" in args[-1]:
                return json.dumps([[existing]])
            if "pulls/200/files" in args[-1]:
                return json.dumps([[{"filename": self.path, "status": "added"}]])
            return "{}"

        with patch.object(pre, "run", side_effect=fake_run), \
             patch.object(pre, "fetch_pr_blobs", return_value=(lambda _: "", lambda _: SAMPLE_OFFICIAL)):
            result = pre.inspect_pr(200, [pr], dry_run=False)

        self.assertEqual(result["comment_action"], "updated")
        self.assertEqual(calls[-1][0][:4], ("gh", "api", "-X", "PATCH"))
        self.assertIn("离线预检通过", json.loads(calls[-1][1])["body"])

    def test_idempotent_repeat_and_schedule_skip_unchanged_blobs(self):
        pr = make_pr(title="label.py: 修复堆叠 PR 漏标", body="已运行 unittest，对在途堆叠 PR 无冲突。")
        meta = pre.build_meta(pr, [])
        rendered = pre.render_comment(
            pr, ["工具脚本", "高影响基建", "需人工复核"], ["工具与治理"], True, None, [], meta
        )
        existing = {"id": 88, "user": {"login": pre.BOT_LOGIN}, "body": rendered}

        # 1) Direct single-PR run sees identical body -> unchanged, zero PATCH.
        with patch.object(pre, "run", side_effect=[
                json.dumps(pr),
                json.dumps([[existing]]),
                json.dumps([[{"filename": "scripts/label.py", "status": "modified"}]]),
             ]) as api_call:
            res = pre.inspect_pr(200, [pr], dry_run=False, skip_unchanged_blobs=False)
        self.assertEqual(res["comment_action"], "unchanged")
        self.assertEqual(api_call.call_count, 3)

        # 2) Scheduled all-open run sees identical meta -> skips file fetch & git fetch completely.
        with patch.object(pre, "run", side_effect=[json.dumps(pr), json.dumps([[existing]])]) as api_call, \
             patch.object(pre, "fetch_pr_blobs", side_effect=AssertionError("不应拉取 git 对象")):
            res2 = pre.inspect_pr(200, [pr], dry_run=False, skip_unchanged_blobs=True)
        self.assertEqual(res2["comment_action"], "skipped-unchanged")
        self.assertEqual(api_call.call_count, 2)

    def test_dry_run_writes_summary_without_posting(self):
        pr = make_pr(title="label.py: 演练", body="已运行 unittest，对在途 PR 兼容。")
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary.md"
            with patch.object(pre, "open_pulls", return_value=[pr]), \
                 patch.object(pre, "run", side_effect=[
                     json.dumps(pr),
                     json.dumps([[]]),
                     json.dumps([[{"filename": "scripts/label.py", "status": "modified"}]]),
                 ]) as api_call, \
                 patch("sys.argv", ["prereview.py", "200", "--dry-run", "--summary-file", str(summary)]):
                pre.main()
            self.assertEqual(api_call.call_count, 3)
            text = summary.read_text(encoding="utf-8")
            self.assertIn("#200", text)
            self.assertIn("dry-run:create", text)


if __name__ == "__main__":
    unittest.main()
