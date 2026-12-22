"""Offline regression tests. Run python3 -m unittest discover -s scripts."""
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import board
import check
import stack
import versions
from diff import compare


class Workflow(unittest.TestCase):
    def test_multi_claim_and_conflict(self):
        rows = {k: {"Status": "待领取", "id": k} for k in ("B001", "B002")}
        fields = {"Status": "status", "认领人": "login"}
        states = {"处理中": "progress"}
        def refresh():
            for row in rows.values():
                if row.get("pending"):
                    row.update({"认领人": "alice", "Status": "处理中"})
            return "alice", fields, states, rows
        def submit(lines):
            for key in rows:
                if key in lines[0]:
                    rows[key]["pending"] = True
        with patch.object(board, "snapshot", refresh), patch.object(board, "batch", submit), \
             patch.object(board, "inventory", return_value=rows), patch.object(board, "subprocess") as cli, \
             patch("sys.argv", ["board.py", "claim", "B001", "B002"]):
            board.main()
            with self.assertRaises(SystemExit):
                board.claim("B001", "bob", fields, states, rows)
            self.assertEqual(cli.run.call_count, 2)

    def test_stack(self):
        with tempfile.TemporaryDirectory() as tmp:
            body = Path(tmp) / "body.md"
            body.write_text("test")
            for part, expected in (("01", "main"), ("02", "work/B001/01")):
                branch = f"work/B001/{part}"
                def run(*cmd):
                    if cmd[1:3] == ("pr", "create"):
                        return "https://github.com/" + board.REPO + "/pull/10"
                    return {"branch": branch, "repo": board.REPO, "pr": "OPEN"}.get(cmd[1], "")
                with patch.object(stack, "run", side_effect=run) as calls, \
                     patch.object(stack, "snapshot", return_value=("alice", {}, {}, {"B001": {"认领人": "alice"}})), \
                     patch.object(stack.automerge, "merge", return_value=False) as merge, patch.object(stack, "subprocess"), patch("sys.argv", ["stack.py", "test", str(body)]):
                    stack.main()
                    self.assertEqual(merge.called, expected == "main")
                    self.assertEqual(calls.call_args.args[0:7], ("gh", "pr", "create", "--base", expected, "--head", branch))

    def test_stack_template_hint_on_missing_or_empty_body(self):
        self.assertEqual(stack.template_for("L001"), ".github/PULL_REQUEST_TEMPLATE/official.md")
        self.assertEqual(stack.template_for("B101"), ".github/PULL_REQUEST_TEMPLATE/correction.md")
        with self.assertRaises(ValueError):
            stack.template_for("V001")
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.md"
            empty = Path(tmp) / "empty.md"
            empty.write_text("   \n")
            for branch, path, expected in (
                ("work/L001/01", missing, "official.md"),
                ("work/B101/01", empty, "correction.md"),
            ):
                def run(*cmd):
                    return {"branch": branch}.get(cmd[1], "")
                with patch.object(stack, "run", side_effect=run), \
                     patch("sys.argv", ["stack.py", "test", str(path)]), \
                     patch("sys.stderr", new_callable=__import__("io").StringIO) as err:
                    with self.assertRaises(SystemExit):
                        stack.main()
                    self.assertIn(expected, err.getvalue())

    def test_pr_matching_and_digest(self):
        pulls = [
            {"number": 1, "state": "open", "draft": True, "merged_at": None, "updated_at": "2026-12-16T01:00:00Z",
             "title": "草稿", "html_url": "https://example/1", "user": "alice", "head_ref": "work/B101/01", "head_repo": "a/r"},
            {"number": 2, "state": "open", "draft": False, "merged_at": None, "updated_at": "2026-12-16T02:00:00Z",
             "title": "[V001-0123456789abcdef] 补全", "html_url": "https://example/2", "user": "bob", "head_ref": "patch", "head_repo": "b/r"},
            {"number": 3, "state": "open", "draft": False, "merged_at": None, "updated_at": "2026-12-16T03:00:00Z",
             "title": "批量补全", "html_url": "https://example/3", "user": "c", "head_ref": "work/flk-20261215-04", "head_repo": board.REPO},
            {"number": 4, "state": "open", "draft": False, "merged_at": None, "updated_at": "2026-12-16T03:00:00Z",
             "title": "批量核对", "html_url": "https://example/4", "user": "d", "head_ref": "work/d004-20261215", "head_repo": board.REPO},
        ]
        matched = board.pr_matches(pulls)
        self.assertEqual(set(matched), {"B101", "V001"})
        closed_many = [
            {"number": 100 + i, "state": "closed", "draft": False, "merged_at": "2026-12-15T00:00:00Z",
             "updated_at": f"2026-12-15T00:{i:02d}:00Z", "title": f"p{i}", "head_ref": "p", "user": "u"}
            for i in range(40)
        ]
        top30 = sorted(closed_many, key=lambda p: (p["updated_at"], p["number"]), reverse=True)[:30]
        self.assertEqual(board.pulls_digest(pulls + closed_many), board.pulls_digest(pulls + top30))

    @staticmethod
    def _apply_mutations(items, fields, states, muts):
        import re
        rev_states = {v: k for k, v in states.items()}
        field_names = {v: k for k, v in fields.items()}
        by_id = {r["id"]: r for r in items.values()}
        by_draft = {r["draft"]["id"]: r for r in items.values()}
        for m in muts:
            if m.startswith("updateProjectV2ItemFieldValue"):
                iid = re.search(r'itemId:"([^"]+)"', m)[1]
                fid = re.search(r'fieldId:"([^"]+)"', m)[1]
                fname = field_names[fid]
                if "singleSelectOptionId:" in m:
                    oid = re.search(r'singleSelectOptionId:"([^"]+)"', m)[1]
                    by_id[iid][fname] = rev_states[oid]
                else:
                    val = json.JSONDecoder().raw_decode(m.split("text:", 1)[1])[0]
                    by_id[iid][fname] = val
            elif m.startswith("clearProjectV2ItemFieldValue"):
                iid = re.search(r'itemId:"([^"]+)"', m)[1]
                fid = re.search(r'fieldId:"([^"]+)"', m)[1]
                by_id[iid].pop(field_names[fid], None)
            elif m.startswith("updateProjectV2DraftIssue"):
                did = re.search(r'draftIssueId:"([^"]+)"', m)[1]
                if ",title:" in m:
                    by_draft[did]["draft"]["title"] = json.JSONDecoder().raw_decode(m.split(",title:", 1)[1])[0]
                if ",body:" in m:
                    by_draft[did]["draft"]["body"] = json.JSONDecoder().raw_decode(m.split(",body:", 1)[1])[0]

    def test_book_auto_claim_release_and_protections(self):
        fields = {"Status": "f_status", "认领人": "f_owner", "进度": "f_prog", "关联 PR": "f_prs"}
        states = {"待领取": "s_todo", "处理中": "s_prog", "已完成": "s_done", "有阻塞": "s_blk"}
        items = {
            "B101": {"id": "i101", "Status": "待领取", "进度": "1/10", "draft": {"id": "d101", "body": "[书目](b)"}},
            "B088": {"id": "i088", "Status": "处理中", "认领人": "HDH666", "进度": "7/25", "draft": {"id": "d088", "body": "[书目](b)"}},
            "B089": {"id": "i089", "Status": "待领取", "进度": "0/10", "draft": {"id": "d089", "body": "[书目](b)"}},
            "B090": {"id": "i090", "Status": "有阻塞", "进度": "0/5", "draft": {"id": "d090", "body": "[书目](b)"}},
        }

        def run_cards(pulls, data_map):
            matched = board.pr_matches(pulls)
            muts = []
            for key, row in items.items():
                c, _ = board.card_updates(key, row, data_map.get(key, {}), fields, states, matched)
                muts.extend(c)
            self._apply_mutations(items, fields, states, muts)
            return muts

        # 1) Fork Draft PR claims B101 temporarily; upstream work/ PR claims B089 formally; blocked B090 keeps status.
        pulls1 = [
            {"number": 71, "state": "open", "draft": True, "merged_at": None, "title": "[B101] 拆目",
             "html_url": "https://pr/71", "user": "alice", "head_ref": "community/B101", "head_repo": "alice/repo"},
            {"number": 72, "state": "open", "draft": False, "merged_at": None, "title": "首批",
             "html_url": "https://pr/72", "user": "bob", "head_ref": "work/B089/01", "head_repo": board.REPO},
            {"number": 73, "state": "open", "draft": False, "merged_at": None, "title": "[B090] 尝试",
             "html_url": "https://pr/73", "user": "carol", "head_ref": "community/B090", "head_repo": "carol/repo"},
        ]
        run_cards(pulls1, {})
        self.assertEqual(items["B101"]["Status"], "处理中")
        self.assertEqual(items["B101"]["认领人"], "alice")
        self.assertEqual(items["B101"]["关联 PR"], "https://pr/71")
        self.assertEqual(board.parse_auto_meta(items["B101"]["draft"]["body"]), {"claim": "alice", "prs": [71]})
        self.assertEqual(items["B089"]["Status"], "处理中")
        self.assertEqual(items["B089"]["认领人"], "bob")
        self.assertEqual(board.parse_auto_meta(items["B089"]["draft"]["body"]), {"prs": [72]})
        self.assertEqual(items["B090"]["Status"], "有阻塞")

        # Pre-existing manual PR link whose PR closed unmerged must never be stripped.
        items["B096"] = {"id": "i096", "Status": "已完成", "认领人": "HDH666", "进度": "6/6",
                         "关联 PR": "https://pr/16", "draft": {"id": "d096", "body": "[书目](b)"}}

        # 2) B101 merges incomplete -> releases auto-claim & preserves PR; B089 merges incomplete -> keeps formal owner; B088 refreshes progress.
        pulls2 = [
            {**pulls1[0], "state": "closed", "merged_at": "2026-12-16T01:00:00Z"},
            {**pulls1[1], "state": "closed", "merged_at": "2026-12-16T01:00:00Z"},
            {"number": 16, "state": "closed", "draft": False, "merged_at": None, "title": "[B096/01] 整合",
             "html_url": "https://pr/16", "user": "HDH666", "head_ref": "work/B096/01", "head_repo": board.REPO},
        ]
        run_cards(pulls2, {"B101": {"进度": "5/10"}, "B088": {"进度": "10/25"}, "B089": {"进度": "3/10"}, "B096": {"进度": "6/6"}})
        self.assertEqual(items["B101"]["Status"], "待领取")
        self.assertNotIn("认领人", items["B101"])
        self.assertEqual(board.parse_auto_meta(items["B101"]["draft"]["body"]), {})
        self.assertEqual(items["B101"]["关联 PR"], "https://pr/71")
        self.assertEqual(items["B096"]["关联 PR"], "https://pr/16")
        self.assertEqual(items["B088"]["进度"], "10/25")
        self.assertEqual(items["B088"]["认领人"], "HDH666")
        self.assertEqual(items["B088"]["Status"], "处理中")
        self.assertEqual(items["B089"]["认领人"], "bob")
        self.assertEqual(items["B089"]["Status"], "处理中")

        # 3) New Fork PR opens and then closes unmerged -> PR URL stripped and temporary claim cleared.
        pulls3 = pulls2 + [{"number": 74, "state": "open", "draft": False, "merged_at": None, "title": "[B101] 补收",
                            "html_url": "https://pr/74", "user": "dave", "head_ref": "community/B101", "head_repo": "dave/repo"}]
        run_cards(pulls3, {})
        self.assertIn("https://pr/74", items["B101"]["关联 PR"])
        pulls4 = pulls2 + [{**pulls3[-1], "state": "closed", "merged_at": None}]
        run_cards(pulls4, {})
        self.assertEqual(items["B101"]["关联 PR"], "https://pr/71")
        self.assertEqual(items["B101"]["Status"], "待领取")
        self.assertNotIn("认领人", items["B101"])

        # 4) Completion transitions to 已完成 and strips auto-claim marker.
        pulls5 = pulls4 + [{"number": 75, "state": "open", "draft": False, "merged_at": None, "title": "[B101] 收尾",
                            "html_url": "https://pr/75", "user": "eve", "head_ref": "community/B101", "head_repo": "eve/repo"}]
        run_cards(pulls5, {})
        pulls6 = pulls4 + [{**pulls5[-1], "state": "closed", "merged_at": "2026-12-16T02:00:00Z"}]
        run_cards(pulls6, {"B101": {"进度": "10/10"}})
        self.assertEqual(items["B101"]["Status"], "已完成")
        self.assertEqual(items["B101"]["认领人"], "eve")
        self.assertEqual(board.parse_auto_meta(items["B101"]["draft"]["body"]), {})

    def test_pool_in_flight_if_changed_and_dry_run(self):
        fields = {"Status": "f_status", "认领人": "f_owner", "进度": "f_prog", "关联 PR": "f_prs", "任务类型": "f_kind"}
        states = {"待领取": "s_todo", "处理中": "s_prog", "已完成": "s_done", "有阻塞": "s_blk", "官方原文补全": "k_off"}
        items = {"V001": {"id": "iv1", "Status": "待领取", "任务类型": "官方原文补全", "进度": "待补官方原文 435 版",
                          "draft": {"id": "dv1", "title": "V001 补全官方原文 · 法律", "body": "pool"}}}
        open_pulls = [
            {"number": 50, "state": "open", "draft": False, "merged_at": None, "updated_at": "2026-12-16T01:00:00Z",
             "title": "[V001-94f762246bf8e0a1] 补全", "html_url": "https://pr/50", "user": "a", "head_ref": "p", "head_repo": "a/r"},
            {"number": 51, "state": "open", "draft": True, "merged_at": None, "updated_at": "2026-12-16T01:05:00Z",
             "title": "补全", "html_url": "https://pr/51", "user": "b", "head_ref": "community/V001-1111111111111111", "head_repo": "b/r"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "prs.sha256"
            # Dry-run must not mutate items or create state_file.
            with patch.object(board, "fetch_pulls", return_value=open_pulls), \
                 patch.object(board, "snapshot", return_value=("bot", fields, states, items)), \
                 patch.object(board, "api", side_effect=AssertionError("dry-run 不应写 API")):
                board.sync_prs(state_file, dry_run=True)
            self.assertFalse(state_file.exists())

            # Real sync_prs applies in-flight count and writes digest.
            def apply_api(q):
                muts = q.split("mutation {", 1)[1].rsplit("}", 1)[0]
                parts = [p for p in re.split(r"(?:^| )x\d+:", muts) if p]
                self._apply_mutations(items, fields, states, parts)
                return {}

            with patch.object(board, "fetch_pulls", return_value=open_pulls), \
                 patch.object(board, "snapshot", return_value=("bot", fields, states, items)), \
                 patch.object(board, "api", side_effect=apply_api), \
                 patch("sys.argv", ["board.py", "sync", "--pulls", "--if-changed", str(state_file)]):
                board.main()
            self.assertEqual(items["V001"]["关联 PR"], "https://pr/50 https://pr/51")
            self.assertEqual(items["V001"]["进度"], "待补官方原文 435 版 · 在途 2 个")
            self.assertEqual(items["V001"]["Status"], "待领取")

            # Unchanged digest skips snapshot completely.
            with patch.object(board, "fetch_pulls", return_value=open_pulls), \
                 patch.object(board, "snapshot", side_effect=AssertionError("指纹未变不应查询看板")), \
                 patch("sys.argv", ["board.py", "sync", "--pulls", "--if-changed", str(state_file)]):
                board.main()

            # Closed PRs clear 关联 PR and restore base progress.
            closed_pulls = [{**p, "state": "closed", "merged_at": "2026-12-16T02:00:00Z"} for p in open_pulls]
            with patch.object(board, "fetch_pulls", return_value=closed_pulls), \
                 patch.object(board, "snapshot", return_value=("bot", fields, states, items)), \
                 patch.object(board, "api", side_effect=apply_api):
                self.assertTrue(board.sync_prs(state_file))
            self.assertNotIn("关联 PR", items["V001"])
            self.assertEqual(items["V001"]["进度"], "待补官方原文 435 版")

            # --all --pulls-state writes digest without touching existing --prs update flag.
            with patch.object(board, "fetch_pulls", return_value=open_pulls), \
                 patch.object(board, "all_tasks", return_value={"V001": {"类别": "法律", "剩余": 435, "进度": "待补官方原文 435 版"}}), \
                 patch.object(board, "snapshot", return_value=("bot", fields, states, items)), \
                 patch.object(board, "api", side_effect=apply_api), \
                 patch("sys.argv", ["board.py", "sync", "--all", "--pulls-state", str(state_file)]):
                board.main()
            self.assertEqual(state_file.read_text().strip(), board.pulls_digest(open_pulls))
            self.assertEqual(items["V001"]["进度"], "待补官方原文 435 版 · 在途 2 个")


class Versions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        self.root = Path("corpus/法律/示例")
        (self.root / "versions").mkdir(parents=True)
        self.key = versions.doc_id("法律", "示例")
        self.info = dict(名称="新名称", 首次正式名称="示例", 历史名称=["示例"],
                         制定机关="机关", 类别="法律", 文献编号=self.key)
        (self.root / "metadata.yaml").write_text(self.serialize(self.info))

    @staticmethod
    def serialize(values):
        import json
        return "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in values.items())

    def version(self, day="2025-01-02", name="示例", **overrides):
        path = self.root / "versions" / f"{day}.md"
        values = dict(名称=name, 文献编号=self.key, 版本编号=f"{self.key}@{day}", 类别="法律",
                      制定机关="机关", 版本=day, 日期依据="公布日期", 公布日期=day,
                      来源="https://example.org/doc", 获取方式="官方原文", 获取日期="2026-01-01",
                      校对状态="待校对")
        values.update(overrides)
        path.write_text(f"---\n{self.serialize(values)}---\n# {name}\n正文 {day}\n")
        return path

    def test_rename_and_diff(self):
        paths = [self.version(), self.version("2025-06-01", "新名称")]
        docs = {str(p): check.document(p) for p in paths}
        self.assertEqual(self.key, "CN-FL-示例")
        self.assertEqual(versions.registry(docs, True), 1)
        self.assertEqual(versions.registry(docs), 1)
        changes = list(compare(self.key, "2025-01-02", "2025-06-01"))
        self.assertIn("-# 示例", changes)
        self.assertIn("+# 新名称", changes)
        self.assertFalse(any("获取日期" in line for line in changes))
        (self.root / "README.md").write_text("")
        with self.assertRaises(ValueError):
            versions.registry(docs)

    def test_sources(self):
        path = self.version()
        m, original = versions.read_version(path)
        versions.sync_banner(path, m, True)
        versions.sync_banner(path, m, False)
        self.assertIn("[官方原文](<https://example.org/doc>)", path.read_text())
        self.assertEqual(versions.read_version(path)[1].strip(), original.strip())
        m.update(获取方式="上游整理", 校对状态="待核验", 上游链接="https://github.com/example/data")
        self.assertIn("待核验", versions.banner(m))
        self.assertNotIn("官方原文", versions.banner(m))
        m["官网链接"] = "https://flk.npc.gov.cn/detail?id=123"
        self.assertIn("官网线索", versions.banner(m))
        with self.assertRaises(ValueError):
            versions.sync_banner(path, m, False)
        m["官网链接"] = "https://gov.cn.example.org/file"
        with self.assertRaises(ValueError):
            versions.banner(m)

    def test_reject_legacy_and_wrong_dates(self):
        for args in [dict(版本编号="法释〔2025〕1号"), dict(版本="法释〔2025〕1号"),
                     dict(公布日期="2025-02-29"), dict(公布日期="2025-01-03")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                check.document(self.version(**args))
        with self.assertRaises(ValueError):
            versions.fields('version: "2025-01-02"')
        path = self.version()
        with self.assertRaises(ValueError):
            check.document(path.rename(path.with_name("2025-02-02.md")))

    def test_authority_suffix_and_historical_names(self):
        info = dict(self.info, 同名区分=True)
        with self.assertRaises(ValueError):
            versions.check_registry(info)
        info["文献编号"] = versions.doc_id("法律", "示例", "机关")
        self.assertEqual(info["文献编号"], "CN-FL-示例-机关")
        versions.check_registry(info)
        with self.assertRaises(ValueError):
            versions.check_registry(dict(info, 历史名称=[]))


class LabelWorkflow(unittest.TestCase):
    """label.yml 与 label.py 的失败可见契约（12-22 债务①：写失败不得静默报绿）。"""

    ROOT = Path(__file__).resolve().parents[1]

    @classmethod
    def setUpClass(cls):
        cls.yml = (cls.ROOT / ".github" / "workflows" / "label.yml").read_text(encoding="utf-8")
        cls.src = (cls.ROOT / "scripts" / "label.py").read_text(encoding="utf-8")

    def test_workflow_run_trigger_on_validated_workflows_kept(self):
        # 12-22 治理修正保持不变：label 只跟随「资料校验」的 workflow_run completed，
        # 并保留 head_sha 40 位格式校验，防止旁路触发。
        self.assertIn("workflow_run:", self.yml)
        self.assertIn("workflows: [资料校验]", self.yml)
        self.assertIn("types: [completed]", self.yml)
        self.assertRegex(self.yml, r"\[0-9a-f\]\{40\}")
        self.assertIn("ref: main", self.yml)

    def test_pull_requests_write_permission_declared(self):
        # PR #180 事故热修的权限声明不得回退。
        self.assertRegex(self.yml, r"(?m)^\s{2}pull-requests:\s*write\s*$")
        self.assertRegex(self.yml, r"(?m)^\s{2}issues:\s*write\s*$")

    def test_write_steps_fail_fast_no_silencers(self):
        self.assertNotIn("continue-on-error", self.yml)
        self.assertRegex(self.yml, r"subprocess\.run\(\[sys\.executable, \"scripts/label\.py\".*check=True\)")
        self.assertIn("subprocess.run(pre_cmd, check=True)", self.yml)
        # 打标/预审调用行不得挂 || true；digest 步骤的容忍是刻意且已注明只影响摘要。
        for line in self.yml.splitlines():
            if "label.py" in line or "pre_cmd" in line:
                self.assertNotIn("|| true", line)

    def test_label_py_contract_no_silent_skip(self):
        # 旧的 ⚠️ 打标跳过 吞错文案不得复活；写失败必须走可检索标记并非零退出。
        self.assertNotIn("打标跳过", self.src)
        self.assertIn('WRITE_FAILURE_MARKER = "[label-write-failure]"', self.src)
        self.assertIn("raise SystemExit(1)", self.src)
        self.assertIn("raise SystemExit(3)", self.src)
        # 写前探针会真实 PATCH 他人 PR 的 issue，属额外副作用，不得回归。
        self.assertNotIn('"-X", "PATCH"', self.src)
        self.assertNotIn("preflight", self.src)
