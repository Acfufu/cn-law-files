# -*- coding: utf-8 -*-
import json
from pathlib import Path
import tempfile
import time
from urllib.error import URLError
import unittest
from shutil import rmtree
from tempfile import mkdtemp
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


def file_text(version, caption=CAPTION, url=URL, source=OLD_SOURCE, way="文本提取",
              basis="公布日期"):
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
        f'日期依据: "{basis}"',
        f'公布日期: "{version}"' if basis == "公布日期" else f'文件名日期: "{version}"',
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

    def test_draft_header_parses_strictly(self):
        """`law/body.py` 要求闭合 `---` 前无空行，否则条目进不了条号索引。"""
        from law.body import Document
        old = file_text("2020-01-01")
        new, _ = flk_batch.draft(old, flk_batch.fields(old.split("\n---\n", 1)[0][4:]),
                                 "ab" * 16, "2026-12-16", 3,
                                 lambda _id: "\n\n".join([NAME, CAPTION, ARTICLE]))
        self.assertFalse(new.partition("\n---\n")[0].endswith("\n"))
        Document.parse(new.encode("utf-8"))
        promoted = flk_batch.apply_basis(new, "公布日期", "2020-01-01")
        self.assertFalse(promoted.partition("\n---\n")[0].endswith("\n"))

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

    def test_head_collapse_is_quarantined(self):
        """条号塌陷（海南 51→6／深圳 25→0 那一类）逐字等于官方也不能放行。"""
        self.path.write_text(self.old.replace(ARTICLE, "第一条　甲。\n\n第二条　乙。\n\n第三条　丙。"))
        record, text = self.assess("\n\n".join([NAME, CAPTION, "第一条　甲。 第二条　乙。 第三条　丙。"]))
        self.assertEqual((record["结果"], record["阶段"]), ("拒", "结构门"))
        self.assertIsNone(text)
        self.assertEqual((record["旧条号"], record["新条号"]), (3, 1))

    def test_single_head_loss_is_quarantined(self):
        """阈值钉在「任何减少」：试点 159 件里那件 47→46 就是单条差，放宽一格即漏。"""
        self.path.write_text(self.old.replace(ARTICLE, "第一条　甲。\n\n第二条　乙。"))
        record, text = self.assess("\n\n".join([NAME, CAPTION, "第一条　甲。第二条　乙。"]))
        self.assertEqual((record["结果"], record["阶段"]), ("拒", "结构门"))
        self.assertEqual((record["旧条号"], record["新条号"]), (2, 1))
        self.assertIsNone(text)

    def test_head_gain_and_equal_are_not_quarantined(self):
        """新旧相等放行；官方原文条号更多（旧稿漏条）也放行——门只管塌陷。"""
        record, text = self.assess(GOOD)
        self.assertEqual((record["结果"], record["旧条号"], record["新条号"]), ("PASS", 1, 1))
        self.path.write_text(self.old.replace(ARTICLE, "第一条　甲。"))
        record, _ = self.assess("\n\n".join([NAME, CAPTION, ARTICLE, "第二条　乙。"]))
        self.assertEqual((record["结果"], record["旧条号"], record["新条号"]), ("PASS", 1, 2))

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

    def weak(self, caption, on_verify=None):
        """馆藏改为 文件名日期 弱依据件后跑完整流水线；复核一律打桩，不出站。"""
        old = file_text("2020-01-01", basis="文件名日期")
        self.path.write_text(old)
        self.meta = flk_batch.fields(old.split("\n---\n", 1)[0][4:])
        self.verifies = []
        stub = on_verify or (lambda _text: self.verifies.append(1))
        with patch.object(flk_batch, "verify", side_effect=stub):
            return self.assess("\n\n".join([NAME, caption, ARTICLE]), check=True)

    def test_unreadable_caption_goes_to_human_before_verify(self):
        """口径 A′ 推不出标签时不得晋升：不改盘、不进复核（省一半出站）。"""
        record, text = self.weak("（2020年1月1日）",
                                 on_verify=lambda _t: (_ for _ in ()).throw(AssertionError("未定标签不应复核")))
        self.assertEqual((record["结果"], record["阶段"], record["日期依据"]),
                         ("拒", "依据门", "文件名日期"))
        self.assertIn("无公布", record["拒因"])
        self.assertEqual(self.verifies, [])
        self.assertIsNone(text)
        self.assertEqual(self.path.read_text(), file_text("2020-01-01", basis="文件名日期"))

    def test_basis_follows_the_verb_the_caption_actually_uses(self):
        """口径 A′：标签取题注字面动词，不统一压成 公布日期。"""
        for caption, label in (("（2020年1月1日公布）", "公布日期"),
                               ("（2020年1月1日发布）", "公布日期"),
                               ("（2020年1月1日修订）", "修订日期"),
                               ("（2020年1月1日修正）", "修正日期"),
                               ("（2020年1月1日国务院批准）", "批准日期"),
                               ("（2020年1月1日第十二届全国人大常委会通过）", "通过日期")):
            with self.subTest(caption=caption):
                record, text = self.weak(caption)
                self.assertEqual((record["结果"], record["阶段"], record["晋升依据"]),
                                 ("PASS", "复核", label))
                self.assertEqual(self.verifies, [1], "晋升件仍须逐份复核")
                head = flk_batch.fields(text.split("\n---\n", 1)[0][4:])
                self.assertEqual((head["日期依据"], head[label]), (label, "2020-01-01"))
                self.assertEqual(head["文件名日期"], "2020-01-01", "旧依据字段留档不删")

    def test_two_verbs_in_one_clause_go_to_human(self):
        record, text = self.weak("（2020年1月1日国务院令第700号修订公布）")
        self.assertEqual((record["结果"], record["阶段"]), ("拒", "依据门"))
        self.assertIn("多个日期动词", record["拒因"])
        self.assertEqual(self.verifies, [])
        self.assertIsNone(text)

    def test_existing_field_with_other_value_is_never_overwritten(self):
        """题注说「通过」，但件里已有 通过日期≠版本：不篡改既有日期字段。"""
        old = file_text("2020-01-01", basis="文件名日期").replace(
            '文件名日期: "2020-01-01"', '文件名日期: "2020-01-01"\n通过日期: "2019-06-06"')
        self.path.write_text(old)
        self.meta = flk_batch.fields(old.split("\n---\n", 1)[0][4:])
        record, text = self.assess("\n\n".join([NAME, "（2020年1月1日通过）", ARTICLE]))
        self.assertEqual((record["结果"], record["阶段"]), ("拒", "依据门"))
        self.assertIn("不覆盖既有日期字段", record["拒因"])
        self.assertIsNone(text)
        self.assertIn('通过日期: "2019-06-06"', self.path.read_text())

    def test_documentary_basis_keeps_its_own_label(self):
        """配对对照：同样正文，原 日期依据 已是文书型 → 不改标签、不补字段。"""
        record, text = self.assess(GOOD)
        self.assertEqual((record["结果"], record["阶段"], record["晋升依据"]), ("PASS", "复核", ""))
        self.assertIn('日期依据: "公布日期"', text)
        self.assertNotIn("修订日期", text)

    def basis_on(self, version, caption, basis="文件名日期"):
        old = file_text(version, basis=basis)
        self.path.write_text(old)
        self.meta = flk_batch.fields(old.split("\n---\n", 1)[0][4:])
        return self.assess("\n\n".join([NAME, caption, ARTICLE]))

    def test_soft_wrapped_caption_across_paragraphs_still_finds_verb(self):
        """真实形态（上海口岸服务条例）：题注被软换行劈成两段，动词在第二段。"""
        record, text = self.basis_on(
            "2011-11-17",
            "（2011年11月17日上海市第十三届人民代表大会\n\n常务委员会第三十次会议通过）")
        self.assertEqual((record["结果"], record["阶段"], record["晋升依据"]),
                         ("PASS", "复核", "通过日期"))
        self.assertIn('日期依据: "通过日期"', text)
        self.assertIn('通过日期: "2011-11-17"', text)
        self.assertIn('文件名日期: "2011-11-17"', text)
        self.assertIn('版本: "2011-11-17"', text)
        self.assertEqual(record["题注依据原文"],
                         "2011年11月17日上海市第十三届人民代表大会常务委员会第三十次会议通过")

    def test_soft_break_inside_the_date_itself(self):
        record, text = self.basis_on(
            "2020-01-01", "（2020年1\n\n月1日全国人民代表大会常务委员会通\n过）")
        self.assertEqual((record["结果"], record["晋升依据"]), ("PASS", "通过日期"))
        self.assertIn('日期依据: "通过日期"', text)

    def test_soft_wrapped_multi_date_caption_uses_version_dates_verb(self):
        record, text = self.basis_on(
            "2018-11-05", "（2005年6月1日\n\n通过，2018年11月5日\n\n修正）")
        self.assertEqual((record["结果"], record["晋升依据"]), ("PASS", "修正日期"))
        self.assertIn('日期依据: "修正日期"', text)
        self.assertEqual(record["末日期等于版本"], True)

    def test_verb_of_another_date_is_never_borrowed(self):
        """边界：相邻日期的事件动词不属于本日期，借来贴标签就按口径 A′ 拒。"""
        for caption in ("（2015年3月1日通过，2020年1月1日）",
                        "（2015年3月1日修正，2020年1月1日）"):
            record, text = self.basis_on("2020-01-01", caption)
            self.assertEqual((record["结果"], record["阶段"]), ("拒", "依据门"))
            self.assertIsNone(text)

    def test_caption_window_is_identical_to_replacement_window(self):
        text = ("---\n版本: \"2020-01-01\"\n---\n\n# 题\n\n"
                "（2019年1月1日修订，\n\n2020年1月1日修正）\n\n第一条　正文里的公布日期2021年1月1日\n")
        self.assertEqual(flk_batch.caption_window(text), "（2019年1月1日修订，2020年1月1日修正）")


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

    def test_ledger_is_flushed_after_each_row(self):
        self.make("2021-03-05", CAPTION, url=OTHER_URL)

        def then_die(ident):
            if ident == "cd" * 16:
                raise KeyboardInterrupt
            return GOOD

        with self.assertRaises(KeyboardInterrupt):
            self.cli("--no-verify", npc=then_die)
        self.assertEqual(len(json.loads(self.ledger.read_text())), 1)

    def test_resume_retries_only_the_transport_failure(self):
        self.make("2021-03-05", CAPTION, url=OTHER_URL)

        def flaky(ident):
            if ident == "cd" * 16:
                raise OSError("ssl")
            return GOOD

        self.assertEqual(sorted(row["结果"] for row in
                                self.cli("--no-verify", "--retries", "0", npc=flaky)), ["PASS", "拒"])
        calls = []

        def healthy(ident):
            calls.append(ident)
            return GOOD

        rows = self.cli("--no-verify", "--resume", npc=healthy)
        self.assertEqual(calls, ["cd" * 16])
        self.assertEqual([(row["结果"], row["阶段"]) for row in rows],
                         [("PASS", "复核"), ("拒", "题注门")])
        self.assertEqual(rows[1]["拒因"], "题注末日期不等于版本日期")

    def test_resume_retries_transport_failure_at_verify_stage(self):
        self.make("2021-03-05", CAPTION, url=OTHER_URL)
        checks = []

        def flaky_verify(_text):
            checks.append(1)
            if len(checks) == 1:
                raise URLError("<urlopen error timed out>")
            raise ValueError("官方全文与馆藏正文不一致")

        first = []

        def npc(ident):
            first.append(ident)
            return GOOD if ident == "ab" * 16 else TWIN

        with patch.object(flk_batch, "verify", side_effect=flaky_verify):
            rows = self.cli("--retries", "0", npc=npc)
        self.assertEqual([(row["结果"], row["阶段"]) for row in rows],
                         [("拒", "复核"), ("拒", "复核")])

        retried = []

        def track(ident):
            retried.append(ident)
            return GOOD

        with patch.object(flk_batch, "verify", return_value=None):
            rows = self.cli("--retries", "0", "--resume", npc=track)
        self.assertEqual(retried, ["ab" * 16],
                         "复核阶段的传输类异常续跑重试，同阶段的确定性结论不重跑")
        self.assertEqual(sorted(row["结果"] for row in rows), ["PASS", "拒"])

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


class DownloadCache(unittest.TestCase):
    """缓存只在 flk_batch 侧省出站，闸门判定不受影响：命中不回源、失败不落盘、命中不付 sleep。"""

    URL = "https://flk.npc.gov.cn/law-search/download/pc?format=docx&bbbs=abc&fileId="

    def setUp(self):
        self.dir = Path(mkdtemp())
        self.orig = automerge.download
        self.calls = []
        flk_batch.CACHE_STATS.update({"命中": 0, "出站": 0})
        self.addCleanup(setattr, automerge, "download", self.orig)
        self.addCleanup(rmtree, self.dir, True)

    def stub(self, results=None):
        """只绑一次存根：按次序返回字节或抛出异常，之后重复最后一项。

        中途重新赋值 automerge.download 会把 enable_cache 的包装层覆盖掉，
        那正是第一版测试「出站 2」假绿的来源。
        """
        results = list(results or [b"zip-bytes"])

        def download(url):
            self.calls.append(url)
            item = results.pop(0) if len(results) > 1 else results[0]
            if isinstance(item, Exception):
                raise item
            return item
        automerge.download = download

    def test_second_hit_never_touches_network(self):
        self.stub([b"zip-bytes"])
        cached = flk_batch.enable_cache(self.dir)
        self.assertEqual(cached, self.dir)
        first = automerge.download(self.URL)
        second = automerge.download(self.URL)
        self.assertEqual((first, second), (b"zip-bytes", b"zip-bytes"))
        self.assertEqual(len(self.calls), 1, "命中仍回源 = 缓存没生效")
        self.assertEqual(flk_batch.CACHE_STATS, {"命中": 1, "出站": 1})

    def test_failed_fetch_is_not_cached(self):
        self.stub([OSError("SSL: UNEXPECTED_EOF_WHILE_READING"), b"ok-after-retry"])
        flk_batch.enable_cache(self.dir)
        with self.assertRaises(OSError):
            automerge.download(self.URL)
        self.assertEqual(list(self.dir.iterdir()), [], "失败响应落盘会把一次 TLS 重置固化成永久拒件")
        self.assertEqual(automerge.download(self.URL), b"ok-after-retry")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(flk_batch.CACHE_STATS, {"命中": 0, "出站": 2})

    def test_hits_bypass_the_throttle_sleep(self):
        self.stub([b"zip-bytes"])
        flk_batch.throttle(20.0)  # 不必更大：断言只比 1s，破坏校验时挂起也就 20s
        flk_batch.enable_cache(self.dir)
        automerge.download(self.URL)
        started = time.monotonic()
        automerge.download(self.URL)
        self.assertLess(time.monotonic() - started, 1.0, "命中走了节流分支 = 装配顺序错，缓存白给")

    def test_production_wiring_keeps_hits_outside_the_throttle(self):
        """装配顺序归 `install_hooks` 管，测试自己按两次调用不算证据。"""
        self.stub([b"zip-bytes"])
        flk_batch.install_hooks(20.0, str(self.dir))
        automerge.download(self.URL)
        started = time.monotonic()
        automerge.download(self.URL)
        self.assertLess(time.monotonic() - started, 1.0, "缓存被装进节流内侧，命中照样付 sleep")

    def test_different_urls_get_different_keys(self):
        self.stub([b"a", b"b"])
        flk_batch.enable_cache(self.dir)
        automerge.download(self.URL + "1")
        automerge.download(self.URL + "2")
        self.assertEqual(len(list(self.dir.iterdir())), 2)
        self.assertEqual(flk_batch.CACHE_STATS, {"命中": 0, "出站": 2})
