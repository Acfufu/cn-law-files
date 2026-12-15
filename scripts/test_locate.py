import hashlib
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import locate
import versions

ARTICLE_HEAD = re.compile(r"^(第[一二三四五六七八九十]+条) ")


def make_units(text):
    lines = text.split("\n")
    units = []
    for index, line in enumerate(lines):
        match = ARTICLE_HEAD.match(line)
        if not match:
            continue
        label = match.group(1)
        units.append({"kind": "article", "label": label, "number": locate.parse_number(label)[0],
                      "line_start": index + 1, "line_end": index + 1,
                      "chars": len(line), "text_sha256": hashlib.sha256(line.encode()).hexdigest()})
    return units


def make_row(doc_id, title, authority, version, source_file, document_number=None):
    text = Path(source_file).read_text()
    return {
        "doc_id": doc_id, "version_id": doc_id + "@" + version, "title": title,
        "category": "司法解释", "authority": authority, "version": version,
        "document_number": document_number, "source": "https://example.org/x",
        "method": "官方原文", "verification": "机器校验",
        "source_file": str(source_file), "source_sha256": "", "layer": "article",
        "units": make_units(text),
    }


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        text_a = "第一条 甲。\n\n第二条 乙。\n\n第三条 诉讼时效期间的计算。\n"
        self.source_a = self.root / "a.md"
        self.source_a.write_text(text_a)
        self.source_a2 = self.root / "a2.md"
        self.source_a2.write_text(text_a)
        self.source_b = self.root / "b.md"
        self.source_b.write_text("第一条 丙。\n\n第二条 丁。\n")
        self.rows = [
            make_row("CN-SFJS-A", "示例规定", "最高人民法院", "2020-01-01", self.source_a),
            make_row("CN-SFJS-A", "示例规定", "最高人民法院", "2021-06-01", self.source_a2),
            make_row("CN-FL-B", "示例规定", "全国人民代表大会", "2019-01-01", self.source_b),
        ]
        self.db = locate.build_index(self.rows)

    def test_build_and_search_long(self):
        hits = locate.search(self.db, "诉讼时效")
        self.assertEqual([hit["label"] for hit in hits], ["第三条", "第三条"])
        self.assertEqual({hit["doc_id"] for hit in hits}, {"CN-SFJS-A"})

    def test_search_short_uses_like(self):
        hits = locate.search(self.db, "甲")
        self.assertEqual({hit["label"] for hit in hits}, {"第一条"})
        self.assertEqual({hit["doc_id"] for hit in hits}, {"CN-SFJS-A"})

    def test_search_excerpt_and_fields(self):
        hits = locate.search(self.db, "乙")
        self.assertEqual(hits[0]["verification"], "机器校验")
        self.assertEqual(hits[0]["text_sha256"], hashlib.sha256("第二条 乙。".encode()).hexdigest())
        self.assertTrue(hits[0]["excerpt"].startswith("第二条"))

    def test_sha_mismatch_raises(self):
        self.source_a.write_text("改。第一条 甲。\n\n第二条 乙。\n\n第三条 诉讼时效期间的计算。\n")
        with self.assertRaises(ValueError):
            locate.build_index(self.rows)

    def test_resolve_pool_first_and_ambiguous(self):
        self.assertEqual(locate.resolve("示例规定", self.rows),
                         [("CN-FL-B", "全国人民代表大会"), ("CN-SFJS-A", "最高人民法院")])
        result = locate.locate_article(self.rows, "示例规定")
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(len(result["candidates"]), 2)

    def test_resolve_by_document_number(self):
        self.rows[0]["document_number"] = "法释〔2026〕1号"
        result = locate.locate_article(self.rows, "法释〔2026〕1号")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["doc_id"], "CN-SFJS-A")

    def test_not_found_falls_through_lookup(self):
        with patch.object(versions, "lookup", lambda name, category=None: []):
            self.assertEqual(locate.locate_article(self.rows, "不存在的法规"),
                             {"status": "not_found", "query": "不存在的法规"})

    def test_resolve_lookup_false_never_scans_corpus(self):
        def explode(name, category=None):
            raise AssertionError("lookup=False 不应扫描全库 metadata")

        with patch.object(versions, "lookup", explode):
            self.assertEqual(locate.resolve("不存在的法规", self.rows, lookup=False), [])
            self.assertEqual([pair[0] for pair in locate.resolve("示例规定", self.rows, lookup=False)],
                             ["CN-FL-B", "CN-SFJS-A"])

    def test_lookup_fallback_finds_pool_doc(self):
        with patch.object(versions, "lookup",
                          lambda name, category=None: [("CN-SFJS-A", "最高人民法院", Path("m.yaml"))]):
            result = locate.locate_article(self.rows, "旧名称", number="第一条")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["version_id"], "CN-SFJS-A@2021-06-01")
        self.assertEqual(result["body"], "第一条 甲。")

    def test_article_latest_version_and_pin(self):
        result = locate.locate_article(self.rows, "示例规定", number="第二条", doc="CN-SFJS-A")
        self.assertEqual(result["version_id"], "CN-SFJS-A@2021-06-01")
        self.assertEqual(result["body"], "第二条 乙。")
        result = locate.locate_article(self.rows, "示例规定", number="第二条", doc="CN-SFJS-A",
                                       version="2020-01-01")
        self.assertEqual(result["version_id"], "CN-SFJS-A@2020-01-01")
        self.assertEqual(result["body"], "第二条 乙。")

    def test_article_number_not_found_lists_other_versions(self):
        result = locate.locate_article(self.rows, "示例规定", number="第三条", doc="CN-FL-B")
        self.assertEqual(result["status"], "not_found")
        self.assertEqual(result["other_versions_with_number"], [])

    def test_article_without_number_lists_units(self):
        result = locate.locate_article(self.rows, "示例规定", doc="CN-SFJS-A")
        self.assertEqual(result["status"], "ok")
        self.assertEqual([unit["label"] for unit in result["units"]],
                         ["第一条", "第二条", "第三条"])
        self.assertIn("provenance", result)

    def test_versions_of_lists_all_versions(self):
        result = locate.versions_of(self.rows, "示例规定", doc="CN-SFJS-A")
        self.assertEqual(result["status"], "ok")
        versions_list = result["docs"][0]["versions"]
        self.assertEqual([row["version"] for row in versions_list], ["2021-06-01", "2020-01-01"])

    def test_parse_number(self):
        self.assertEqual(locate.parse_number(3), (3, None))
        self.assertEqual(locate.parse_number("第三条"), (3, None))
        self.assertEqual(locate.parse_number("第三条之二"), (3, 2))
        self.assertEqual(locate.parse_number("第十七条之一"), (17, 1))
        with self.assertRaises(ValueError):
            locate.parse_number("第三条第二款")

    def test_unit_by_number_and_body(self):
        row = self.rows[0]
        self.assertEqual(locate.unit_by_number(row, 3)["label"], "第三条")
        self.assertIsNone(locate.unit_by_number(self.rows[2], 3))
        row["units"].append({"kind": "article", "label": "第三条之二", "number": 3, "sub": 2,
                             "line_start": 5, "line_end": 5, "chars": 9, "text_sha256": "x"})
        self.assertEqual(locate.unit_by_number(row, 3)["label"], "第三条")
        self.assertEqual(locate.unit_by_number(row, 3, 2)["label"], "第三条之二")
        self.assertEqual(locate.unit_body(row, locate.unit_by_number(row, 1)), "第一条 甲。")


if __name__ == "__main__":
    unittest.main()