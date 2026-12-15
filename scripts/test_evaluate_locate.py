import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import evaluate_locate
import locate
import versions

TEXT = "第一条 甲。\n\n第二条 乙。\n\n第三条 丙。\n\n第三条之一 丁。\n"
LABELED = (("第一条", 1, None), ("第二条", 2, None), ("第三条", 3, None), ("第三条之一", 3, 1))


def units_of(text):
    units = []
    for index, line in enumerate(text.split("\n")):
        for label, number, sub in LABELED:
            if line.startswith(label + " "):
                units.append({"kind": "article", "label": label, "number": number, "sub": sub,
                              "line_start": index + 1, "line_end": index + 1, "chars": len(line),
                              "text_sha256": hashlib.sha256(line.encode()).hexdigest()})
    return units


def row_of(doc_id, title, version, source_file, text):
    return {"doc_id": doc_id, "version_id": doc_id + "@" + version, "title": title,
            "category": "法律", "authority": "全国人民代表大会", "version": version,
            "document_number": None, "source": "https://example.org/x", "method": "官方原文",
            "verification": "机器校验", "source_file": str(source_file), "source_sha256": "",
            "layer": "article", "units": units_of(text)}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        old = self.root / "old.md"
        old.write_text("第一条 甲。\n\n第二条 旧乙。\n")
        new = self.root / "new.md"
        new.write_text(TEXT)
        other = self.root / "other.md"
        other.write_text("第一条 戊。\n")
        self.pool = [
            row_of("CN-A", "测试法", "2020-01-01", old, old.read_text()),
            row_of("CN-A", "测试法", "2021-06-01", new, TEXT),
            row_of("CN-B", "另一法", "2019-01-01", other, "第一条 戊。\n"),
        ]
        self.gold = [
            {"group": "g", "title": "测试法", "number": 2},
            {"group": "g", "title": "测试法", "number": "第三条之一"},
            {"group": "g", "title": "测试法", "number": 99},
            {"group": "g", "title": "测试法"},
            {"group": "g", "title": "池外法", "number": 1},
            {"group": "s", "title": "另一法", "number": 1, "short_title": "另一",
             "quoted_title": "另一法（修订）"},
        ]
        self.gold_path = self.root / "gold.jsonl"
        self.gold_path.write_text("".join(json.dumps(g, ensure_ascii=False) + "\n"
                                            for g in self.gold))

    def test_load_gold_requires_title(self):
        rows = evaluate_locate.load_gold(self.gold_path)
        self.assertEqual(len(rows), 6)
        bad = self.root / "bad.jsonl"
        bad.write_text('{"number": 1}\n')
        with self.assertRaises(ValueError):
            evaluate_locate.load_gold(bad)

    def test_counters_over_gold(self):
        with patch.object(versions, "lookup", lambda name, category=None: []):
            groups, misses, _ = evaluate_locate.evaluate(self.gold, self.pool)
        report = evaluate_locate.summarize(groups, misses, 1.0, self.gold_path, len(self.gold))
        overall = report["overall"]
        self.assertEqual(overall["rows"], 6)
        self.assertEqual(overall["title_pool"], 5)
        self.assertEqual(overall["title_unresolved"], 1)
        self.assertEqual(overall["title_only"], 1)
        self.assertEqual(overall["number_latest"], 3)
        self.assertEqual(overall["number_missing"], 1)
        self.assertEqual(overall["number_queries"], 4)
        self.assertEqual(overall["title_resolve_rate"], 0.8333)
        self.assertEqual(overall["number_latest_rate"], 0.75)
        self.assertEqual(overall["number_any_version"], 3)
        self.assertEqual(overall["short_title_miss"], 1)
        self.assertEqual(overall["quoted_unresolved"], 1)
        self.assertEqual(overall["quoted_differs"], 1)
        self.assertEqual({m["reason"] for m in misses}, {"unresolved", "number_missing",
                                                         "quoted_unresolved"})
        group = report["by_group"]["g"]
        self.assertEqual((group["rows"], group["title_pool"], group["title_unresolved"]), (5, 4, 1))
        self.assertEqual((group["number_latest"], group["number_missing"], group["title_only"]),
                         (2, 1, 1))
        self.assertEqual(group["number_queries"], 3)
        self.assertEqual(group["number_latest_rate"], 0.6667)

    def test_title_only_rows_excluded_from_number_denominator(self):
        gold = [{"group": "t", "title": "测试法"}]
        with patch.object(versions, "lookup", lambda name, category=None: []):
            groups, _, _ = evaluate_locate.evaluate(gold, self.pool)
        report = evaluate_locate.summarize(groups, [], 1.0, self.gold_path, len(gold))
        self.assertEqual(report["overall"]["title_only"], 1)
        self.assertEqual(report["overall"]["number_queries"], 0)
        self.assertIsNone(report["overall"]["number_latest_rate"])

    def test_sub_article_number_lookup(self):
        with patch.object(versions, "lookup", lambda name, category=None: []):
            groups, _, _ = evaluate_locate.evaluate(self.gold, self.pool)
        self.assertEqual(groups["g"]["number_latest"], 2)

    def test_expected_anchors(self):
        gold = [{"group": "e", "title": "测试法", "number": 2, "expected": 2},
                {"group": "e", "title": "测试法", "number": 9, "expected": 88}]
        path = self.root / "expected.jsonl"
        path.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in gold))
        with patch.object(versions, "lookup", lambda name, category=None: []):
            groups, misses, _ = evaluate_locate.evaluate(gold, self.pool)
        report = evaluate_locate.summarize(groups, misses, 1.0, path, len(gold))
        self.assertEqual(report["overall"]["expected_present"], 2)
        self.assertEqual(report["overall"]["expected_latest"], 1)
        self.assertEqual(report["overall"]["expected_rate"], 0.5)
        self.assertIn("expected_missing", {m["reason"] for m in misses})

    def test_unparsable_number_is_counted_not_raised(self):
        gold = [{"group": "u", "title": "测试法", "number": "第三条第二款"}]
        with patch.object(versions, "lookup", lambda name, category=None: []):
            groups, misses, _ = evaluate_locate.evaluate(gold, self.pool)
        self.assertEqual(groups["u"]["number_unparsable"], 1)
        self.assertEqual(misses[0]["reason"], "number_unparsable")

    def test_number_missing_records_latest_version(self):
        with patch.object(versions, "lookup", lambda name, category=None: []):
            _, misses, _ = evaluate_locate.evaluate(self.gold, self.pool)
        missing = [m for m in misses if m["reason"] == "number_missing"]
        self.assertEqual(missing[0]["number"], 99)
        self.assertEqual(missing[0]["version"], "2021-06-01")
        self.assertEqual(missing[0]["versions"], 2)

    def test_empty_gold_has_no_rates(self):
        report = evaluate_locate.summarize({}, [], 0.0, Path("none.jsonl"), 0)
        self.assertIsNone(report["overall"]["title_resolve_rate"])
        self.assertIsNone(report["queries_per_s"])

    def test_build_resolver_caches_by_name_and_mode(self):
        calls = []

        def fake(name, rows=None, lookup=True):
            calls.append((name, lookup))
            return []

        with patch.object(locate, "resolve", fake):
            resolve = evaluate_locate.build_resolver(self.pool)
            resolve("测试法")
            resolve("测试法")
            resolve("测试法", lookup=False)
        self.assertEqual(calls, [("测试法", True), ("测试法", False)])


if __name__ == "__main__":
    unittest.main()