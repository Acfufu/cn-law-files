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


if __name__ == "__main__":
    unittest.main()
