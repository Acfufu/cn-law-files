"""Regression checks for documentary evidence, query boundaries, and cross-version links."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from law.body import Document, digest
from law.events import build
from law.query import catalog, ending, query, view
from test_law import VID, fixture


class Events(unittest.TestCase):
    def test_self_expiry_has_one_event_despite_two_reverse_links(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / "law.md"
            line = "第二条 本法有效期至2025年12月31日。"
            event = {"类型": "期限届满", "目标文献": VID.split("@")[0], "日期": "2025-12-31",
                     "依据位置": "[1]", "依据摘要": digest(line)}
            source.write_bytes(fixture(line, 立法事件=[event]))
            doc = Document.parse(source.read_bytes())
            row = view(doc, build({VID: source}, [VID]), "2025-12-31")
            self.assertEqual(len(row["原始信息"]["立法事件"]), 1)
            self.assertEqual(len(row["计算信息"]["事件"]), 1)
            self.assertEqual(row["计算信息"]["文献终止日比较"], "当日")

    def test_contradictory_dates_are_not_silently_resolved(self):
        self.assertEqual(ending({("2022-01-01", "废止"), ("2023-01-01", "失效")}, None),
                         (None, "日期冲突"))
        self.assertEqual(ending({(None, "失效")}, None), (None, "日期规则待核"))

    def test_stale_targets_and_bad_scopes(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            old, source = root / "old", root / "new"
            key = "CN-FL-测试法@2021-01-01"
            paths = {VID: old, key: source}
            line = "第三条 旧版第一条第一款同时废止。"
            event = {"类型": "废止", "目标版本": VID, "依据位置": "[1]", "依据摘要": digest(line),
                     "范围": "[3:5, 3:6]", "范围摘要": digest("甲乙")}

            def save(items):
                source.write_bytes(fixture(line, 版本编号=key, 版本="2021-01-01",
                                           施行日期="2021-02-01", 立法事件=items))

            old.write_bytes(fixture())
            save([event])
            links = build(paths, [key])
            self.assertEqual(links[VID][0]["事件引用"], key + "#1")
            self.assertEqual(links[VID][0]["依据原文"], [line])
            old.write_bytes(fixture("额外一行\n\n甲乙\n"))
            with self.assertRaises(ValueError):
                build(paths, [key])
            old.write_bytes(fixture())
            for bad in ({"依据位置": "[2]"}, {"依据摘要": "x"}, {"范围摘要": ["a", "b"]},
                        {"目标版本": "missing"}, {"目标文献": "CN-FL-测试法"},
                        {"日期": "2021-02-29"}, {"变更前版本": key}, {"类型": "猜测"}, {"类型": "通过"}):
                save([dict(event, **bad)])
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    build(paths, [key])
            save([event, event])
            with self.assertRaisesRegex(ValueError, "重复"):
                build(paths, [key])

    def test_no_guess(self):
        for text, extra, state in [
            ("本法自2020年2月1日起施行。", {}, "原文明示"),
            ("本法自二〇二〇年十二月三十一日起施行。", {}, "原文明示"),
            ("本法自2010年2月1日起施行。", {}, "原始日期早于版本"),
            ("本法自2020年2月31日起施行。", {}, "日期冲突"),
            ("本法自2020年2月1日起施行。", {"施行日期": "2020-01-01"}, "日期冲突"),
            ("本法自2020年2月1日起施行。", {"校对状态": "待核验"}, "待核验"),
            ("本法自公布之日起施行。", {}, "公布日条款待核"),
            ("本法自2020年2月1日起施行。", {"名称": "关于修改《测试法》的决定"}, "未记录"),
            ("第三条 原文。\n附件一\n本法自2020年2月1日起施行。", {}, "未记录"),
        ]:
            with self.subTest(text=text, extra=extra):
                row = view(Document.parse(fixture(text, **extra)), {}, "2020-02-01")
                self.assertEqual(row["计算信息"]["起始依据"], state)
                if state != "原文明示":
                    self.assertIsNone(row["计算信息"]["版本起始日"])
                self.assertNotIn("起始日比较", row["原始信息"])


class CollectedEvents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths, _, cls.links = catalog(Path("."), None, None)

    def row(self, key, at, pos=None):
        return view(Document.parse(self.paths[key].read_bytes(), key), self.links, at, pos)

    def test_repeal_does_not_propagate(self):
        key = "CN-SFJS-最高人民法院关于审理劳动争议案件适用法律问题的解释（一）@2020-12-29"
        r = self.row(key, "2025-09-01", "[179]")
        self.assertIn("第三十二条", r["原始信息"]["所查片段"]["原文"])
        self.assertEqual(r["计算信息"]["事件"][0]["时间比较"], "当日")
        self.assertIsNone(r["计算信息"]["版本终止日"])
        self.assertFalse(self.row(key, "2025-09-01", "[181]")["计算信息"]["事件"])
        self.assertIsNone(self.row(key, "2025-09-02")["计算信息"]["版本终止日"])

    def test_revision_and_amendment(self):
        prior, current = "CN-FL-中华人民共和国立法法@2015-03-15", "CN-FL-中华人民共和国立法法@2023-03-13"
        r = self.row(current, "2023-03-14")
        self.assertEqual(r["原始信息"]["施行日期"], "2000-07-01")
        self.assertEqual(r["计算信息"]["起始日比较"], "尚未到达")
        self.assertEqual(r["计算信息"]["前序版本"], [prior])
        self.assertEqual(r["计算信息"]["版本起始日"], "2023-03-15")
        self.assertEqual(self.row(prior, "2023-03-15")["计算信息"]["终止日比较"], "当日")
        company = self.row("CN-FL-中华人民共和国公司法@2023-12-29", "2024-07-01")
        self.assertEqual(company["计算信息"]["起始日比较"], "当日")
        self.assertEqual(company["原始信息"]["立法事件"][0]["依据版本"], company["原始信息"]["版本编号"])
        criminal = self.row("CN-FL-中华人民共和国刑法@2023-12-29", "2024-03-01")
        self.assertEqual(criminal["计算信息"]["起始日比较"], "当日")

    def test_transition_and_partial_dates(self):
        bank = "CN-BMGZ-全球系统重要性银行总损失吸收能力管理办法@2021-10-27"
        for day, phases in [("2024-12-31", ["尚未到达", "尚未到达"]),
                            ("2025-01-01", ["区间内", "尚未到达"]),
                            ("2029-12-31", ["区间内", "尚未到达"]),
                            ("2030-01-01", ["已过截止日", "当日"])]:
            r = self.row(bank, day, "[149, 163]")["计算信息"]
            self.assertEqual([e["时间比较"] for e in r["事件"]], phases)
            self.assertEqual(r["版本起始日"], "2021-12-01")
        bills = self.row("CN-BMGZ-商业汇票承兑、贴现与再贴现管理办法@2022-11-11", "2023-01-01")
        self.assertEqual(bills["计算信息"]["起始日比较"], "当日")
        self.assertEqual(bills["计算信息"]["事件"][0]["时间比较"], "尚未到达")

    def test_document_repeal_and_query(self):
        row = self.row("CN-FL-中华人民共和国合同法@1999-03-15", "2021-01-01")
        self.assertEqual(row["计算信息"]["文献终止依据"], "文献废止")
        self.assertEqual(row["计算信息"]["文献终止日比较"], "当日")
        self.assertIsNone(row["计算信息"]["版本终止日"])
        args = SimpleNamespace(source=Path("."), name="中华人民共和国立法法", at="2023-03-15",
                               all=False, stats=False, category="法律", position=None, lines=False)
        rows = list(query(args))
        self.assertGreaterEqual(len(rows), 2)
        args.position = "[3]"
        with self.assertRaises(ValueError):
            list(query(args))
        args.name, args.lines, args.position = "CN-FL-中华人民共和国立法法@2023-03-13", True, None
        numbered, = query(args)
        self.assertEqual(numbered["原始信息"]["正文行"][0]["行"], 1)

    def test_event_position(self):
        source = "CN-FL-中华人民共和国刑法修正案（十二）@2023-12-29"
        args = SimpleNamespace(source=Path("."), name=source+"#1", at="2024-03-01",
                               all=False, stats=False, category="法律", position=None, lines=False)
        row, = query(args)
        self.assertEqual(row["原始信息"]["依据版本"], source)
        self.assertEqual(row["原始信息"]["变更后版本"], "CN-FL-中华人民共和国刑法@2023-12-29")
        self.assertEqual(row["计算信息"]["时间比较"], "当日")
        args.name = source + "#999"
        with self.assertRaisesRegex(ValueError, "未找到立法事件"):
            list(query(args))
