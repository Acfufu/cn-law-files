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
        with patch.object(history, "snapshot_rows", return_value=data[1:]):
            rows = list(history.reconcile(self.docs, []))
        self.assertEqual([row[0] for row in rows], ["编号关联", "同名同日", "日期待查", "同名异日", "名称未匹配"])

    def test_official_id_unique(self):
        first = self.docs["a"]
        first["来源"] = history.FLK + "a1"
        second = dict(first, 版本编号="b@2010-01-01",
                      来源="http://FLK.NPC.GOV.CN/detail/?from=search&id=A1#top")
        with self.assertRaisesRegex(ValueError, "a1.*a@2000.*b@2010"):
            history.reference_index({"a": first, "b": second}, [])
        self.assertIsNone(history.flk_id("https://example.org/detail?id=a1"))
        with self.assertRaisesRegex(ValueError, "不唯一"):
            history.flk_id(history.FLK + "a1&id=b2")

    def test_hints_and_repeated_book_mappings(self):
        self.docs["a"]["来源"] = history.FLK + "a1"
        self.entry["官网链接"] = history.FLK + "a1"
        with patch("builtins.print") as warn:
            history.reference_index(self.docs, [self.book, self.book])
            warn.assert_not_called()
            self.docs["b"] = dict(self.docs["a"], 版本编号="b@2000-01-01", 获取方式="文本提取",
                                  来源="rawdata/原件", 官网链接=history.FLK + "a1")
            history.reference_index(self.docs, [self.book])
            warn.assert_called_once_with("官网线索关联冲突", "a1", "a@2000-01-01 / b@2000-01-01")

    def test_number_variants_only_warn(self):
        self.docs["a"]["文号"] = "法释〔2021〕24号"
        self.docs["b"] = dict(self.docs["a"], 版本编号="b@2021-12-30", 文号="法释 [２０２１] ２４ 号")
        self.docs["c"] = dict(self.docs["a"], 版本编号="c@2021-12-30", 文号="法发（2021）24号")
        with patch("builtins.print") as warn:
            history.reference_index(self.docs, [])
            warn.assert_called_once_with("文号重复，请核查", "法释〔2021〕24号", "a@2000-01-01 / b@2021-12-30")

    def test_lawtext_supplement(self):
        row = "a"*32 + "\t条例\t2024-12-06\t国务院\t行政法规"
        other = "b"*32 + row[32:]
        self.assertEqual(history.merge_rows([other], [], [row]), [row, other])
        with self.assertRaises(ValueError):
            history.merge_rows([row], [], [row])
        with self.assertRaises(ValueError):
            history.merge_rows([], [], [row.replace("12-06", "02-30")])

    def test_supplement(self):
        base = ["b"*32 + "\t原文\t2020-01-01\t甲\t法律"]
        dated = ["a"*32 + "\t新增\t2024-05-01\t\t地方法规"]
        blank = ["a"*32 + "\t新增\t\t\t地方法规"]
        self.assertEqual(history.merge_rows(base, dated), [*dated, *base])
        self.assertEqual(history.merge_rows(base, blank), [*blank, *base])
        with self.assertRaisesRegex(ValueError, "增补记录应为五列"):
            history.merge_rows(base, ["a"*32 + "\t新增\t地方法规"])
        with self.assertRaisesRegex(ValueError, "增补记录格式无效"):
            history.merge_rows(base, ["a"*32 + "\t \t2024-05-01\t\t法律"])
        with self.assertRaisesRegex(ValueError, "增补记录字段含多余空白"):
            history.merge_rows(base, ["a"*32 + "\t新增\t2024-05-01\t甲\t地方法规 "])
        with self.assertRaisesRegex(ValueError, "增补记录日期格式无效"):
            history.merge_rows(base, ["a"*32 + "\t新增\t20210728\t\t法律"])
        with self.assertRaisesRegex(ValueError, "重复索引号"):
            history.merge_rows(base, ["b"*32 + "\t冲突\t2021-02-01\t乙\t法律"])

    def test_secondary_links(self):
        from versions import banner
        m = self.docs["a"]
        m["数据库链接"] = history.FLK + "a"*32
        self.assertIn(m["来源"], banner(m))
        self.assertIn(m["数据库链接"], banner(m))
        self.assertEqual(history.reference_index(self.docs, [])["a"*32], {"a"})
        m["数据库链接"] = "https://example.com"
        with self.assertRaises(ValueError):
            banner(m)
