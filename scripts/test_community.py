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
            self.assertEqual(request.call_args.args, ("https://api.github.com/next?after=abc",))

    def test_only_available(self):
        fields = [{"name": "Status", "id": 1}, {"name": "认领人", "id": 2}]

        def card(key, state="待领取", owner=None, archived=None):
            return {"content": {"title": key + " 书名"}, "archived_at": archived,
                    "fields": [{"name": "Status", "value": {"name": {"raw": state}}},
                               {"name": "认领人", "value": owner}]}

        cards = [card("B001"), card("B002", "已完成"), card("B003", owner={"raw": "x"}),
                 card("B004", archived="2026-01-01"), card("L001"), {"content": None}]
        with patch.object(community, "pages", side_effect=[fields, cards]):
            self.assertEqual(list(community.available()), ["B001"])

    def test_open_pr_blocks_both_workflows(self):
        prs = [{"head": {"ref": "community/B001"}, "title": "整理", "draft": True},
               {"head": {"ref": "work/B002/02"}, "title": "续做"},
               {"head": {"ref": "patch"}, "title": "[B003] 整理"},
               {"head": {"ref": "patch"}, "title": "B004 建立书目"}]
        self.assertEqual(board.pr_books(prs), {"B001", "B002", "B003", "B004"})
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
