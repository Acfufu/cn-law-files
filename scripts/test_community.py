import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import board
import community


class Community(unittest.TestCase):
    def test_public_pagination(self):
        first, second = io.BytesIO(b'[1]'), io.BytesIO(b'[2]')
        first.headers = {"Link": '<https://api.github.com/next?after=abc>; rel="next"'}
        second.headers = {}
        with patch.object(community, "urlopen", side_effect=[first, second]) as request:
            self.assertEqual(list(community.pages("test")), [1, 2])
            self.assertEqual(request.call_args.args[0].full_url, "https://api.github.com/next?after=abc")

    def test_optional_token_header(self):
        url = "https://api.github.com/test"
        with patch.dict(community.os.environ, {"GITHUB_TOKEN": "gho_example"}):
            self.assertEqual(community.request(url).get_header("Authorization"), "Bearer gho_example")
        with patch.dict(community.os.environ, {}, clear=True):
            self.assertIsNone(community.request(url).get_header("Authorization"))

    def test_only_available(self):
        fields = [{"name": "Status", "id": 1}, {"name": "认领人", "id": 2}]

        def card(key, state="待领取", owner=None, archived=None):
            return {"content": {"title": key + " 书名"}, "archived_at": archived,
                    "fields": [{"name": "Status", "value": {"name": {"raw": state}}},
                               {"name": "认领人", "value": owner}]}

        cards = [card("B001"), card("B002", "已完成"), card("B003", owner={"raw": "x"}),
                 card("B004", archived="2026-01-01"), card("L001"), card("V002"), card("X001"), {"content": None}]
        with patch.object(community, "pages", side_effect=[fields, cards]):
            self.assertEqual(list(community.available()), ["B001", "L001", "V002"])

    def test_open_pr_blocks_both_workflows(self):
        prs = [{"head": {"ref": "community/B001"}, "title": "整理", "draft": True},
               {"head": {"ref": "work/B002/02"}, "title": "续做"},
               {"head": {"ref": "patch"}, "title": "[B003] 整理"},
               {"head": {"ref": "patch"}, "title": "B004 建立书目"}]
        self.assertEqual(board.pr_tasks(prs), {"B001", "B002", "B003", "B004"})
        with patch.object(board.subprocess, "check_output", return_value=json.dumps(prs[0])), \
                patch.object(board.subprocess, "run") as push:
            with self.assertRaisesRegex(SystemExit, "开放 PR"):
                board.claim("B001", "test", {}, {}, {"B001": {"Status": "待领取"}})
            push.assert_not_called()

    def test_skip_busy_and_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key, entries in [("B001", []), ("B002", [{"路径": "a"}]),
                                 ("B003", []), ("B004", [{"路径": None}])]:
                (root / key).mkdir()
                (root / key / "book.json").write_text(json.dumps(
                    {"类型": "待整理", "书名": key, "原件": "p", "条目": entries}))
            selected = community.tasks(["B001", "B002", "B003", "B004"], {"B001"}, root)
            self.assertEqual([x["书号"] for x in selected], ["B003", "B004"])

    def test_catalog_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key, kind, entries in [("B001", "待整理", [{"路径": None}]), ("B002", "待检查", []),
                                       ("B003", "待整理", []), ("B004", "待整理", [])]:
                (root / key).mkdir()
                (root / key / "book.json").write_text(json.dumps(
                    {"类型": kind, "书名": key, "原件": "p", "条目": entries}))
            keys = ["B001", "B002", "B003", "B004", "V001", "L001", "D001"]
            from functools import partial
            with patch.object(community, "tasks", partial(community.tasks, root=root)), \
                    patch.object(community, "versions", side_effect=AssertionError("不应扫描正文")), \
                    patch.object(community.random, "shuffle"):
                for kind in (None, "convert", "catalog"):
                    self.assertEqual(community.choose(keys, {"B003"}, kind=kind)["任务号"], "B004")
                self.assertIsNone(community.choose(keys, {"B003", "B004"}, kind="catalog"))
                self.assertEqual(community.choose(keys, set(), "B001")["任务号"], "B001")
                self.assertEqual(community.choose(keys, {"B003", "B004"}, kind="convert")["任务号"], "B001")

    def test_history_skips_recorded_and_reports_shared_link(self):
        law = {"文献编号": "CN-FL-示例法", "名称": "示例法", "优先级": "P0", "目录依据": "index",
               "已知版本": [{"日期": day, "依据": "source"} for day in ("2000-01-01", "2010-01-01")],
               "独立文件": [{"文献编号": "CN-FL-修正案", "名称": "修正案", "日期": "2008-01-01", "依据": "other"}]}
        registry = {"L001": law}
        actual = {"CN-FL-示例法@2010-01-01"}
        tasks = list(community.history(registry, actual, ["L001"], set()))
        self.assertEqual([t["版本编号"] for t in tasks], ["CN-FL-示例法@2000-01-01", "CN-FL-修正案@2008-01-01"])
        self.assertIn("提示", tasks[0])
        self.assertEqual(list(community.history(registry, actual, ["L001"], {"L001"})), [])

    def test_verify_one_version_at_a_time(self):
        def row(day, state="待核验"):
            return Path(day), {"版本编号": "CN-FL-示例法@" + day, "校对状态": state, "类别": "法律",
                               "日期依据": "公布日期", "获取方式": "文本提取", "来源": "rawdata/book.pdf"}
        a, b = row("2000-01-01"), row("2010-01-01")
        key = community.official_task(*a, "V001")["任务号"]
        busy = board.pr_tasks([{"head": {"ref": "community/" + key}, "title": "核验"},
                               {"head": {"ref": "patch"}, "title": "[L005] 补收"}])
        self.assertEqual(busy, {key, "L005"})
        with patch.object(community, "versions", return_value=[a, b, (a[0], dict(a[1], 获取方式="官方原文"))]):
            self.assertEqual(community.choose(["V001"], busy, kind="official")["路径"], "2010-01-01")
            self.assertIsNone(community.choose(["V001"], busy, key))
            self.assertEqual(community.choose(["V001"], set(), key)["路径"], "2000-01-01")
            self.assertIsNone(community.choose(["V001"], set(), kind="history"))

    def test_no_history_gaps_falls_back_to_book(self):
        with patch.object(community.random, "shuffle"), patch.object(community, "versions", return_value=[]), \
             patch.object(community, "catalog", return_value={}), \
             patch.object(community, "tasks", return_value=iter([{"任务号": "B004"}])):
            self.assertEqual(community.choose(["L005", "V001", "B004"], set())["任务号"], "B004")

    def test_priority_and_provenance(self):
        def row(day, **extra):
            return Path(day), dict({"版本编号": "法@" + day, "类别": "法律", "来源": "旧稿",
                                    "获取方式": "文本提取", "校对状态": "机器校验", "日期依据": "公布日期"}, **extra)
        rows = [row("2000", 官网链接="https://example.gov.cn"), row("2020"),
                row("2021", 获取方式="官方原文", 校对状态="待校对")]
        plan = {"L001": {"优先级": "P0", "文献编号": "法", "已知版本": [{"日期": "2020"}], "独立文件": []}}
        with patch.object(community, "versions", return_value=rows), patch.object(community, "catalog", return_value=plan):
            selected = community.choose(["V001"], set())
            self.assertEqual(selected["版本编号"], "法@2020")
            self.assertEqual(selected["类型"], "官方原文补全")
            self.assertEqual(selected["推荐模板"], ".github/PULL_REQUEST_TEMPLATE/official.md")
            self.assertEqual(community.choose(["V001"], {selected["任务号"]})["版本编号"], "法@2000")
        self.assertIsNone(community.official_task(*rows[-1], "V001"))

    def test_recommended_pr_template_by_task_kind(self):
        self.assertEqual(community.template_for({"类型": "官方原文补全"}),
                         ".github/PULL_REQUEST_TEMPLATE/official.md")
        self.assertEqual(community.template_for({"类型": "历史补收"}),
                         ".github/PULL_REQUEST_TEMPLATE/official.md")
        for kind in ("原件转换", "交叉核验", "差异处理"):
            self.assertEqual(community.template_for({"类型": kind}),
                             ".github/PULL_REQUEST_TEMPLATE/correction.md")
        self.assertEqual(community.template_for({"类型": "未知类型"}),
                         ".github/pull_request_template.md")

        with patch.object(community.random, "shuffle"), patch.object(community, "versions", return_value=[]), \
             patch.object(community, "catalog", return_value={}), \
             patch.object(community, "tasks", return_value=iter([{"任务号": "B004", "类型": "原件转换"}])):
            selected = community.choose(["B004"], set())
            self.assertEqual(selected["推荐模板"], ".github/PULL_REQUEST_TEMPLATE/correction.md")
