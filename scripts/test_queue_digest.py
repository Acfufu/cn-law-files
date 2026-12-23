from datetime import datetime, timezone
import io
import json
import unittest
from unittest.mock import patch

import queue_digest as qd


NOW = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc)


def make_pr(number, *, title="示例 PR", author="alice", base="main", head="work/a",
            head_repo=None, draft=False, updated="2026-12-21T00:00:00Z",
            labels=(), mergeable=True, mergeable_state="clean"):
    return {
        "number": number,
        "title": title,
        "user": {"login": author},
        "base": {"ref": base, "sha": "1" * 40},
        "head": {"ref": head, "sha": "2" * 40, "repo": {"full_name": head_repo or qd.REPO}},
        "draft": draft,
        "updated_at": updated,
        "created_at": updated,
        "labels": [{"name": name} for name in labels],
        "mergeable": mergeable,
        "mergeable_state": mergeable_state,
    }


class Stacks(unittest.TestCase):
    def test_multi_root_deep_chain_orphan_and_cycle_defense(self):
        pulls = [
            # Normal 3-node stack on main: #10 -> #11 -> #12
            make_pr(10, base="main", head="work/s1"),
            make_pr(11, base="work/s1", head="work/s2"),
            make_pr(12, base="work/s2", head="work/s3"),
            # Orphaned non-main base (parent already merged/closed): #20 -> #21
            make_pr(20, base="work/merged-parent", head="work/o1"),
            make_pr(21, base="work/o1", head="work/o2"),
            # Cycle defense: #30 <-> #31
            make_pr(30, base="work/c2", head="work/c1"),
            make_pr(31, base="work/c1", head="work/c2"),
            # Standalone PR on main (not part of any stack)
            make_pr(40, base="main", head="work/solo"),
        ]
        stacks = qd.build_stacks(pulls)
        self.assertEqual(len(stacks), 3)
        # Cycles first, then orphans, then normal stacks.
        self.assertTrue(stacks[0]["cycle"])
        self.assertEqual(stacks[0]["members"], [30, 31])
        self.assertTrue(stacks[1]["orphan"])
        self.assertEqual(stacks[1]["members"], [20, 21])
        self.assertFalse(stacks[2]["orphan"])
        self.assertEqual(stacks[2]["members"], [10, 11, 12])

    def test_long_chain_markdown_compaction(self):
        pulls = [make_pr(100, base="main", head="b0")]
        for i in range(1, 8):
            pulls.append(make_pr(100 + i, base=f"b{i-1}", head=f"b{i}"))
        stacks = qd.build_stacks(pulls)
        line = qd._fmt_chain(stacks[0])
        self.assertIn("#100 → #101 → … → #106 → #107", line)
        self.assertIn("共 8 个", line)

    def test_self_loop_pr_is_orphan_not_cycle(self):
        stacks = qd.build_stacks([make_pr(1, base="work/self", head="work/self")])
        self.assertEqual(len(stacks), 1)
        self.assertFalse(stacks[0]["cycle"])
        self.assertTrue(stacks[0]["orphan"])
        self.assertEqual(stacks[0]["members"], [1])

    def test_main_head_pr_is_not_a_parent_and_duplicate_head_uses_lowest_number(self):
        pulls = [
            make_pr(90, base="work/backport", head="main"),
            make_pr(91, base="main", head="work/x"),
            make_pr(92, base="main", head="work/y"),
        ]
        self.assertEqual([s["members"] for s in qd.build_stacks(pulls)], [[90]])
        dup = [
            make_pr(2, base="main", head="dup"),
            make_pr(4, base="main", head="dup"),
            make_pr(6, base="dup", head="work/6"),
        ]
        stacks = qd.build_stacks(dup)
        self.assertEqual(stacks[0]["root"], 2)
        self.assertEqual(stacks[0]["members"], [2, 6])

    def test_branching_stack_renders_tree(self):
        pulls = [
            make_pr(10, base="main", head="work/a"),
            make_pr(11, base="work/a", head="work/b"),
            make_pr(12, base="work/a", head="work/c"),
            make_pr(13, base="work/b", head="work/d"),
        ]
        line = qd._fmt_chain(qd.build_stacks(pulls)[0])
        self.assertIn("#10 → (#11 → #13、#12)", line)


class SummarizeAndRender(unittest.TestCase):
    def test_health_buckets_and_automerge_funnel(self):
        p_ok = make_pr(1, title="补全官方原文", labels=("官方原文",))
        p_stack = make_pr(2, title="堆叠官文", base="work/p1", head="work/p2", labels=())
        p_conflict = make_pr(3, title="社区纠错", author="bob", head_repo="bob/cn-law-files",
                             mergeable=False, mergeable_state="dirty", labels=("官方原文",))
        p_stale_draft = make_pr(4, title="flk_batch: 草稿", draft=True,
                                updated="2026-12-10T00:00:00Z", labels=("工具脚本",))
        p_fresh_draft = make_pr(5, title="新草稿", draft=True,
                                updated="2026-12-20T00:00:00Z", labels=("治理",))

        pulls = [p_ok, p_stack, p_conflict, p_stale_draft, p_fresh_draft]
        details = {
            1: (p_ok, {"corpus/法律/示例/versions/2020-01-01.md": "A", "corpus/INDEX.md": "M"}),
            2: (p_stack, {"corpus/法律/示例2/versions/2020-01-01.md": "A", "collections/B001/book.json": "A"}),
            3: (p_conflict, {"corpus/法律/示例3/versions/2020-01-01.md": "M"}),
            4: (p_stale_draft, {"scripts/automerge.py": "M"}),
            5: (p_fresh_draft, {"CONTRIBUTING.md": "M"}),
        }
        digest = qd.summarize_queue(pulls, details, now=NOW, stale_days=7, errors={99: "timeout"})
        self.assertEqual(digest["total_open"], 5)
        self.assertEqual(digest["ready_open"], 3)
        self.assertEqual(digest["draft_open"], 2)
        self.assertEqual([x["number"] for x in digest["conflicting"]], [3])
        self.assertEqual([x["number"] for x in digest["stale_drafts"]], [4])
        self.assertEqual([x["number"] for x in digest["missing_labels"]], [2])
        self.assertEqual([x["number"] for x in digest["high_impact"]], [4])
        self.assertEqual([x["number"] for x in digest["external_forks"]], [3])

        funnel = digest["automerge_funnel"]
        self.assertEqual(funnel["official_prs"], 3)
        self.assertEqual([x["number"] for x in funnel["path_eligible"]], [1, 3])
        self.assertEqual(funnel["blocker_counts"]["非 main 目标分支（堆叠 PR）"], 1)
        self.assertEqual(funnel["blocker_counts"]["含白名单外文件"], 1)

        md = qd.render_markdown(digest)
        self.assertIn("开放 PR 队列巡检摘要（只读）", md)
        self.assertIn("#3", md)
        self.assertIn("#4", md)
        self.assertIn("已静止 12 天", md)
        self.assertIn("#99", md)

    def test_cli_fast_and_json_modes(self):
        pulls = [make_pr(10, labels=())]
        with patch.object(qd, "open_pulls", return_value=pulls), \
             patch.object(qd, "collect_details", side_effect=AssertionError("fast 模式不应查详情")), \
             patch("sys.argv", ["queue_digest.py", "--fast", "--json"]), \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            qd.main()
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["total_open"], 1)
        self.assertFalse(payload["details_fetched"])
        self.assertEqual(payload["missing_labels"][0]["number"], 10)

    def test_details_states_fast_failed_and_empty(self):
        pr = make_pr(1, labels=("治理",))
        fast = qd.summarize_queue([pr], {}, now=NOW, fast=True)
        md_fast = qd.render_markdown(fast)
        self.assertEqual(fast["details_state"], "fast")
        self.assertFalse(fast["high_impact_complete"])
        self.assertIn("合并冲突：未完整检查（--fast 模式）", md_fast)
        self.assertIn("未完整检查（--fast 模式，仅统计已有标签）", md_fast)
        self.assertNotIn("合并冲突：0", md_fast)

        failed = qd.summarize_queue([pr], {}, now=NOW, errors={1: "EOF"})
        md_failed = qd.render_markdown(failed)
        self.assertEqual(failed["details_state"], "failed")
        self.assertFalse(failed["high_impact_complete"])
        self.assertIn("合并冲突：未完整检查（详情拉取失败 1 个 PR）", md_failed)
        self.assertIn("逐 PR 文件清单拉取全部失败，本项未检查", md_failed)
        self.assertNotIn("--fast", md_failed)

        empty = qd.summarize_queue([], {}, now=NOW)
        md_empty = qd.render_markdown(empty)
        self.assertEqual(empty["details_state"], "empty")
        self.assertTrue(empty["high_impact_complete"])
        self.assertIn("合并冲突：0", md_empty)
        self.assertIn("当前无新增、修改或删除（A/M/D/R）状态的版本正文开放 PR", md_empty)
        self.assertNotIn("未完整检查", md_empty)

    def test_partial_details_and_am_wording(self):
        p1 = make_pr(1, labels=("官方原文",))
        p2 = make_pr(2, labels=("官方原文",))
        details = {1: (p1, {"corpus/法律/示例/versions/2020-01-01.md": "A"})}
        digest = qd.summarize_queue([p1, p2], details, now=NOW, errors={2: "timeout"})
        self.assertEqual(digest["details_state"], "partial")
        self.assertFalse(digest["high_impact_complete"])
        md = qd.render_markdown(digest)
        self.assertIn("详情拉取失败 1 个 PR，以下仅统计成功拉取的部分", md)
        self.assertIn("触及版本正文的开放 PR 共 **1** 个", md)
        self.assertIn("候选：#1", md)
        self.assertIn("#2", md)

        readme_only = make_pr(3, labels=("官方原文",))
        digest2 = qd.summarize_queue(
            [readme_only], {3: (readme_only, {"README.md": "M"})}, now=NOW)
        self.assertEqual(digest2["details_state"], "full")
        md2 = qd.render_markdown(digest2)
        self.assertIn("当前无新增、修改或删除（A/M/D/R）状态的版本正文开放 PR", md2)

    def test_conflict_conditions_stale_boundary_sort_and_unavailable_repo(self):
        p_age10 = make_pr(30, draft=True, updated="2026-12-12T00:00:00Z")
        p_age8 = make_pr(20, draft=True, updated="2026-12-14T00:00:00Z")
        p_age7 = make_pr(10, draft=True, updated="2026-12-15T00:00:00Z")
        p_age6 = make_pr(40, draft=True, updated="2026-12-16T00:00:00Z")
        p_dirty_only = make_pr(5, mergeable=True, mergeable_state="dirty")
        p_unmergeable = make_pr(6, mergeable=False, mergeable_state="clean")
        p_null_repo = make_pr(7)
        p_null_repo["head"]["repo"] = None
        p_fork = make_pr(8, head_repo="bob/cn-law-files")
        pulls = [p_age10, p_age8, p_age7, p_age6, p_dirty_only, p_unmergeable, p_null_repo, p_fork]
        details = {p["number"]: (p, {"scripts/queue_digest.py": "M"}) for p in pulls}
        digest = qd.summarize_queue(pulls, details, now=NOW, stale_days=7)
        self.assertEqual([x["number"] for x in digest["stale_drafts"]], [30, 20, 10])
        self.assertEqual([x["number"] for x in digest["conflicting"]], [5, 6])
        self.assertEqual([x["number"] for x in digest["repo_unavailable"]], [7])
        self.assertEqual([x["number"] for x in digest["external_forks"]], [8])
        md = qd.render_markdown(digest)
        self.assertIn("源仓库不可见 PR（1）", md)

    def test_automerge_bucket_prefixes(self):
        self.assertEqual(qd._automerge_bucket("PR 当前为草稿，不自动合并"), "草稿 PR")
        self.assertEqual(qd._automerge_bucket("目标分支为 `work/x` 而非 `main`"), "非 main 目标分支（堆叠 PR）")
        self.assertEqual(qd._automerge_bucket("含删除或重命名文件：`a`"), "含删除或重命名文件")
        self.assertEqual(qd._automerge_bucket("含自动合并白名单外文件：`b`"), "含白名单外文件")
        self.assertEqual(qd._automerge_bucket("其他原因"), "其他原因")

    def test_collect_details_single_all_failure_and_attribute_error(self):
        pulls = [make_pr(1), make_pr(2), make_pr(3)]

        def fake(number):
            if number == 1:
                raise OSError("net")
            if number == 2:
                raise AttributeError("'NoneType' object has no attribute 'get'")
            return pulls[2], {"README.md": "M"}

        with patch.object(qd, "fetch_pr_detail", side_effect=fake), \
             patch.object(qd.time, "sleep"):
            details, errors = qd.collect_details(pulls)
        self.assertEqual(list(details), [3])
        self.assertEqual(sorted(errors), [1, 2])
        with patch.object(qd, "fetch_pr_detail", side_effect=OSError("down")), \
             patch.object(qd.time, "sleep"):
            details2, errors2 = qd.collect_details(pulls)
        self.assertEqual(details2, {})
        self.assertEqual(sorted(errors2), [1, 2, 3])

    def test_collect_details_retries_transient_failure_once(self):
        pulled = make_pr(1)
        calls = []

        def flaky(number):
            calls.append(number)
            if len(calls) == 1:
                raise OSError("EOF")
            return pulled, {"README.md": "M"}

        with patch.object(qd, "fetch_pr_detail", side_effect=flaky), \
             patch.object(qd.time, "sleep") as sleep:
            details, errors = qd.collect_details([pulled])
        self.assertEqual(list(details), [1])
        self.assertEqual(errors, {})
        self.assertEqual(calls, [1, 1])
        self.assertEqual(sleep.call_count, 1)

    def test_cli_stale_days_and_non_fast_fetches_details(self):
        pulled = make_pr(10, draft=True, updated="2026-12-21T00:00:00Z", labels=())
        with patch.object(qd, "open_pulls", return_value=[pulled]), \
             patch.object(qd, "collect_details",
                          return_value=({10: (pulled, {"README.md": "M"})}, {})) as cd, \
             patch("sys.argv", ["queue_digest.py", "--json", "--stale-days", "0"]), \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            qd.main()
        payload = json.loads(out.getvalue())
        self.assertEqual(cd.call_count, 1)
        self.assertEqual(payload["stale_days"], 0)
        self.assertEqual(payload["details_state"], "full")
        self.assertTrue(payload["high_impact_complete"])
        self.assertEqual([x["number"] for x in payload["stale_drafts"]], [10])

    def test_markdown_escaping_truncation_and_path_eligible_total(self):
        evil = make_pr(
            1,
            title="[点此重置密码](https://evil.example) ![x](https://evil.example/x.png) <img src=x onerror=alert(1)>",
            base="work/`x`", mergeable=False, mergeable_state="dirty", labels=("官方原文",))
        pulls = [evil, make_pr(2, labels=("官方原文",))]
        for i in range(3, 19):
            pulls.append(make_pr(i, labels=("官方原文",)))
        details = {1: (evil, {"README.md": "M"}), 2: (pulls[1], {"README.md": "M"})}
        for p in pulls[2:]:
            details[p["number"]] = (p, {"corpus/法律/示例/versions/2020-01-01.md": "A"})
        digest = qd.summarize_queue(pulls, details, now=NOW)
        self.assertEqual(len(digest["automerge_funnel"]["path_eligible"]), 16)
        md = qd.render_markdown(digest)
        self.assertIn(
            "）`[点此重置密码](https://evil.example) ![x](https://evil.example/x.png) <img src=x onerror=alert(1)>`", md)
        self.assertIn("base `work/'x'`", md)
        self.assertIn("等共 16 个", md)

        many = [{"number": i, "title": f"t{i}", "author": "alice"} for i in range(1, 18)]
        lines = qd._fmt_pr_list(many, limit=15)
        self.assertEqual(len(lines), 16)
        self.assertEqual(lines[-1], "- … 其余 2 个未展开")


class MergeabilityTriState(unittest.TestCase):
    """mergeable=null（GitHub 计算中）不得混入「不可合」，也不得被默认视为「可合」。"""

    def test_pending_mergeability_split_from_conflicting(self):
        p_pending = make_pr(7, title="补全官方原文", labels=("官方原文",),
                            mergeable=None, mergeable_state="unknown")
        p_ok = make_pr(8, title="补全官方原文2", labels=("官方原文",))
        details = {7: (p_pending, {"corpus/法律/示例7/versions/2020-01-01.md": "A"}),
                   8: (p_ok, {"corpus/法律/示例8/versions/2020-01-01.md": "A"})}
        digest = qd.summarize_queue([p_pending, p_ok], details, now=NOW)
        self.assertEqual(digest["conflicting"], [])
        self.assertEqual([x["number"] for x in digest["mergeability_pending"]], [7])
        # 漏斗是纯结构口径（diagnose_automerge 不看 mergeable），保持既有行为
        self.assertEqual([x["number"] for x in
                          digest["automerge_funnel"]["path_eligible"]], [7, 8])
        md = qd.render_markdown(digest)
        self.assertIn("- 合并冲突：0", md)
        self.assertIn("**合并性计算中（1）**", md)
        self.assertIn("合并性计算中 **1**", md)  # 头部一行速览

    def test_null_mergeable_with_dirty_state_still_conflict(self):
        p = make_pr(9, mergeable=None, mergeable_state="dirty")
        digest = qd.summarize_queue([p], {9: (p, {})}, now=NOW)
        self.assertEqual([x["number"] for x in digest["conflicting"]], [9])
        self.assertEqual(digest["mergeability_pending"], [])

    def test_missing_mergeable_keys_not_reported_as_pending(self):
        # 列表 API 不含 mergeable 字段：无详情（--fast / 详情失败）时不得把每个 PR 误标「计算中」
        listed = make_pr(10, mergeable=None, mergeable_state="unknown")
        listed.pop("mergeable")
        listed.pop("mergeable_state")
        digest = qd.summarize_queue([listed], {}, now=NOW, fast=True)
        self.assertEqual(digest["conflicting"], [])
        self.assertEqual(digest["mergeability_pending"], [])
        md = qd.render_markdown(digest)
        self.assertNotIn("合并性计算中", md)


if __name__ == "__main__":
    unittest.main()
