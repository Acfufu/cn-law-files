import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import article_index
from article_index import cn_number, drop_files, manifest_entry, rows, slice_units


def doc(body):
    return ('---\n名称: "示例"\n---\n\n# 示例\n\n'
            "> [官方原文](<https://example.org/x>) <!-- source -->\n\n" + body)


def line_of(text, needle):
    return text.split("\n").index(needle) + 1


def version_meta():
    return {"文献编号": "CN-SFJS-示例", "版本编号": "CN-SFJS-示例@2026-01-01", "名称": "示例",
            "类别": "司法解释", "制定机关": "最高人民法院", "版本": "2026-01-01",
            "文号": "法释〔2026〕1号", "来源": "https://example.org/x",
            "获取方式": "官方原文", "校对状态": "机器校验"}


class Numerals(unittest.TestCase):
    def test_cn_number(self):
        for value, expected in [("十", 10), ("十一", 11), ("十二", 12), ("二十", 20), ("一百", 100),
                                ("一百零一", 101), ("一百一十", 110), ("二百零五", 205), ("两百", 200),
                                ("一千二百三十四", 1234), ("一千零一十", 1010), ("2024", 2024)]:
            with self.subTest(value=value):
                self.assertEqual(cn_number(value), expected)


class Slicing(unittest.TestCase):
    def test_articles(self):
        text = doc("前言\n\n第一条 甲。\n\n第二条 乙。\n续行。\n\n第三条\n\n丙。\n")
        layer, units = slice_units(text)
        self.assertEqual(layer, "article")
        self.assertEqual([u["label"] for u in units], ["第一条", "第二条", "第三条"])
        self.assertEqual([u["number"] for u in units], [1, 2, 3])
        self.assertEqual([(u["line_start"], u["line_end"]) for u in units], [
            (line_of(text, "第一条 甲。"), line_of(text, "第一条 甲。")),
            (line_of(text, "第二条 乙。"), line_of(text, "续行。")),
            (line_of(text, "第三条"), line_of(text, "丙。")),
        ])
        lines = text.split("\n")
        chunk = "\n".join(lines[units[1]["line_start"] - 1:units[1]["line_end"]])
        self.assertEqual(chunk, "第二条 乙。\n续行。")
        self.assertEqual(units[1]["chars"], len(chunk))
        self.assertEqual(units[1]["text_sha256"], hashlib.sha256(chunk.encode()).hexdigest())
        self.assertEqual(units[0]["text_sha256"], hashlib.sha256("第一条 甲。".encode()).hexdigest())

    def test_markdown_and_subarticle_headings(self):
        text = doc("### 第一条 甲。\n\n第十七条之一 乙。\n")
        layer, units = slice_units(text)
        self.assertEqual(layer, "article")
        self.assertEqual(units[0]["label"], "第一条")
        self.assertEqual((units[1]["label"], units[1]["number"], units[1]["sub"]), ("第十七条之一", 17, 1))
        self.assertNotIn("sub", units[0])

    def test_duplicate_labels_stay_separate(self):
        text = doc("第一条 甲。\n\n第二条 乙。\n\n第一条 丙。\n")
        _, units = slice_units(text)
        self.assertEqual([u["label"] for u in units], ["第一条", "第二条", "第一条"])

    def test_enumerated(self):
        text = doc("一、总则\n\n甲。\n\n二、分则\n\n乙。\n")
        layer, units = slice_units(text)
        self.assertEqual(layer, "enumerated")
        self.assertEqual([u["label"] for u in units], ["一、", "二、"])
        self.assertEqual([u["number"] for u in units], [1, 2])
        self.assertEqual((units[0]["line_start"], units[0]["line_end"]),
                         (line_of(text, "一、总则"), line_of(text, "甲。")))

    def test_unnumbered(self):
        text = doc("前文甲。\n\n后文乙。\n")
        layer, units = slice_units(text)
        self.assertEqual(layer, "unnumbered")
        self.assertEqual(len(units), 1)
        self.assertEqual((units[0]["line_start"], units[0]["line_end"]),
                         (line_of(text, "前文甲。"), line_of(text, "后文乙。")))
        self.assertEqual(units[0]["kind"], "unnumbered")
        self.assertEqual(units[0]["chars"], len("前文甲。\n\n后文乙。"))


class Drop(unittest.TestCase):
    def test_pool_gate(self):
        meta = version_meta()
        self.assertTrue(article_index.in_pool(meta))
        self.assertFalse(article_index.in_pool({**meta, "获取方式": "文本提取"}))
        self.assertFalse(article_index.in_pool({**meta, "校对状态": "待核验"}))

    def test_drop_and_entry(self):
        body = "第一条 甲条第（一）项。\n\n第二条\n\n乙条正文。\n"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "2026-01-01.md"
            path.write_text(doc(body))
            meta = version_meta()
            with patch.object(article_index, "PILOT_VERSION", meta["版本编号"]):
                row = rows({str(path): meta})[0]
                files = drop_files(row)
        self.assertEqual(list(files), ["第001条.md", "第002条.md"])
        self.assertEqual(files["第001条.md"], "# 第一条\n\n甲条第（一）项。\n")
        self.assertEqual(files["第002条.md"], "# 第二条\n\n乙条正文。\n")
        entry = manifest_entry(row, files)
        self.assertEqual(entry["document_number"], "法释〔2026〕1号")
        self.assertEqual(entry["files_sha256"]["第001条.md"],
                         hashlib.sha256(files["第001条.md"].encode()).hexdigest())
        self.assertEqual(entry["bytes"], sum(len(v.encode()) for v in files.values()))
        self.assertEqual(entry["lines"], sum(v.count("\n") for v in files.values()))
        self.assertEqual(entry["sha256"], article_index.directory_digest(entry["files_sha256"]))

    def test_drop_requires_continuous_numbers(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "2026-01-01.md"
            path.write_text(doc("第一条 甲。\n\n第三条 乙。\n"))
            meta = version_meta()
            row = rows({str(path): meta})[0]
            with patch.object(article_index, "PILOT_VERSION", meta["版本编号"]), self.assertRaises(ValueError):
                drop_files(row)
