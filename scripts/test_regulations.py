import unittest

from check import check_excerpt, check_regulation
from versions import is_official


class RegulationImport(unittest.TestCase):
    def setUp(self):
        self.meta = {"类别": "地方政府规章", "获取方式": "规章库摘录", "校对状态": "待核验",
                     "文献编号": "甲", "版本编号": "甲@2020-01-01", "待核说明": "附件缺失",
                     "获取日期": "2026-12-15", "来源": "https://example.gov.cn/a",
                     "官网链接": "https://example.gov.cn/a"}

    def test_excerpt_requires_reason_and_official_lead(self):
        check_excerpt(self.meta, "甲")
        self.assertFalse(is_official(self.meta))
        for change in ({"校对状态": "机器校验"}, {"待核说明": " "}, {"官网链接": ""},
                       {"来源": "https://example.com", "官网链接": "https://example.com"}):
            with self.assertRaises(ValueError):
                check_excerpt(dict(self.meta, **change), "甲")

    def test_page_fragments(self):
        for text in ("附件：办法.pdf", "点击下载文件", "第一条 内容。【关闭窗口】", "StartFragment", "1�2"):
            with self.assertRaises(ValueError):
                check_regulation(self.meta, "# 甲\n\n" + text, {})
        check_regulation(self.meta, "# 甲\n\n第一条 本办法自公布之日起施行。", {})

    def test_corrupted_official_text(self):
        official = dict(self.meta, 获取方式="官方原文", 校对状态="机器校验")
        for text in ("每亩０?郾６元", "照片4€?寸", "操作?嗽本", "职责：??（一）"):
            with self.assertRaises(ValueError):
                check_regulation(official, "# 甲\n\n第一条 " + text, {})
        check_regulation(official, "# 甲\n\n第一条 https://example.gov.cn/?a=1", {})
        check_regulation(self.meta, "# 甲\n\n第一条 ０?郾６元", {})

    def test_repeated_articles_across_titles(self):
        seen = {}
        text = "为了" + "规范相关工作。" * 50 + "\n第二条 自发布之日起施行。"
        check_regulation(self.meta, "# 甲\n\n### 第一条\n" + text, seen)
        check_regulation(dict(self.meta, 版本编号="甲@2021-01-01"), "# 甲\n第一条" + text, seen)
        with self.assertRaises(ValueError):
            check_regulation(dict(self.meta, 文献编号="乙", 版本编号="乙@2020-02-01"),
                             "# 乙\n（另一个题注）第一条 " + text, seen)
