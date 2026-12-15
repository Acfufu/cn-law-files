import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import board
import community
import reviews


class ReviewTasks(unittest.TestCase):
    def test_exact_task_and_competing_pr(self):
        for pool, kind in (("V101", "verify"), ("D001", "diff"), ("D003", "diff")):
            code = reviews.ident(pool, "source")
            busy = board.pr_tasks([{"head": {"ref": "patch"}, "title": f"[{code}] 核对"}])
            self.assertEqual(busy, {code})
            with patch.object(reviews, "pending", return_value=[{"任务号": code}]):
                self.assertEqual(community.choose([pool], set(), code, kind)["任务号"], code)
                self.assertIsNone(community.choose([pool], busy, code))
            self.assertIsNone(community.choose([pool], set(), kind="official"))

    def test_record_validation_and_completion(self):
        with TemporaryDirectory() as tmp:
            code = reviews.ident("D001", "abc")
            path = Path(tmp, code + ".json")
            data = dict(任务号=code, 核对对象="abc", 依据="原件", 定位="第十条", 结论="标题异写")
            path.write_text(json.dumps(data))
            done = list(reviews.evidence(Path(tmp)))
            self.assertEqual(done, [code])
            with patch.object(reviews, "evidence", return_value=done), \
                    patch.object(reviews, "candidates", return_value=[("D001", "abc", {})]):
                self.assertEqual(list(reviews.pending(["D001"])), [])
            data["核对对象"] = "xyz"
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                list(reviews.evidence(Path(tmp)))

    def test_progress(self):
        def changed(status, owner="", remaining=0):
            row = {"Status": status, "认领人": owner, "进度": "旧"}
            with patch.object(board, "change", side_effect=lambda *a: a[-2:]):
                return list(board.progress_changes(row, {"进度": "新", "剩余": remaining}, {}, {}))
        self.assertEqual(changed("待领取"), [("进度", "新"), ("Status", "已完成")])
        self.assertEqual(changed("已完成", remaining=1)[-1], ("Status", "待领取"))
        self.assertEqual(changed("有阻塞"), [("进度", "新")])
        self.assertEqual(changed("处理中", "owner"), [])
        self.assertEqual(changed("待领取", "owner"), [("进度", "新")])
