import json
import unittest
from unittest.mock import patch

import automerge as auto
import board


class Official(unittest.TestCase):
    path = "corpus/法律/示例/versions/2020-01-01.md"
    text = """---
名称: "示例"
获取方式: "官方原文"
校对状态: "机器校验"
来源: "https://www.gov.cn/example.html"
---
# 示例
第一条 正文
"""

    def test_progress(self):
        for text in ("待拆目", "全文 1/2", "全文 1/1 · 独立文件 0/1"):
            self.assertFalse(board.complete(text))
        self.assertTrue(board.complete("全文 1/1 · 独立文件 2/2"))
        self.assertTrue(board.complete("504/504 · 官方 504 · OCR 0"))

    @patch.object(auto, "download", return_value="<title>示例</title><p>第一条　正文</p>".encode())
    def test_source(self, download):
        auto.eligible({self.path: "A"}, None, lambda _: self.text)
        for old, new in [("官方原文", "OCR"), ("正文", "待核"), ("正文", "错字"),
                         ("www.gov.cn", "www.gov.cn.example.org")]:
            with self.assertRaises(ValueError):
                auto.verify(self.text.replace(old, new))
        self.assertEqual(download.call_count, 2)

    def test_mixed(self):
        for changes in [{self.path: "M"}, {self.path: "A", "scripts/check.py": "M"},
                        {self.path: "A", "README.md": "M"}, {self.path: "A", "extra": "D"}]:
            with self.assertRaises(ValueError):
                auto.eligible(changes, lambda _: "原说明", lambda _: "新说明")

    @patch.object(auto, "run")
    def test_skip(self, run):
        for draft, base in [(True, "main"), (False, "work/B001/01")]:
            run.return_value = json.dumps(dict(draft=draft, state="open", base=dict(ref=base)))
            self.assertFalse(auto.merge(1))
        self.assertEqual(run.call_count, 2)

    @patch.object(auto, "run")
    def test_skip_stale_workflow(self, run):
        run.return_value = json.dumps(dict(draft=False, state="open", base=dict(ref="main"),
                                           head=dict(sha="new")))
        self.assertFalse(auto.merge(1, "old"))
        run.assert_called_once()

    @patch.object(auto, "eligible")
    @patch.object(auto, "run")
    def test_merge_only_checked_commit(self, run, eligible):
        pr = dict(draft=False, state="open", base=dict(ref="main", sha="a"),
                  head=dict(sha="b"), changed_files=1, mergeable_state="clean")
        for result, head in [("failure", "b"), ("success", "c"), ("success", "b")]:
            checks = dict(check_runs=[dict(app=dict(id=15368), name="check",
                                           status="completed", conclusion=result)])
            run.side_effect = [json.dumps(pr), "", "a", ":000000 100644 000 bbb A\0file\0",
                               json.dumps(checks), json.dumps(dict(pr, head=dict(sha=head))), ""]
            if result == "success" and head == "b":
                self.assertTrue(auto.merge(1))
                self.assertEqual(run.call_args.args[-2:], ("--match-head-commit", "b"))
            else:
                with self.assertRaises(ValueError):
                    auto.merge(1)
                self.assertNotIn("merge", run.call_args.args)
