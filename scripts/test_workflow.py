"""Offline regression tests. Run python3 -m unittest discover -s scripts."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import board
import check
import stack
import versions
from diff import compare


class Workflow(unittest.TestCase):
    def test_multi_claim_and_conflict(self):
        rows = {k: {"Status": "待领取", "id": k} for k in ("B001", "B002")}
        fields = {"Status": "status", "认领人": "login"}
        states = {"处理中": "progress"}
        def refresh():
            for row in rows.values():
                if row.get("pending"):
                    row.update({"认领人": "alice", "Status": "处理中"})
            return "alice", fields, states, rows
        def submit(lines):
            for key in rows:
                if key in lines[0]:
                    rows[key]["pending"] = True
        with patch.object(board, "snapshot", refresh), patch.object(board, "batch", submit), \
             patch.object(board, "inventory", return_value=rows), patch.object(board, "subprocess") as cli, \
             patch("sys.argv", ["board.py", "claim", "B001", "B002"]):
            board.main()
            with self.assertRaises(SystemExit):
                board.claim("B001", "bob", fields, states, rows)
            self.assertEqual(cli.run.call_count, 2)

    def test_stack(self):
        with tempfile.TemporaryDirectory() as tmp:
            body = Path(tmp) / "body.md"
            body.write_text("test")
            for part, expected in (("01", "main"), ("02", "work/B001/01")):
                branch = f"work/B001/{part}"
                def run(*cmd):
                    if cmd[1:3] == ("pr", "create"):
                        return "https://github.com/" + board.REPO + "/pull/10"
                    return {"branch": branch, "repo": board.REPO, "pr": "OPEN"}.get(cmd[1], "")
                with patch.object(stack, "run", side_effect=run) as calls, \
                     patch.object(stack, "snapshot", return_value=("alice", {}, {}, {"B001": {"认领人": "alice"}})), \
                     patch.object(stack.automerge, "merge", return_value=False) as merge, patch.object(stack, "subprocess"), patch("sys.argv", ["stack.py", "test", str(body)]):
                    stack.main()
                    self.assertEqual(merge.called, expected == "main")
                    self.assertEqual(calls.call_args.args[0:7], ("gh", "pr", "create", "--base", expected, "--head", branch))


class Versions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        self.root = Path("corpus/法律/示例")
        (self.root / "versions").mkdir(parents=True)
        self.key = versions.doc_id("法律", "示例")
        self.info = dict(名称="新名称", 首次正式名称="示例", 历史名称=["示例"],
                         制定机关="机关", 类别="法律", 文献编号=self.key)
        (self.root / "metadata.yaml").write_text(self.serialize(self.info))

    @staticmethod
    def serialize(values):
        import json
        return "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in values.items())

    def version(self, day="2025-01-02", name="示例", **overrides):
        path = self.root / "versions" / f"{day}.md"
        values = dict(名称=name, 文献编号=self.key, 版本编号=f"{self.key}@{day}", 类别="法律",
                      制定机关="机关", 版本=day, 日期依据="公布日期", 公布日期=day,
                      来源="https://example.org/doc", 获取方式="官方原文", 获取日期="2026-01-01",
                      校对状态="待校对")
        values.update(overrides)
        path.write_text(f"---\n{self.serialize(values)}---\n# {name}\n正文 {day}\n")
        return path

    def test_rename_and_diff(self):
        paths = [self.version(), self.version("2025-06-01", "新名称")]
        docs = {str(p): check.document(p) for p in paths}
        self.assertEqual(self.key, "CN-FL-示例")
        self.assertEqual(versions.registry(docs, True), 1)
        self.assertEqual(versions.registry(docs), 1)
        changes = list(compare(self.key, "2025-01-02", "2025-06-01"))
        self.assertIn("-# 示例", changes)
        self.assertIn("+# 新名称", changes)
        self.assertFalse(any("获取日期" in line for line in changes))
        (self.root / "README.md").write_text("")
        with self.assertRaises(ValueError):
            versions.registry(docs)

    def test_sources(self):
        path = self.version()
        m, original = versions.read_version(path)
        versions.sync_banner(path, m, True)
        versions.sync_banner(path, m, False)
        self.assertIn("[官方原文](<https://example.org/doc>)", path.read_text())
        self.assertEqual(versions.read_version(path)[1].strip(), original.strip())
        m.update(获取方式="上游整理", 校对状态="待核验", 上游链接="https://github.com/example/data")
        self.assertIn("待核验", versions.banner(m))
        self.assertNotIn("官方原文", versions.banner(m))
        m["官网链接"] = "https://flk.npc.gov.cn/detail?id=123"
        self.assertIn("官网线索", versions.banner(m))
        with self.assertRaises(ValueError):
            versions.sync_banner(path, m, False)
        m["官网链接"] = "https://gov.cn.example.org/file"
        with self.assertRaises(ValueError):
            versions.banner(m)

    def test_reject_legacy_and_wrong_dates(self):
        for args in [dict(版本编号="法释〔2025〕1号"), dict(版本="法释〔2025〕1号"),
                     dict(公布日期="2025-02-29"), dict(公布日期="2025-01-03")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                check.document(self.version(**args))
        with self.assertRaises(ValueError):
            versions.fields('version: "2025-01-02"')
        path = self.version()
        with self.assertRaises(ValueError):
            check.document(path.rename(path.with_name("2025-02-02.md")))

    def test_authority_suffix_and_historical_names(self):
        info = dict(self.info, 同名区分=True)
        with self.assertRaises(ValueError):
            versions.check_registry(info)
        info["文献编号"] = versions.doc_id("法律", "示例", "机关")
        self.assertEqual(info["文献编号"], "CN-FL-示例-机关")
        versions.check_registry(info)
        with self.assertRaises(ValueError):
            versions.check_registry(dict(info, 历史名称=[]))
