import contextlib
import io
import json
from pathlib import Path
import re
import subprocess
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

        # Case 2: immutable fields preserved, but caption's last date (2024 修订) is not the version date
        old2 = old.replace("文件名日期", "公布日期")
        new_multi = old2.replace('来源: "旧稿"',
            f'原来源: "旧稿"\n来源: "{url}"\n获取日期: "2026-12-22"').replace(
            "文本提取", "官方原文").replace("待核验", "机器校验").replace(
            "旧文", "2020年1月1日通过 2024年1月1日修订\n第一条 正文")
        diag2 = pre.diagnose_automerge(make_pr(), {self.path: "modified"}, lambda _: old2, lambda _: new_multi)
        self.assertFalse(diag2["eligible_offline"])
        self.assertIn("题注末日期不等于版本日期", "\n".join(diag2["reasons"]))

    def test_readme_outside_block_change_reported(self):
        old = "头部\n<!-- coverage:start -->\n旧统计\n<!-- coverage:end -->\n尾部\n"
        new = old.replace("尾部", "尾部被改")
        files = {self.path: "added", "README.md": "modified"}
        diag = pre.diagnose_automerge(
            make_pr(), files,
            lambda p: old if p == "README.md" else "",
            lambda p: SAMPLE_OFFICIAL if p != "README.md" else new)
        self.assertFalse(diag["eligible_offline"])
        self.assertIn("README.md", "\n".join(diag["reasons"]))
        same_outside = old.replace("旧统计", "新统计")
        diag2 = pre.diagnose_automerge(
            make_pr(), files,
            lambda p: old if p == "README.md" else "",
            lambda p: SAMPLE_OFFICIAL if p != "README.md" else same_outside)
        self.assertTrue(diag2["eligible_offline"])

    def test_book_mapping_outside_pure_fill_reported(self):
        book = "collections/B101/book.json"
        old_obj = {"书号": "B101", "条目": [{"名称": "甲", "定位": "1", "版本": "2020", "路径": None}]}
        fill = {"书号": "B101", "条目": [{"名称": "甲", "定位": "1", "版本": "2020", "路径": self.path}]}
        bad = {"书号": "B101", "条目": [{"名称": "乙", "定位": "1", "版本": "2020", "路径": self.path}]}
        files = {self.path: "added", book: "modified"}

        def readers(new_obj):
            return (lambda p: json.dumps(old_obj) if p == book else "",
                    lambda p: json.dumps(new_obj) if p == book else SAMPLE_OFFICIAL)

        diag = pre.diagnose_automerge(make_pr(), files, *readers(fill))
        self.assertTrue(diag["eligible_offline"])
        diag2 = pre.diagnose_automerge(make_pr(), files, *readers(bad))
        self.assertFalse(diag2["eligible_offline"])
        self.assertIn("书目映射超出纯补填未关联路径范围", "\n".join(diag2["reasons"]))

    def test_pending_marker_and_unlisted_domain_reported(self):
        pending = SAMPLE_OFFICIAL.replace("正文内容。", "正文内容。<!-- 待核：疑点 -->")
        diag = pre.diagnose_automerge(make_pr(), {self.path: "added"}, lambda _: "", lambda _: pending)
        self.assertFalse(diag["eligible_offline"])
        self.assertIn("仅自动合并无待核项的机器校验官方原文", "\n".join(diag["reasons"]))
        bad_domain = SAMPLE_OFFICIAL.replace("https://flk.npc.gov.cn/detail?id=ab12", "https://example.com/x")
        diag2 = pre.diagnose_automerge(make_pr(), {self.path: "added"}, lambda _: "", lambda _: bad_domain)
        self.assertFalse(diag2["eligible_offline"])
        self.assertIn("官网域名未收录", "\n".join(diag2["reasons"]))

    def test_truncated_at_inspection_limit(self):
        n = pre.MAX_BLOB_INSPECT + 1
        paths = {f"corpus/法律/示例法/versions/{i:04d}-01-01.md": "added" for i in range(n)}
        diag = pre.diagnose_automerge(make_pr(), paths, lambda _: "", lambda _: SAMPLE_OFFICIAL)
        self.assertTrue(diag["truncated"])
        self.assertFalse(diag["eligible_offline"])
        self.assertIn(f"已抽检前 {pre.MAX_BLOB_INSPECT}/{n} 份", "\n".join(diag["reasons"]))

    def test_blobs_unavailable_not_eligible(self):
        diag = pre.diagnose_automerge(make_pr(), {self.path: "added"}, None, None)
        self.assertFalse(diag["blobs_checked"])
        self.assertFalse(diag["eligible_offline"])
        self.assertEqual(diag["reasons"], [])

    def test_deleted_or_renamed_version_reported(self):
        diag = pre.diagnose_automerge(make_pr(), {self.path: "removed"})
        self.assertIsNotNone(diag)
        self.assertFalse(diag["eligible_offline"])
        self.assertIn("含删除或重命名文件", "\n".join(diag["reasons"]))
        self.assertIsNone(pre.diagnose_automerge(make_pr(), {"README.md": "modified"}))

    def test_build_meta_tracks_mergeable_and_children(self):
        self.assertNotEqual(pre.build_meta(make_pr(mergeable=True), []),
                            pre.build_meta(make_pr(mergeable=False), []))
        self.assertEqual(pre.build_meta(make_pr(), [7, 9])["children"], [7, 9])
        self.assertNotEqual(pre.build_meta(make_pr(), [7]), pre.build_meta(make_pr(), []))

    def test_should_comment_triggers_on_review_labels(self):
        for name in ("需人工复核", "工具脚本", "治理"):
            self.assertTrue(pre.should_comment([name], False, None, []))
        self.assertTrue(pre.should_comment([], True, None, []))
        self.assertFalse(pre.should_comment([], False, None, []))
        docs_labels = pre.label.decide("更新文档", ["docs/notes.md"])
        self.assertNotIn("需人工复核", docs_labels)
        self.assertTrue(pre.should_comment(docs_labels, False, None, []))

    def test_sanitize_strips_backticks_and_newlines(self):
        self.assertEqual(pre.sanitize_inline("a`b\nc"), "a'b c")
        pr = make_pr(base={"ref": "work/evil`\n## 注入", "sha": "1" * 40})
        files = {self.path: "added", "evil`\n- 注入": "added"}
        diag = pre.diagnose_automerge(pr, files, lambda _: "", lambda _: SAMPLE_OFFICIAL)
        body = pre.render_comment(pr, ["需人工复核"], ["工具与治理"], False, diag, [],
                                  pre.build_meta(pr, []))
        self.assertNotIn("\n## 注入", body)
        self.assertIn("work/evil' ## 注入", body)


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

    def test_correction_title_routing_is_narrow(self):
        files = ["corpus/法律/示例法/versions/2020-01-01.md"]
        tracks, _ = pre.classify_tracks("核对官网原文并补全", files)
        self.assertEqual(tracks, ["官方原文"])
        tracks2, _ = pre.classify_tracks("更正示例法错字", files)
        self.assertIn("纠错与核对", tracks2)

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

        # 2) Scheduled run already has a bot comment whose meta is unchanged -> skips file fetch & git fetch.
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


class MergeabilityTriState(unittest.TestCase):
    """债务⑤：mergeable=null（GitHub 计算中）须显式化为「计算中」，宽容不阻断、留痕告警。"""

    path = "corpus/法律/示例法/versions/2020-01-01.md"
    files = {path: "added",
             "corpus/法律/示例法/README.md": "added",
             "corpus/法律/示例法/metadata.yaml": "added",
             "corpus/INDEX.md": "modified",
             "DASHBOARD.md": "modified",
             "history/馆藏版本.tsv": "modified",
             "dist/article_index.jsonl": "modified"}

    def test_true_clean_is_confirmed_mergeable(self):
        pr = make_pr()
        self.assertEqual(pre.mergeability(pr), "可合")
        notes = pre.check_hygiene(pr, ["corpus/a.md"], [], False, [])
        self.assertFalse(any("计算中" in n or "合并冲突" in n for n in notes))

    def test_false_or_dirty_blocks_and_reports_conflict(self):
        self.assertEqual(pre.mergeability(make_pr(mergeable=False, mergeable_state="dirty")), "不可合")
        self.assertEqual(pre.mergeability(make_pr(mergeable=True, mergeable_state="dirty")), "不可合")
        joined = "\n".join(pre.check_hygiene(
            make_pr(mergeable=False, mergeable_state="dirty"), [], [], False, []))
        self.assertIn("合并冲突", joined)
        self.assertNotIn("计算中", joined)

    def test_null_marks_pending_with_warn_and_count(self):
        for state in ("unknown", "blocked", "clean"):
            with self.subTest(state=state):
                pr = make_pr(mergeable=None, mergeable_state=state)
                self.assertEqual(pre.mergeability(pr), "计算中")
                notes = pre.check_hygiene(pr, ["corpus/a.md"], [], False, [])
                joined = "\n".join(notes)
                self.assertIn("计算中", joined)
                self.assertNotIn("合并冲突", joined)
                meta = pre.build_meta(pr, [])
                self.assertIsNone(meta["mergeable"])
                self.assertEqual(meta["可合性"], "计算中")
        results = [{"number": 1, "可合性": "计算中"}, {"number": 2, "可合性": "可合"}]
        warn = pre.summarize_pending(results)
        self.assertIsNotNone(warn)
        self.assertIn("告警", warn)
        self.assertIn("计算中 1 个", warn)
        summary = pre.format_step_summary([
            {**results[0], "tracks": [], "high_impact": False, "automerge": None,
             "hygiene": [], "comment_action": "silent"},
            {**results[1], "tracks": [], "high_impact": False, "automerge": None,
             "hygiene": [], "comment_action": "silent"},
        ])
        self.assertIn("| #1 | 计算中 |", summary)
        self.assertIn("告警: 合并性计算中 1 个", summary)

    def test_null_dirty_still_blocks_as_confirmed_dirty(self):
        pr = make_pr(mergeable=None, mergeable_state="dirty")
        self.assertEqual(pre.mergeability(pr), "不可合")
        joined = "\n".join(pre.check_hygiene(pr, [], [], False, []))
        self.assertIn("合并冲突", joined)
        self.assertNotIn("计算中", joined)
        self.assertEqual(pre.summarize_pending([{"可合性": "不可合"}]), None)

    def test_null_pending_does_not_change_offline_eligibility(self):
        pr = make_pr(mergeable=None, mergeable_state="unknown")
        diag = pre.diagnose_automerge(pr, self.files, lambda _: "", lambda _: SAMPLE_OFFICIAL)
        self.assertTrue(diag["eligible_offline"])
        self.assertEqual(diag["reasons"], [])

    def test_inspect_pr_null_pending_warns_end_to_end(self):
        pr = make_pr(mergeable=None, mergeable_state="unknown")
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary.md"
            with patch.object(pre, "open_pulls", return_value=[pr]), \
                 patch.object(pre, "run", side_effect=[
                     json.dumps(pr),
                     json.dumps([[]]),
                     json.dumps([[{"filename": self.path, "status": "added"}]]),
                 ]), \
                 patch.object(pre, "fetch_pr_blobs",
                              return_value=(lambda _: "", lambda _: SAMPLE_OFFICIAL)), \
                 patch("sys.argv", ["prereview.py", "--all-open", "--dry-run",
                                    "--summary-file", str(summary)]):
                pre.main()
            text = summary.read_text(encoding="utf-8")
        self.assertIn("| 计算中 |", text)
        self.assertIn("告警: 合并性计算中 1 个", text)


def fake_proc(cmd, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr=stderr)


class GhFailureVisibility(unittest.TestCase):
    """gh/git 失败必须可见：类型化错误 + 可检索 marker + 非零退出；口径同 label.py。"""

    def test_run_raises_typed_error_with_status_and_write_marker(self):
        cmd = ("gh", "api", "-X", "POST", f"repos/{pre.REPO}/issues/200/comments", "--input", "-")
        with patch("prereview.subprocess.run",
                   return_value=fake_proc(cmd, 1, "", "gh: Validation Failed (HTTP 403)")):
            with self.assertRaises(pre.PrereviewGhError) as cm:
                pre.run(*cmd, input_text="{}")
        exc = cm.exception
        self.assertEqual(exc.number, 200)
        self.assertEqual(exc.call, f"POST repos/{pre.REPO}/issues/200/comments")
        self.assertEqual(exc.status, "403")
        self.assertTrue(exc.write)
        self.assertEqual(exc.marker, "[prereview-write-failure]")
        self.assertIn("Validation Failed", exc.detail)

    def test_run_read_failure_stays_subprocess_error_for_fallbacks(self):
        cmd = ("gh", "api", f"repos/{pre.REPO}/pulls/200/files?per_page=100")
        with patch("prereview.subprocess.run",
                   return_value=fake_proc(cmd, 1, "", "error the endpoint returned (502)")):
            with self.assertRaises(subprocess.SubprocessError) as cm:
                pre.run(*cmd)
        exc = cm.exception
        self.assertIsInstance(exc, pre.PrereviewGhError)
        self.assertEqual(exc.status, "502")
        self.assertFalse(exc.write)
        self.assertEqual(exc.marker, "[prereview-read-failure]")

    def test_repo_remote_fallback_stays_deliberate_under_typed_error(self):
        # :406 的 except continue 是刻意兜底：类型化错误同样被接住，最终回退公开 HTTPS URL。
        with patch.object(pre, "run",
                          side_effect=pre.PrereviewGhError(None, "git remote get-url", "unknown", "no remote")):
            self.assertEqual(pre.repo_remote(), f"https://github.com/{pre.REPO}.git")

    def test_fetch_failure_prints_marker_and_degrades(self):
        pr = make_pr()
        buf = io.StringIO()
        with patch.object(pre, "repo_remote", return_value="origin"), \
             patch("prereview.subprocess.run",
                   return_value=fake_proc(["git", "fetch"], 1, "", "fatal: could not read from remote repository")), \
             contextlib.redirect_stderr(buf):
            readers = pre.fetch_pr_blobs(pr)
        self.assertEqual(readers, (None, None))
        err = buf.getvalue()
        self.assertIn("[prereview-blob-degraded]", err)
        self.assertIn("#200", err)
        self.assertIn("could not read from remote repository", err)

    def test_main_read_failure_exits_nonzero_with_marker(self):
        pr = make_pr()
        exc = subprocess.CalledProcessError(1, ["gh", "api", f"repos/{pre.REPO}/pulls/200"])
        exc.stderr = "could not resolve host: api.github.com"
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary.md"
            with patch.object(pre, "open_pulls", return_value=[pr]), \
                 patch.object(pre, "inspect_pr", side_effect=exc), \
                 patch("sys.argv", ["prereview.py", "--all-open", "--dry-run",
                                    "--summary-file", str(summary)]), \
                 contextlib.redirect_stderr(buf):
                with self.assertRaises(SystemExit) as cm:
                    pre.main()
            self.assertEqual(cm.exception.code, 1)
            text = summary.read_text(encoding="utf-8")
        err = buf.getvalue()
        self.assertIn("[prereview-read-failure]", err)
        self.assertIn("could not resolve host", err)
        self.assertIn("汇总：1/1", err)
        self.assertIn("异常", text)

    def test_main_permission_failure_aborts_round_with_exit3(self):
        exc = subprocess.CalledProcessError(1, ["gh", "api", f"repos/{pre.REPO}/issues/200/comments"])
        exc.stderr = "gh: Permission Denied (403)"
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary.md"
            second = subprocess.CalledProcessError(2, ["gh"], stderr="不应再处理第二个 PR")
            with patch.object(pre, "open_pulls",
                              return_value=[make_pr(number=200), make_pr(number=201)]), \
                 patch.object(pre, "inspect_pr", side_effect=[exc, second]) as insp, \
                 patch("sys.argv", ["prereview.py", "--all-open",
                                    "--summary-file", str(summary)]), \
                 contextlib.redirect_stderr(buf):
                with self.assertRaises(SystemExit) as cm:
                    pre.main()
            self.assertEqual(cm.exception.code, 3)
            self.assertIn("异常", summary.read_text(encoding="utf-8"))
        self.assertEqual(insp.call_count, 1)
        err = buf.getvalue()
        self.assertIn("Permission Denied", err)
        self.assertIn("pull-requests", err)
        self.assertIn("中断整轮扫描", err)

    def test_main_write_failure_summary_uses_write_marker(self):
        pr = make_pr()
        exc = pre.PrereviewGhError(200, f"PATCH repos/{pre.REPO}/issues/comments/9",
                                   "500", "comment update blew up", write=True)
        buf = io.StringIO()
        with patch.object(pre, "open_pulls", return_value=[pr]), \
             patch.object(pre, "inspect_pr", side_effect=exc), \
             patch("sys.argv", ["prereview.py", "--all-open", "--dry-run"]), \
             contextlib.redirect_stderr(buf):
            with self.assertRaises(SystemExit) as cm:
                pre.main()
        self.assertEqual(cm.exception.code, 1)
        err = buf.getvalue()
        self.assertIn("[prereview-write-failure]", err)
        self.assertIn("评论写失败 1 个", err)

    def test_no_preflight_probe_or_new_write_endpoints(self):
        # 红线（同 label.py）：零新增远端写调用。唯一写路径 = 既有预审评论 POST/PATCH；
        # 不做写前探针（reviews/preflight 类端点不得回归）。
        src = Path(pre.__file__).read_text(encoding="utf-8")
        endpoints = re.findall(r'"-X",\s*"(?:POST|PATCH|PUT|DELETE)",\s*\n?\s*f?"(repos/[^"]+)"', src)
        self.assertEqual(len(endpoints), 2)
        for endpoint in endpoints:
            self.assertIn("comments", endpoint)
        self.assertNotIn("reviews", src.lower())
        self.assertNotIn("preflight", src.lower())


if __name__ == "__main__":
    unittest.main()
