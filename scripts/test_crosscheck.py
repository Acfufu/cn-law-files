import unittest

from check_digest import evidence
from crosscheck import compare


class Crosscheck(unittest.TestCase):
    def test_text(self):
        meta = {"名称": "条例", "版本": "2021-01-01"}
        local = "# 条例\n\n（一）不得撤销。\n<!-- 定位：卷一 -->"

        def result(text, day=meta["版本"]):
            return compare(meta, local, "条例", day, text)

        self.assertEqual(result("**条例**\n  - （一）不得撤销。"), "文字一致")
        self.assertEqual(result("(一)不得撤销。"), "仅题头或括号差异")
        self.assertEqual(result("（一）得撤销。"), "文本待查")
        self.assertEqual(result("附件"), "附件或排版待查")
        self.assertEqual(result("（一）不得撤销。", "2022-01-01"), "题名或日期待查")

    def test_object_metadata(self):
        digest = bytes(range(16))
        headers = {"Content-Range": "bytes 0-0/123", "ETag": f'"{digest.hex()}"'}
        self.assertEqual(evidence(headers, 123, digest), "ETag 与本地 MD5 相符")
        self.assertEqual(evidence(headers, 124, digest), "待查")
        headers["Md5sum"] = "conflict"
        self.assertEqual(evidence(headers, 123, digest), "待查")
        headers["Md5sum"] = digest.hex()
        self.assertEqual(evidence(headers, 123, digest), "摘要一致")

class FullMatch(unittest.TestCase):
    def test_required_evidence(self):
        from crosscheck import comparable
        meta = {"名称": "条例", "版本": "2001-01-01", "制定机关": "国务院"}
        def check(text, day=meta["版本"]):
            return comparable(meta, "# 条例\n\n" + text, "条例", day, text)
        body = "条例正文。" * 20
        self.assertTrue(check(body))
        self.assertFalse(check(body, ""))
        self.assertFalse(check(body + "（略）"))
        self.assertFalse(check(body + "附件。"))
        self.assertFalse(check("残缺。"))
