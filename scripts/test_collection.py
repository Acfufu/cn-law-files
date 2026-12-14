from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import audit
import history
import progress
import retire


class Collection(unittest.TestCase):
    def setUp(self):
        self.entry = {"版本编号": "a@2000-01-01", "路径": "a", "定位": "a.txt"}
        self.book = {"类型": "待整理", "书号": "B001", "条目": [self.entry]}
        self.docs = {"a": {"版本编号": self.entry["版本编号"], "版本": "2000-01-01",
                           "名称": "法", "来源": "https://example.gov.cn/a",
                           "校对状态": "机器校验", "获取方式": "官方原文"}}

    def test_retirement_conditions(self):
        self.assertTrue(retire.eligible(self.book, self.docs))
        for overrides in [{"获取方式": "文本提取"}, {"校对状态": "待核验"}, {"版本编号": "b"}]:
            self.assertFalse(retire.eligible(self.book, {"a": dict(self.docs["a"], **overrides)}))
        self.assertFalse(retire.eligible(dict(self.book, 条目=[]), self.docs))
        self.assertFalse(retire.eligible(self.book, {}))
        self.book["退出记录"] = {"日期": "2026-12-14", "退出前提交": "a"*40, "字节": 99,
                                 "核对条数": 1, "清单摘要": retire.manifest(self.book)}
        retire.validate(self.book, self.docs)
        self.entry["定位"] = "b.txt"
        with self.assertRaises(ValueError):
            retire.validate(self.book, self.docs)

    def test_missing_members_and_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(audit, "read_version",
                return_value=(self.docs["a"], "# 法\n\n第一条 正文")):
            path = Path(tmp) / "raw.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr("a.txt", "第一条正文")
            b = dict(self.book, 原件=str(path), 摘要=audit.digest(path))
            self.assertEqual(audit.inspect(b), {"文字一致": 1})
            self.assertEqual(audit.compare(b"wrong", self.entry), "文字差异")
            with ZipFile(path, "a") as archive:
                archive.writestr("extra.pdf", "other")
            b["摘要"] = audit.digest(path)
            with self.assertRaises(ValueError):
                audit.inspect(b)

    def test_denominators(self):
        books = [self.book, dict(self.book, 条目=[]), dict(self.book, 类型="附件"),
                 dict(self.book, 类型="重复"), dict(self.book, 类型="待检查", 条目=[]),
                 dict(self.book, 条目=[self.entry, {"路径": None}])]
        counts, _ = progress.book_counts(books, self.docs)
        self.assertEqual([counts[k] for k in ("原件", "全部官方", "条目", "官方原文", "待检查")],
                         [4, 1, 3, 2, 1])

    def test_snapshot_matches(self):
        self.docs["a"]["官网链接"] = history.FLK + "a"
        data = ["header", "a\t法\t2000-01-01\t甲\t法律", "b\t法\t2000-01-01\t甲\t法律",
                "c\t其他\t\t乙\t法律", "d\t法\t2001-02-01\t甲\t法律",
                "e\t新\t2001-02-01\t乙\t法律"]
        with patch.object(Path, "read_text", return_value="\n".join(data)):
            rows = list(history.reconcile(self.docs, []))
        self.assertEqual([row[0] for row in rows], ["编号关联", "同名同日", "日期待查", "同名异日", "名称未匹配"])
