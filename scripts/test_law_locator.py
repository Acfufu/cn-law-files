"""Regression checks for title resolution, numbering and reproducible source ranges."""
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from law.articles import body_offset, parse_number, slice_units, unit_by_number
from law.body import Document, digest
from law.locator import Locator, position
from law.query import query
from test_law import VID, fixture


def example(raw, path):
    doc = Document.parse(raw)
    layer, units = slice_units(raw.decode())
    return {"version_id": VID, "version": "2020-01-01", "doc_id": VID.split("@")[0],
            "category": "法律", "title": "测试法", "authority": "甲", "document_number": None,
            "method": "官方原文", "verification": "机器校验", "source": doc.meta["来源"],
            "source_sha256": digest(raw), "source_file": str(path), "layer": layer, "unit_count": len(units)}


class UnitBoundaries(unittest.TestCase):
    def test_inline_headings_and_boundaries(self):
        raw = fixture("第一条甲。\n第二条 本节第一条至\n\n第一条之一规定之罪的，乙。\n"
                      "第二章 新章\n\n### 第三条\n\n第二条第一款所列丙。\n\n附件：\n表格\n").decode()
        layer, units = slice_units(raw)
        self.assertEqual(layer, "article")
        self.assertEqual([u["label"] for u in units], ["第一条", "第二条", "第三条"])
        offset = body_offset(raw)
        self.assertEqual([position(u["line_start"], u["line_end"], offset) for u in units],
                         ["[1]", "[2, 4]", "[7, 9]"])

    def test_subarticles_never_supply_the_parent(self):
        _, units = slice_units(fixture("第五条之一 甲。\n第五条之二 乙。\n").decode())
        self.assertIsNone(unit_by_number({"units": units}, 5))
        self.assertEqual(unit_by_number({"units": units}, 5, 1)["label"], "第五条之一")
        for invalid in ["0", "一1", "第一条之零", "第九条第七款"]:
            with self.assertRaises(ValueError):
                parse_number(invalid)

    def test_known_versions_and_pending_display(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "law.md"
            raw = fixture()
            path.write_bytes(raw)
            row = example(raw, path)
            newer = {"文献编号": row["doc_id"], "版本日期": "2021-02-03", "当时名称": "示例新法",
                     "日期依据": "文件名日期", "校对状态": "待核验"}
            lookup = Locator([row], [newer])
            current = lookup.article("示例新法", "第一条")
            self.assertEqual(current["range"], "[3]")
            self.assertEqual(current["body"], "第一条 甲乙丙丁")
            self.assertTrue(current["newer_unverified_exists"])
            pending, = current["newer_unverified"]
            self.assertEqual(pending["date_basis"], "文件名日期")
            self.assertEqual(lookup.versions("测试法")["docs"][0]["unverified"], [pending])
            for result in [lookup.article(pending["version_id"], 1),
                           lookup.article("示例新法", 1, version="2021-02-03")]:
                self.assertEqual(result["reason"], "unverified")
                self.assertNotIn("body", result)
            self.assertEqual(lookup.article("测试法", 1, version="2021-01-01")["reason"], "version_missing")
            with self.assertRaisesRegex(ValueError, "不符"):
                lookup.article(VID, version="2024-01-01")
            path.write_bytes(raw + "一行\n".encode())
            with self.assertRaisesRegex(ValueError, "摘要不一致"):
                lookup.article(VID, 1)

    def test_ambiguous_does_not_pick_first(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "law.md"
            raw = fixture("第一条 甲。\n\n附件：\n\n第一条 乙。\n")
            path.write_bytes(raw)
            row = example(raw, path)
            result = Locator([row]).article(VID, 1)
            self.assertEqual(result["status"], "ambiguous")
            self.assertNotIn("body", result)
            self.assertEqual([u["range"] for u in result["candidates"]], ["[1]", "[5]"])
            self.assertEqual(result["candidates"][1]["preceding"], "附件：")
            self.assertIsNone(unit_by_number({"units": slice_units(raw.decode())[1]}, 1))


class CorpusLocator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lookup = Locator.open(Path("."))

    def test_official_text_covers_both_sides_of_wrapped_reference(self):
        key = "CN-FL-中华人民共和国刑法@2023-12-29"
        hit = self.lookup.article(key, "第二百二十条")
        text = hit["body"]
        self.assertIn("第二百一十三条至", text)
        self.assertIn("第二百一十九条之一规定之罪", text)
        self.assertTrue(text.endswith("依照本节各该条的规定处罚。"))
        self.assertEqual(hit["text_sha256"], digest(text))
        self.assertEqual(self.lookup.article(key, "219之一")["status"], "ok")
        military = self.lookup.article("CN-FL-中华人民共和国兵役法@2011-10-29", 46)
        self.assertIn("第四十五条第二款规定", military["body"])

    def test_enum_unlabeled_and_lock_only(self):
        plain = "CN-FL-中华人民共和国刑法修正案（二）@2001-08-31"
        hit = self.lookup.article(plain)
        self.assertEqual(hit["layer"], "unnumbered")
        self.assertEqual(hit["label"], None)
        self.assertTrue(hit["body"])
        self.assertEqual(self.lookup.article(plain, 1)["reason"], "unnumbered")
        enum = "CN-FL-中华人民共和国刑法修正案（十二）@2023-12-29"
        self.assertEqual(self.lookup.article(enum, "一、")["range"], self.lookup.article(enum, 1)["range"])
        self.assertEqual(self.lookup.article(enum, "第一条")["status"], "not_found")
        contract = "CN-BMGZ-个人信息出境标准合同办法@2023-02-22"
        conflict = self.lookup.article(contract, 1)
        self.assertEqual(conflict["status"], "ambiguous")
        self.assertGreaterEqual(len(conflict["candidates"]), 2)
        self.assertEqual(self.lookup.article(contract, "第十条")["status"], "ok")

    def test_explicit_event_compares_pinned_versions(self):
        key = "CN-FL-中华人民共和国刑法修正案（十二）@2023-12-29"
        args = SimpleNamespace(name=key + "#1", source=Path("."), category=None, article="165",
                               position=None, lines=False, at="2024-03-01", all=False, stats=False)
        result, = query(args)
        facts, computed = result["原始信息"], result["计算信息"]
        for side in ("变更前", "变更后"):
            item = facts[side + "条文"]
            self.assertEqual(item["版本编号"], facts[side + "版本"])
            self.assertEqual(digest(item["原文"]), item["摘要"])
        self.assertFalse(computed["同号条文对照"]["原文相同"])
        self.assertIn("监事", computed["同号条文对照"]["差异"])
        self.assertEqual(computed["时间比较"], "当日")
        args.name = facts["变更后版本"]
        single, = query(args)
        self.assertEqual(single["原始信息"]["所查片段"]["摘要"], facts["变更后条文"]["摘要"])

    def test_all_indexed_ranges_reproduce_exact_body_text(self):
        total = 0
        for key, row in self.lookup.known.items():
            hit = self.lookup.article(key)
            self.assertEqual(hit["version_id"], key)
            self.assertEqual(len(hit["units"]), row["unit_count"], key)
            doc = Document.parse(Path(row["source_file"]).read_bytes(), key)
            doc.require_official()
            for unit in hit["units"]:
                self.assertEqual(digest(doc.body.select(unit["range"])), unit["text_sha256"], key)
                total += 1
        db = sqlite3.connect("file:.cache/law.sqlite?mode=ro", uri=True)
        try:
            expected = db.execute(
                "SELECT COUNT(*) FROM units u JOIN versions v ON v.version_id = u.version_id "
                "WHERE v.in_pool = 1 AND v.method = '官方原文' AND v.verification = '机器校验'"
            ).fetchone()[0]
        finally:
            db.close()
        self.assertEqual(total, expected)
