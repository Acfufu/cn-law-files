# -*- coding: utf-8 -*-
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import automerge
import flk_batch

URL = "https://flk.npc.gov.cn/detail?id=" + "ab" * 16
OTHER_URL = "https://flk.npc.gov.cn/detail?id=" + "cd" * 16
GOV_URL = "https://www.gov.cn/x.html"
OLD_SOURCE = "rawdata/法律文献汇集/2026-12-13/法律.zip"
NAME = "中华人民共和国示例法"
CAPTION = "（2020年1月1日全国人民代表大会常务委员会通过）"
TWIN_CAPTION = "（2020年1月1日通过　2021年3月5日修正）"
ARTICLE = "第一条　示例条文。"
GOOD = "\n\n".join([NAME, CAPTION, ARTICLE])
TWIN = "\n\n".join([NAME, TWIN_CAPTION, ARTICLE])


def by_ident(mapping):
    def fake(ident):
        if ident not in mapping:
            raise ValueError("无此编号")
        return mapping[ident]
    return fake


def file_text(version, caption=CAPTION, url=URL, source=OLD_SOURCE, way="文本提取"):
    head = "\n".join([
        f'名称: "{NAME}"',
        f'文献编号: "CN-FL-{NAME}"',
        '类别: "法律"',
        '制定机关: "全国人民代表大会常务委员会"',
        f'版本编号: "CN-FL-{NAME}@{version}"',
        f'版本: "{version}"',
        '校对状态: "待核验"',
        f'来源: "{source}"',
        f'获取方式: "{way}"',
        '日期依据: "公布日期"',
        f'公布日期: "{version}"',
        f'官网链接: "{url}"',
    ])
    return ("---\n" + head + "\n---\n\n# " + NAME + "\n\n> [官网线索](<" + url +
            ">) · 待核验 <!-- source -->\n\n" + caption + "\n\n" + ARTICLE + "\n")


class CaptionFlags(unittest.TestCase):
    """台账的题注列是放宽档的决策依据，逐值钉住。"""

    def flags(self, caption, version="2020-01-01"):
        old = file_text(version)
        text, _ = flk_batch.draft(old, flk_batch.fields(old.split("\n---\n", 1)[0][4:]),
                                  "ab" * 16, "2026-12-16", 3,
                                  lambda _id: "\n\n".join([NAME, caption, ARTICLE]))
        return flk_batch.caption_flags(text, version)

    def test_unique_caption_is_strict(self):
        self.assertEqual(self.flags(CAPTION), {"题注日期数": 1, "严格": True,
                                               "包含版本日期": True, "首日期等于版本": True,
                                               "末日期等于版本": True})

    def test_second_date_breaks_strict_but_keeps_version_date(self):
        self.assertEqual(self.flags(TWIN_CAPTION), {"题注日期数": 2, "严格": False,
                                                    "包含版本日期": True, "首日期等于版本": True,
                                                    "末日期等于版本": False})

    def test_first_date_equal_version_is_a_separate_axis(self):
        flags = self.flags("（2019年12月30日通过　2020年1月1日公布）")
        self.assertEqual((flags["严格"], flags["包含版本日期"], flags["首日期等于版本"]),
                         (False, True, False))

    def test_last_date_equal_version_is_a_separate_axis(self):
        """修正版的版本日期通常排在题注末位：该轴须与首日期轴分开量。"""
        flags = self.flags("（2019年12月30日通过　2020年1月1日修订）")
        self.assertEqual((flags["严格"], flags["包含版本日期"],
                          flags["首日期等于版本"], flags["末日期等于版本"]),
                         (False, True, False, True))

    def test_dates_after_the_first_article_are_not_caption_dates(self):
        old = file_text("2020-01-01")
        text, _ = flk_batch.draft(old, flk_batch.fields(old.split("\n---\n", 1)[0][4:]),
                                  "ab" * 16, "2026-12-16", 3, lambda _id: "\n\n".join(
                                      [NAME, CAPTION, "第一条　本条例自2021年6月1日起施行。",
                                       "第二条　自2022年6月1日起施行。"]))
        self.assertEqual(flk_batch.caption_flags(text, "2020-01-01")["题注日期数"], 1)

    def test_caption_without_dates(self):
        flags = self.flags("（全国人民代表大会常务委员会通过）")
        self.assertEqual((flags["题注日期数"], flags["严格"], flags["包含版本日期"]), (0, False, False))
        self.assertEqual((flags["首日期等于版本"], flags["末日期等于版本"]), (False, False))


class Rewrite(unittest.TestCase):
    def test_keeps_immutable_fields_and_appends_new(self):
        text = flk_batch.rewrite(file_text("2020-01-01").split("\n---\n", 1)[0][4:],
                                {"获取方式": "官方原文", "新字段": "值"})
        keys = [line.split(": ", 1)[0] for line in text.strip().split("\n")]
        self.assertEqual(keys[:8], ["名称", "文献编号", "类别", "制定机关", "版本编号", "版本",
                                    "校对状态", "来源"])
        self.assertIn('获取方式: "官方原文"', text)
        self.assertTrue(text.rstrip().endswith('新字段: "值"'))

    def test_rejects_non_chinese_key(self):
        with self.assertRaises(ValueError):
            flk_batch.fields("bad-key: 1\n")


class SplitTitle(unittest.TestCase):
    def test_exact_first_paragraph(self):
        self.assertEqual(flk_batch.split_title(["甲", "乙"], "甲", 3), (1, ["乙"]))

    def test_joins_cross_line_title_only_when_equal(self):
        self.assertEqual(flk_batch.split_title(["中华", "人民共和国", "乙"], "中华人民共和国", 3),
                         (2, ["乙"]))

    def test_no_fuzzy_merge(self):
        self.assertIsNone(flk_batch.split_title(["中华人民共 和国"], "中华人民共和国", 3))
        self.assertIsNone(flk_batch.split_title(["甲", "乙", "丙", "丁"], "甲乙丙丁", 3))


class Assess(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = file_text("2020-01-01")
        self.path = Path(self.tmp.name) / "corpus" / "法律" / NAME / "versions" / "2020-01-01.md"
        self.path.parent.mkdir(parents=True)
        self.path.write_text(self.old)
        self.meta = flk_batch.fields(self.old.split("\n---\n", 1)[0][4:])

    def tearDown(self):
        self.tmp.cleanup()

    def assess(self, fetched, check=False, merge_lines=3):
        return flk_batch.assess(self.path, self.meta, "ab" * 16, "2026-12-16",
                                merge_lines, lambda _id: fetched, check)

    def test_pass_when_caption_date_is_unique(self):
        record, text = self.assess(GOOD)
        self.assertEqual(record["结果"], "PASS")
        self.assertTrue(record["严格"])
        self.assertIn('获取方式: "官方原文"', text)
        self.assertIn('原来源: "%s"' % OLD_SOURCE, text)
        self.assertIn('获取日期: "2026-12-16"', text)
        self.assertIn("> [官方原文](<%s>) <!-- source -->" % URL, text)
        self.assertIn('日期依据: "公布日期"', text)

    def test_decision_caption_is_quarantined(self):
        record, text = self.assess("\n\n".join([NAME, "（2020年1月1日通过　2020年6月28日公布）", ARTICLE]))
        self.assertEqual((record["结果"], record["阶段"]), ("拒", "题注门"))
        self.assertFalse(record["严格"])
        self.assertTrue(record["包含版本日期"])
        self.assertTrue(record["首日期等于版本"])
        self.assertFalse(record["末日期等于版本"])
        self.assertIsNone(text)

    def test_amended_caption_passes_on_last_date(self):
        record, text = self.assess("\n\n".join([NAME, "（2019年12月30日通过　2020年1月1日修正）", ARTICLE]))
        self.assertEqual((record["结果"], record["阶段"]), ("PASS", "复核"))
        self.assertFalse(record["严格"])
        self.assertTrue(record["末日期等于版本"])
        self.assertIn('获取方式: "官方原文"', text)

    def test_structural_reject_recorded_at_draft(self):
        def boom(_id):
            raise ValueError("复杂排版需另行处理")

        record, text = flk_batch.assess(self.path, self.meta, "ab" * 16, "2026-12-16", 3, boom, False)
        self.assertEqual(self.path.read_text(), self.old)
        self.assertEqual((record["结果"], record["阶段"]), ("拒", "组稿"))
        self.assertIn("复杂排版", record["拒因"])
        self.assertIsNone(text)

    def test_verify_failure_blocks_pass(self):
        with patch.object(flk_batch, "verify", side_effect=ValueError("正文不匹配")):
            record, text = self.assess(GOOD, check=True)
        self.assertEqual((record["结果"], record["阶段"]), ("拒", "复核"))
        self.assertIsNone(text)

    def test_wrong_title_never_rewrites_body(self):
        record, text = self.assess("\n\n".join(["中华人民共和国另外的法", CAPTION]), merge_lines=1)
        self.assertEqual(record["阶段"], "组稿")
        self.assertIn("拼不出馆藏题名", record["拒因"])
        self.assertIsNone(text)

    def test_immutable_fields_stay_byte_identical(self):
        _record, text = self.assess(GOOD)
        mutable = {"获取方式", "获取日期", "来源", "校对状态", "原来源"}
        old = {k: v for k, v in self.meta.items() if k not in mutable}
        new = {k: v for k, v in flk_batch.fields(text.split("\n---\n", 1)[0][4:]).items()
               if k not in mutable}
        self.assertEqual(old, new)


class CommandLine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ledger = self.root / "ledger.json"
        self.a = self.make("2020-01-01", CAPTION)

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, version, caption, url=URL, folder=None):
        folder = folder or self.root / "corpus" / "法律" / NAME / "versions"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (version + ".md")
        path.write_text(file_text(version, caption=caption, url=url))
        return path

    def cli(self, *extra, text=GOOD, npc=None):
        argv = ["run", "--root", str(self.root), "--interval", "0", "--ledger", str(self.ledger)]
        argv += list(extra)
        fake = patch.object(automerge, "npc_text", side_effect=npc) if npc else \
            patch.object(automerge, "npc_text", return_value=text)
        with fake, patch.object(flk_batch, "_last_request", [0.0]), \
                patch("sys.argv", ["flk_batch.py"] + argv), patch("sys.stdout"):
            flk_batch.main()
        return json.loads(self.ledger.read_text())

    def test_candidates_require_flk_link_and_non_official(self):
        self.make("2021-03-05", TWIN_CAPTION,
                  folder=self.root / "corpus" / "地方性法规" / "河南省" / "郑州市" / NAME / "versions")
        self.make("2022-01-01", CAPTION, url=GOV_URL)
        done = self.make("2023-01-01", CAPTION)
        done.write_text(done.read_text().replace('获取方式: "文本提取"', '获取方式: "官方原文"'))
        found = sorted(p.name for p, _meta, _id in flk_batch.candidates(self.root))
        self.assertEqual(found, ["2020-01-01.md", "2021-03-05.md"])

    def test_run_without_write_leaves_corpus_bytes_untouched(self):
        before = self.a.read_text()
        rows = self.cli("--no-verify")
        self.assertEqual(self.a.read_text(), before)
        self.assertEqual(rows[0]["结果"], "PASS")

    def test_write_applies_only_to_pass_rows(self):
        blocked = self.make("2021-03-05", "（2021年3月5日通过　2021年3月12日公布）", url=OTHER_URL)
        before = blocked.read_text()
        decision = "\n\n".join([NAME, "（2021年3月5日通过　2021年3月12日公布）", ARTICLE])
        rows = self.cli("--no-verify", "--write", npc=by_ident({"ab" * 16: GOOD, "cd" * 16: decision}))
        self.assertEqual([row["结果"] for row in rows], ["PASS", "拒"])
        self.assertIn('获取方式: "官方原文"', self.a.read_text())
        self.assertEqual(blocked.read_text(), before)

    def test_paired_control_same_fetch_two_verdicts(self):
        self.make("2021-03-05", "（2021年3月5日通过　2021年3月12日公布）", url=OTHER_URL)
        decision = "\n\n".join([NAME, "（2021年3月5日通过　2021年3月12日公布）", ARTICLE])
        rows = self.cli("--no-verify", npc=by_ident({"ab" * 16: GOOD, "cd" * 16: decision}))
        self.assertEqual([row["阶段"] for row in rows], ["复核", "题注门"])
        self.assertEqual([row["严格"] for row in rows], [True, False])
        self.assertEqual(rows[1]["首日期等于版本"], True)
        self.assertEqual(rows[1]["末日期等于版本"], False)

    def test_transport_error_does_not_abort_batch(self):
        second = self.make("2021-03-05", CAPTION, url=OTHER_URL)

        def flaky(ident):
            if ident == "cd" * 16:
                raise OSError("[SSL: UNEXPECTED_EOF_WHILE_READING]")
            return GOOD

        rows = self.cli("--no-verify", "--retries", "0", npc=flaky)
        self.assertEqual(len(rows), 2)
        self.assertEqual(sorted(row["结果"] for row in rows), ["PASS", "拒"])
        self.assertIn("UNEXPECTED_EOF", self.ledger.read_text())
        self.assertEqual(second.read_text(), file_text("2021-03-05", CAPTION, url=OTHER_URL))

    def test_retry_recovers_a_single_ssl_failure(self):
        calls = []

        def once(_ident):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("ssl")
            return GOOD

        rows = self.cli("--no-verify", "--retries", "1", npc=once)
        self.assertEqual(rows[0]["结果"], "PASS")
        self.assertEqual(len(calls), 2)

    def test_ids_file_selects_subset(self):
        self.make("2021-03-05", CAPTION, url=OTHER_URL)
        ids = self.root / "ids.txt"
        ids.write_text(f"corpus/法律/{NAME}/versions/2021-03-05.md\n")
        rows = self.cli("--no-verify", "--ids-file", str(ids))
        self.assertEqual([row["版本"] for row in rows], ["2021-03-05"])

    def test_tsv_carries_every_ledger_column(self):
        tsv = self.root / "ledger.tsv"
        self.cli("--no-verify", "--tsv", str(tsv))
        lines = tsv.read_text().rstrip("\n").split("\n")
        self.assertEqual(lines[0].split("\t"), list(flk_batch.LEDGER_KEYS))
        self.assertEqual(len(lines), 2)

    def test_plan_does_not_touch_network(self):
        argv = ["plan", "--root", str(self.root)]
        with patch.object(automerge, "npc_text", side_effect=AssertionError("不应出站")), \
                patch("sys.argv", ["flk_batch.py"] + argv), patch("sys.stdout"), patch("sys.stderr"):
            flk_batch.main()

    def test_limit_caps_the_batch(self):
        self.make("2021-03-05", CAPTION, url=OTHER_URL)
        self.assertEqual(len(self.cli("--no-verify", "--limit", "1")), 1)

    def test_rejects_merge_lines_below_one(self):
        with patch("sys.argv", ["flk_batch.py", "run", "--root", str(self.root), "--merge-lines", "0"]):
            with self.assertRaises(ValueError):
                flk_batch.main()

    def test_write_requires_run(self):
        with patch("sys.argv", ["flk_batch.py", "plan", "--root", str(self.root), "--write"]):
            with self.assertRaises(ValueError):
                flk_batch.main()


if __name__ == "__main__":
    unittest.main()
