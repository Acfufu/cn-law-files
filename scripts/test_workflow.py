"""Offline regression tests. Run python3 -m unittest discover -s scripts."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import board
import check
import stack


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
                    return {"branch": branch, "repo": board.REPO, "pr": "OPEN"}.get(cmd[1], "")
                with patch.object(stack, "run", side_effect=run) as calls, \
                     patch.object(stack, "snapshot", return_value=("alice", {}, {}, {"B001": {"认领人": "alice"}})), \
                     patch.object(stack, "subprocess"), patch("sys.argv", ["stack.py", "test", str(body)]):
                    stack.main()
                    self.assertEqual(calls.call_args.args[0:7], ("gh", "pr", "create", "--base", expected, "--head", branch))

    def test_version(self):
        cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                path = Path("corpus/法律/示例/2025.md")
                path.parent.mkdir(parents=True)
                path.write_text('---\ntitle: "示例"\ntype: "法律"\nauthority: "示例机关"\nversion: "2025"\n'
                                'source_url: "https://example.org/doc"\nsource_type: "official"\n'
                                'retrieved: "2026-01-01"\nverification: "pending"\n---\n# 示例\n正文')
                self.assertEqual(check.document(path)["version"], "2025")
                with self.assertRaises(ValueError):
                    check.document(path.rename(path.with_name("2026.md")))
            finally:
                os.chdir(cwd)
