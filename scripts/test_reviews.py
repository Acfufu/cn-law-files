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

    def test_gap_grouping_and_completion(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog, hints = root / "catalog", root / "hints"
            catalog.write_text("header\nid\t2000-01-01\t公布日期\t甲\t机器校验\tpath\n")
            hints.write_text("header\n异写待辨\t乙\t2001-01-01\t1\tB001#1\t乙法\n")
            for book in ("B001", "B002"):
                folder = root / book
                folder.mkdir()
                entries = [dict(名称=n, 版本="2001-01-01", 路径=None, 定位=n) for n in "甲乙丙"]
                entries.append(dict(名称="丁", 版本="待核实", 路径=None, 定位="表"))
                entries.append(dict(名称="戊", 版本="待核实", 路径="done", 定位="页"))
                (folder / "book.json").write_text(json.dumps(dict(书号=book, 类型="待整理", 条目=entries)))
            rows = list(reviews.gap_candidates(root, catalog, hints))
            self.assertEqual([p for p, _, _ in rows], ["D004", "D004", "D005", "D006", "D006"])
            self.assertEqual(len(rows[2][2]["引用"]), 2)
            self.assertNotEqual(rows[3][1], rows[4][1])

    def test_gap_respects_book_claims(self):
        row = ("D005", "甲", {"引用": [{"书号": "B001"}, {"书号": "B002"}]})
        code = reviews.ident("D005", "甲")
        keys = ["B001", "B002", "D005"]
        with patch.object(reviews, "gap_candidates", return_value=[row]):
            self.assertEqual(community.choose(keys, set(), code)["任务号"], code)
            self.assertIsNone(community.choose(keys, {"B002"}, kind="gap"))
            self.assertIsNone(community.choose(keys[1:], set(), code))
            self.assertIsNone(community.choose(keys, {code}, code))
            self.assertIsNone(community.choose(keys, {code}, "B001"))

    def test_changed_version_reopens_check(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "version")
            path.write_bytes(b"first")
            digest = reviews.hashlib.sha256(path.read_bytes()).hexdigest()
            proof = {"id": ("文字一致", "doc@date", digest)}
            rows = [[["doc", "date", str(path)]], [["id", "文字一致", "doc@date"]]]
            with patch.object(reviews, "records", side_effect=rows * 2), \
                    patch.object(reviews, "proofs", return_value=proof), \
                    patch.object(reviews, "read_version", return_value=({}, "")), \
                    patch.object(reviews, "is_official", return_value=False):
                self.assertEqual(list(reviews.candidates(["V101"])), [])
                path.write_bytes(b"changed")
                self.assertEqual(len(list(reviews.candidates(["V101"]))), 1)

    def test_confirmed_edition_stays_open_until_linked(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog, hints = root / "catalog", root / "hints"
            catalog.write_text("header\nid\t2000-01-01\t公布日期\t甲\t机器校验\tpath\n")
            hints.write_text("header\n")
            folder = root / "B001"
            folder.mkdir()
            proof = dict(题名="甲", 日期="2001-01-01", 来源="https://www.gov.cn/example", 说明="第2号令")
            entry = dict(名称="甲", 版本="2001-01-01", 路径=None, 定位="页", 缺版依据=proof)

            def pools():
                (folder / "book.json").write_text(json.dumps(dict(书号="B001", 类型="待整理", 条目=[entry])))
                return [p for p, _, _ in reviews.gap_candidates(root, catalog, hints)]

            self.assertEqual(pools(), ["D005"])
            for field in proof:
                original = proof[field]
                proof[field] = ""
                self.assertEqual(pools(), ["D004"])
                proof[field] = original
            catalog.write_text(catalog.read_text() + "id\t2001-01-01\t公布日期\t甲\t机器校验\tnew\n")
            self.assertEqual(pools(), ["D004"])
            entry["路径"] = "new"
            self.assertEqual(pools(), [])
