# -*- coding: utf-8 -*-
"""来源文件摘要闸门的离线回归。Run python3 -m unittest discover -s scripts."""
import os
from pathlib import Path
import tempfile
import unittest

import check

NAME = "中华人民共和国示例法"
KEY = f"CN-FL-{NAME}"
URL = "https://flk.npc.gov.cn/detail?id=" + "ab" * 16
PACK = "rawdata/法律文献汇集/2026-12-13/法律.zip"
MEMBER = "法律/有效/中华人民共和国示例法_20200101.docx"
DIGEST = "e" * 64


class Provenance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        Path("corpus/法律/示例/versions").mkdir(parents=True)

    def version(self, source=URL, way="官方原文", pack=PACK, **extra):
        head = {
            "名称": NAME, "文献编号": KEY, "类别": "法律",
            "制定机关": "全国人民代表大会常务委员会",
            "版本编号": f"{KEY}@2020-01-01", "版本": "2020-01-01",
            "校对状态": "机器校验", "来源": source, "获取方式": way,
            "日期依据": "公布日期", "公布日期": "2020-01-01", "获取日期": "2026-12-23",
        }
        if pack:
            head["原来源"] = pack
        for ref in (source, pack):
            if ref and ref.startswith("rawdata/"):
                Path(ref).parent.mkdir(parents=True, exist_ok=True)
                Path(ref).write_bytes(b"zip")
        head.update(extra)
        lines = ["# " + NAME]
        if way in ("文本提取", "OCR"):
            lines += ["", "<!-- 页码：3 -->"]
        lines += ["", "第一条　示例条文。"]
        path = Path("corpus/法律/示例/versions/2020-01-01.md")
        path.write_text("---\n" + "\n".join(f'{k}: "{v}"' for k, v in head.items())
                        + "\n---\n" + "\n".join(lines) + "\n")
        return path

    def test_pack_pointing_requires_digest(self):
        with self.assertRaises(ValueError) as ctx:
            check.document(self.version(包内路径=MEMBER))
        self.assertIn("缺来源文件摘要", str(ctx.exception))

    def test_valid_pack_digest_passes(self):
        m = check.document(self.version(包内路径=MEMBER, 来源文件摘要=DIGEST))
        self.assertEqual(m["版本编号"], f"{KEY}@2020-01-01")

    def test_original_source_key_also_counts(self):
        path = self.version(包内路径=MEMBER)
        path.write_text(path.read_text().replace('原来源: "', '原收录来源: "'))
        with self.assertRaises(ValueError) as ctx:
            check.document(path)
        self.assertIn("缺来源文件摘要", str(ctx.exception))

    def test_source_key_pointing_to_pack_counts(self):
        with self.assertRaises(ValueError) as ctx:
            check.document(self.version(source=PACK, way="文本提取", pack=None, 包内路径=MEMBER))
        self.assertIn("缺来源文件摘要", str(ctx.exception))

    def test_digest_format_enforced(self):
        for bad in (DIGEST[:-1], "E" + DIGEST[1:], "0x" + DIGEST[:62]):
            with self.assertRaises(ValueError) as ctx:
                check.document(self.version(包内路径=MEMBER, 来源文件摘要=bad))
            self.assertIn("64 位小写十六进制", str(ctx.exception))

    def test_no_pack_pointer_is_allowed_empty(self):
        cases = {
            "官方原文": {"来源": URL},
            "上游整理": {"来源": "https://github.com/o/r/blob/x.md", "上游链接": "https://github.com/o/r/blob/x.md",
                         "上游版本": "v1", "上游编号": "n1", "官网链接": "https://www.gov.cn/x.html"},
            "规章库摘录": {"来源": "https://www.gov.cn/x.html", "官网链接": "https://www.gov.cn/x.html",
                           "校对状态": "待核验", "待核说明": "仅规章库页面可查"},
        }
        for way, extra in cases.items():
            m = check.document(self.version(pack=None, way=way, **extra))
            self.assertNotIn("来源文件摘要", m)

    def test_member_without_pack_ref_is_dangling(self):
        with self.assertRaises(ValueError) as ctx:
            check.document(self.version(pack=None, 包内路径=MEMBER, 来源文件摘要=DIGEST))
        self.assertIn("成对出现", str(ctx.exception))

    def test_pack_ref_without_member_is_dangling(self):
        with self.assertRaises(ValueError) as ctx:
            check.document(self.version(来源文件摘要=DIGEST))
        self.assertIn("成对出现", str(ctx.exception))

    def test_traversing_member_path_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            check.document(self.version(包内路径="../evil.docx", 来源文件摘要=DIGEST))
        self.assertIn("越界", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
