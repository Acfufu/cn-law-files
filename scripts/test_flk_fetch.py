import json
import tempfile
import unittest
from pathlib import Path

import flk_fetch


class ParseDetail(unittest.TestCase):
    def test_publish_date_from_detail_payload(self):
        payload = {
            "title": "晋中市人民代表大会常务委员会关于修改…的决定",
            "office": "晋中市人民代表大会常务委员会",
            "publish": "2026-08-06",
            "zdjgName": "晋中市人民代表大会常务委员会",
        }
        rec = flk_fetch.parse_detail(payload)
        self.assertEqual(rec["publish"], "2026-08-06")
        self.assertEqual(rec["agency"], "晋中市人民代表大会常务委员会")

    def test_zdjg_preferred_over_office(self):
        rec = flk_fetch.parse_detail({"office": "X", "zdjgName": "Y", "publish": "2021-07-28"})
        self.assertEqual(rec["agency"], "Y")

    def test_gbrq_from_live_endpoint(self):
        # 2026-12-15 会话实测:law-search/flfgDetails 用 gbrq 键
        rec = flk_fetch.parse_detail({"gbrq": "2026-08-06", "zdjgName": "晋中市人民代表大会常务委员会",
                                      "title": "晋中市…决定"})
        self.assertEqual(rec["publish"], "2026-08-06")

    def test_publish_variants(self):
        self.assertEqual(flk_fetch.parse_detail({"publishDate": "2024-05-01"})["publish"], "2024-05-01")

    def test_missing_publish_raises(self):
        with self.assertRaisesRegex(ValueError, "缺少公布日期"):
            flk_fetch.parse_detail({"title": "t", "office": "o"})

    def test_bad_date_format_raises(self):
        with self.assertRaisesRegex(ValueError, "日期格式"):
            flk_fetch.parse_detail({"publish": "20210728"})

    def test_impossible_date_raises(self):
        with self.assertRaisesRegex(ValueError, "日期格式"):
            flk_fetch.parse_detail({"gbrq": "2021-02-30"})

    def test_empty_agency_allowed(self):
        rec = flk_fetch.parse_detail({"gbrq": "2026-10-14"})
        self.assertEqual(rec["agency"], "")


class Progress(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            pf = Path(d) / "progress.json"
            flk_fetch.progress_save(pf, {"a" * 32: {"gbrq": "2026-08-06", "zdjgName": "x", "title": "T"}})
            got = flk_fetch.progress_load(pf)
            self.assertEqual(got["a" * 32]["gbrq"], "2026-08-06")

    def test_load_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(flk_fetch.progress_load(Path(d) / "nope.json"), {})

    def test_corrupt_progress_raises(self):
        with tempfile.TemporaryDirectory() as d:
            pf = Path(d) / "p.json"
            pf.write_text("{not json")
            with self.assertRaisesRegex(ValueError, "进度文件"):
                flk_fetch.progress_load(pf)

    def test_skip_fetched_keys(self):
        todo = ["k1", "k2", "k3"]
        done = {"k2": {"gbrq": "2020-01-01"}}
        self.assertEqual(flk_fetch.pending_keys(todo, done), ["k1", "k3"])


class FillDiff(unittest.TestCase):
    ROWS = [
        ["索引号", "名称", "公布日期", "制定机关", "上游分类"],
        ["a" * 32, "条例甲", "", "甲机关", "地方法规"],
        ["b" * 32, "条例乙", "", "", "地方法规"],
        ["c" * 32, "条例丙", "2020-01-01", "丙机关", "法律"],
    ]

    def test_fill_only_col3(self):
        fetched = {"a" * 32: {"publish": "2026-08-06", "agency": "", "title": "条例甲"}}
        rows, report = flk_fetch.fill_rows(self.ROWS, fetched, only_empty_date=True)
        self.assertEqual(rows[1][2], "2026-08-06")
        self.assertEqual(rows[1][1], "条例甲")  # 题名未动
        self.assertEqual(rows[1][3], "甲机关")  # 机关为空,agency 为空串不回填
        self.assertEqual(rows[2][2], "")
        self.assertEqual(rows[3][2], "2020-01-01")
        self.assertEqual(report["filled"], 1)
        self.assertEqual(report["skipped_has_date"], 0)  # c 未被取数,不计跳过

    def test_hit_has_date_row_skipped(self):
        # 取数命中已有日期的行:绝不覆盖,计 skipped_has_date
        fetched = {
            "c" * 32: {"publish": "2020-05-05", "agency": "", "title": "条例丙"},
            "a" * 32: {"publish": "2026-08-06", "agency": "", "title": "条例甲"},
        }
        rows, report = flk_fetch.fill_rows(self.ROWS, fetched, only_empty_date=True)
        self.assertEqual(rows[3][2], "2020-01-01")
        self.assertEqual(report["skipped_has_date"], 1)
        self.assertEqual(report["filled"], 1)

    def test_title_mismatch_reported_not_written(self):
        fetched = {"a" * 32: {"publish": "2026-08-06", "agency": "", "title": "完全不同的题名"}}
        rows, report = flk_fetch.fill_rows(self.ROWS, fetched, only_empty_date=True)
        self.assertEqual(rows[1][2], "")  # 不写入
        self.assertEqual(len(report["mismatches"]), 1)
        self.assertEqual(report["filled"], 0)

    def test_missing_key_listed(self):
        rows, report = flk_fetch.fill_rows(self.ROWS, {}, only_empty_date=True)
        self.assertEqual(report["fetched_missing"], ["a" * 32, "b" * 32])
        self.assertNotIn("c" * 32, report["fetched_missing"])

    def test_agency_fill_only_when_empty(self):
        fetched = {"b" * 32: {"publish": "2026-08-06", "agency": "新机关乙", "title": "条例乙"}}
        rows, report = flk_fetch.fill_rows(self.ROWS, fetched, only_empty_date=False)
        self.assertEqual(rows[2][3], "新机关乙")
        self.assertEqual(report["agency_filled"], 1)

    def test_agency_never_overwrites(self):
        rows = [list(r) for r in self.ROWS]
        rows[3][2] = ""
        fetched = {"c" * 32: {"publish": "2020-05-05", "agency": "新机关", "title": "条例丙"}}
        rows, report = flk_fetch.fill_rows(rows, fetched, only_empty_date=False)
        self.assertEqual(rows[3][3], "丙机关")  # 有值绝不覆盖
        self.assertEqual(report["agency_skipped_has_value"], 1)

    def test_agency_can_stay_empty(self):
        fetched = {"b" * 32: {"publish": "2026-08-06", "agency": "", "title": "条例乙"}}
        rows, report = flk_fetch.fill_rows(self.ROWS, fetched, only_empty_date=False)
        self.assertEqual(rows[2][3], "")
        self.assertEqual(report["filled"], 1)
        self.assertEqual(report["agency_filled"], 0)

    def test_unknown_key_reported(self):
        fetched = {"z" * 32: {"publish": "2020-01-01", "agency": "", "title": "T"}}
        _, report = flk_fetch.fill_rows(self.ROWS, fetched, only_empty_date=True)
        self.assertEqual(report["errors"], [{"key": "z" * 32, "reason": "台账中无此编号"}])

    def test_duplicate_key_raises(self):
        rows = [list(r) for r in self.ROWS]
        rows.append(rows[1])
        with self.assertRaisesRegex(ValueError, "重复索引号"):
            flk_fetch.fill_rows(rows, {}, only_empty_date=True)


class TsvIO(unittest.TestCase):
    def test_read_write_roundtrip(self):
        text = "索引号\t名称\t公布日期\t制定机关\t上游分类\n" + "a\tb\t\tc\t地方法规\n"
        rows = flk_fetch.read_tsv(text)
        self.assertEqual(rows[1][2], "")
        self.assertEqual(flk_fetch.write_tsv(rows), text)

    def test_preserves_trailing_newline_semantics(self):
        rows = flk_fetch.read_tsv("a\tb\t\tc\t法律\n")
        self.assertEqual(flk_fetch.write_tsv(rows), "a\tb\t\tc\t法律\n")

    def test_row_column_count_enforced(self):
        with self.assertRaisesRegex(ValueError, "列数"):
            flk_fetch.read_tsv("a\tb\tc\n")


class PlanApply(unittest.TestCase):
    def _repo(self, root: Path):
        (root / "history").mkdir()
        (root / "history" / "来源清单.tsv").write_text(
            "索引号\t名称\t公布日期\t制定机关\t上游分类\n"
            + "a\t甲\t\t机关甲\t地方法规\n"
            + "b\t乙\t2020-01-01\t机关乙\t法律\n",
            encoding="utf-8",
        )

    def test_plan_lists_empty_dates(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._repo(root)
            out = subprocess.run(
                [sys.executable, str(Path(flk_fetch.__file__)), "plan", "--root", str(root)],
                capture_output=True, text=True, check=True,
                cwd=Path(flk_fetch.__file__).parent,
            )
            self.assertIn("待取编号 1 条", out.stdout)
            self.assertIn("a", out.stdout)
            self.assertNotIn("\nb\n", out.stdout)

    def test_apply_writes_report_and_tsv(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._repo(root)
            prog = root / "p.json"
            prog.write_text(json.dumps({"a": {"gbrq": "2026-08-06", "zdjgName": "机关甲",
                                              "title": "甲"}}), encoding="utf-8")
            out = root / "out.tsv"
            res = subprocess.run(
                [sys.executable, str(Path(flk_fetch.__file__)), "apply", "--root", str(root),
                 "--progress", str(prog), "--out", str(out)],
                capture_output=True, text=True, check=True,
                cwd=Path(flk_fetch.__file__).parent,
            )
            self.assertIn('"filled": 1', res.stdout)
            new_rows = flk_fetch.read_tsv(out.read_text(encoding="utf-8"))
            self.assertEqual(new_rows[1][2], "2026-08-06")
            self.assertEqual(new_rows[1][3], "机关甲")  # 机关为空时一并回填
            self.assertEqual(new_rows[2][2], "2020-01-01")  # 已有日期不动


if __name__ == "__main__":
    unittest.main()
