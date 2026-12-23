"""Exercise the same public interface used by a consumer, using temporary commits."""
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from law.__main__ import main
from law.body import Body, Document, digest
from law.dependencies import load, tomllib, write
from law.errata import affected, validate
from law.source import Source

VID = "CN-FL-测试法@2020-01-01"
PATH = "corpus/法律/测试法/versions/2020-01-01.md"
TEXT = "公 告\n\n第一条 甲乙丙丁\n第二条 条文\n"


def fixture(text=TEXT, **kwargs):
    meta = {"名称": "测试法", "版本编号": VID, "文献编号": VID.split("@")[0], "版本": "2020-01-01",
            "来源": "https://example.gov.cn/law", "获取方式": "官方原文", "校对状态": "机器校验", "类别": "法律"}
    meta.update(kwargs)
    fields = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in meta.items())
    return f"---\n{fields}\n---\n\n# {meta['名称']}\n\n> 来源 <!-- source -->\n\n{text}".encode()


class Positions(unittest.TestCase):
    def test_position_semantics(self):
        b = Body.parse("𠮷a中🦀\n\n中文\n第四行\n")
        for pos, text in [("[1]", "𠮷a中🦀"), ("[1, 3]", "𠮷a中🦀\n\n中文"),
                          ("[1:3,1:4]", "中🦀"), ("[1:4, 3:1]", "🦀\n\n中"), ("[4]", "第四行")]:
            self.assertEqual(b.select(pos), text)
            self.assertEqual(b.select(b.position(*b.bounds(pos))), text)
        self.assertEqual(Body.parse("a\n\nb").select("[3:1, 3:1]"), "b")
        self.assertEqual(Body.parse("a\n\nb").select("[3]"), Body.parse("aaaa\n\nb").select("[3]"))
        self.assertEqual(b.position(*b.bounds("[1, 2]")), "[1, 2]")

    def test_relocation_preserves_whole_line_scope(self):
        b = Body.parse("题注\n第一条 甲乙丙\n\n第二条 原文\n")
        self.assertIsNone(b.relocate("第一条 甲乙", "[1]"))
        self.assertEqual(b.relocate("第一条 甲乙丙", "[1]"), "[2]")
        self.assertEqual(b.relocate("第一条 甲乙丙\n", "[1, 2]"), "[2, 3]")
        self.assertEqual(b.relocate("甲乙", "[1:1, 1:2]"), "[2:5, 2:6]")

    def test_explicit_range_stays_explicit_after_move(self):
        body = Body.parse("新增一行\n甲乙\n")
        self.assertEqual(body.relocate("甲乙", "[1:1, 1:2]"), "[2:1, 2:2]")

    def test_bad_coordinates(self):
        for pos in ("[0]", "[2]", "[5]", "[3, 1]", "[1:3,1:2]", "[3:0, 3:1]", "[3:1,3:3]",
                    "[2:1,4:1]", "[1:1,4]", "[1:1]", "[00]", "3", [1, 3]):
            with self.subTest(pos), self.assertRaises(ValueError):
                Body.parse("abcd\n\n中文\n四\n").bounds(pos)

    def test_strict_source_marker(self):
        raw = fixture()
        self.assertEqual(Document.parse(raw, VID).body.text, TEXT)
        self.assertEqual(Document.parse(fixture(备注="another field")).body.text, TEXT)
        for bad in (raw.replace(b"source", b"other"), raw + b"<!-- source -->",
                    raw.replace(b"-->\n\n", b"-->\n"), raw.replace(b"\n", b"\r\n"), raw + b"\xff"):
            with self.assertRaises(ValueError):
                Document.parse(bad)


@unittest.skipIf(tomllib is None, "Python 3.10 未安装 CLI 的 tomli 依赖")
class Dependencies(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo, self.project, self.cache = [self.root / n for n in ("upstream", "consumer", "cache")]
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.org")
        self.base = self.commit()
        self.cli("init", VID, "--range", "[3:5, 3:6]")
        self.cli("lock", "--commit", self.base)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args]).decode().strip()

    def commit(self, text=TEXT, entries=None, missing=False, **kwargs):
        raw = fixture(text, **kwargs)
        manifest = {"version_id": VID, "source_file": PATH, "source_sha256": digest(raw)}
        for name, data in [(PATH, raw), ("dist/version_lock.jsonl", b"" if missing else json.dumps(manifest).encode()),
                           ("errata/records.json", json.dumps({"格式版本": 1, "勘误": entries or []}).encode())]:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            self.git("add", name)
        self.git("commit", "-qm", "test")
        return self.git("rev-parse", "HEAD")

    def cli(self, command, *args, ok=True, project=None):
        out, error = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(error):
            code = main([command, "--project", str(project or self.project), "--source", str(self.repo),
                         "--cache", str(self.cache), *args])
        self.assertEqual(code, 0 if ok else 1, (args, error.getvalue(), out.getvalue()))
        return (out if ok else error).getvalue()

    def entry(self, replacement):
        return {"版本编号": VID, "错误正文摘要": digest(TEXT), "受影响提交": [self.base], "位置": "[3]",
                "原文": "第一条 甲乙丙丁", "更正为": replacement, "依据": "测试公报"}

    def test_independent_cache_and_update(self):
        self.assertEqual(json.loads(self.cli("read"))["引用"][0]["原文"], "甲乙")
        commit = self.commit("标题\n" + TEXT)
        original = (self.project / "law.lock").read_bytes()
        self.assertIn("重定位", self.cli("diff", "--commit", commit))
        new = self.root / "new"
        self.cli("update", "--commit", commit, "--output", str(new))
        self.assertEqual(load(new)["references"][0]["ranges"], ["[4:5, 4:6]"])
        self.assertEqual(original, (self.project / "law.lock").read_bytes())
        self.assertEqual(json.loads(self.cli("read", project=new))["引用"][0]["原文"], "甲乙")
        self.repo.rename(self.root / "moved")
        self.assertIn("缓存", self.cli("check", "--offline"))
        self.assertIn("缓存", self.cli("check"))
        self.assertEqual(json.loads(self.cli("read", "--offline"))["引用"][0]["原文"], "甲乙")

    def test_missing_or_multiple_matches(self):
        for day in (self.commit(text="甲乙\n甲乙\n"), self.commit(text="丙丁\n"), self.commit(missing=True)):
            target = self.root / "next"
            self.cli("update", "--commit", day, "--output", str(target), ok=False)
            self.assertFalse(target.exists())

    def test_errata_scope_and_offline(self):
        self.commit(entries=[self.entry("第一条 甲乙丙戊")])
        self.assertEqual(json.loads(self.cli("check"))["命中"], [])
        self.commit(entries=[self.entry("第一条 甲戊丙丁")])
        self.assertIn("阻断", self.cli("check", ok=False))
        self.assertIn("阻断", self.cli("read", "--offline", ok=False))
        spec = load(self.project)
        write(self.project / "law.toml", dict(spec, errata="warn"))
        self.assertIn("告警", self.cli("check", "--offline"))
        self.assertIn("告警", self.cli("check"))
        next((self.cache / "blobs").iterdir()).write_bytes(b"broken")
        self.assertIn("文件摘要不符", self.cli("check", ok=False))

    def test_errata_insert_delete_and_whole(self):
        project = self.root / "whole"
        self.cli("init", VID, project=project)
        self.cli("lock", "--commit", self.base, project=project)
        for replacement in ("第一条 甲丙丁", "第一条 甲字乙丙丁"):
            self.commit(entries=[self.entry(replacement)])
            self.assertIn("阻断", self.cli("check", ok=False))
        self.commit(entries=[self.entry("第一条 甲乙丙戊")])
        self.assertIn("通过", self.cli("check"))
        self.assertIn("阻断", self.cli("check", project=project, ok=False))
        self.commit(text=TEXT.replace("丁", "戊"), entries=[self.entry("第一条 甲乙丙戊")])
        self.assertIn("阻断", self.cli("check", project=project, ok=False))

    def test_line_boundary_insertions_and_explicit_character_range(self):
        project = self.root / "line"
        self.cli("init", VID, "--range", "[3]", project=project)
        self.cli("lock", "--commit", self.base, project=project)
        for replacement in ("第一条 甲乙丙丁。", "补正 第一条 甲乙丙丁"):
            self.commit(entries=[self.entry(replacement)])
            self.assertIn("阻断", self.cli("check", project=project, ok=False))
            self.assertIn("通过", self.cli("check"))
        self.commit(entries=[self.entry("新行\n第一条 甲乙丙丁")])
        self.assertIn("通过", self.cli("check", project=project))

    def test_index_status_and_tampering(self):
        for fields in ({"获取方式": "上游整理"}, {"校对状态": "待核验"}, {"版本编号": "wrong"}):
            commit = self.commit(**fields)
            self.cli("diff", "--commit", commit, ok=False)
        self.cli("lock", "--commit", self.base, ok=False)
        spec = load(self.project)
        lock = load(self.project, True)
        lock["references"][0]["text_sha256"][0] = "0" * 64
        write(self.project / "law.lock", lock)
        self.assertIn("片段摘要不符", self.cli("check", ok=False))
        spec["references"][0]["ranges"] = ["[1]"]
        write(self.project / "law.toml", spec)
        self.assertIn("位置不同", self.cli("check", ok=False))

    def test_no_implicit_current_version(self):
        old = next((self.cache / "blobs").iterdir())
        old.unlink()
        source = Source(cache=self.cache, offline=True)
        with patch.object(source, "remote", side_effect=AssertionError), self.assertRaisesRegex(ValueError, "缓存缺失"):
            source.blob(self.base, PATH, old.name)
        with patch.object(source, "remote", side_effect=AssertionError):
            self.assertEqual(source.errata()[1]["来源"], "未检查")
        self.assertIn("本地提交", self.cli("check", "--offline"))
        with self.assertRaises(ValueError):
            source.blob(self.base, "corpus/../x/versions/x.md", old.name)
        with self.assertRaises(ValueError):
            validate({"格式版本": 1, "勘误": [{"版本编号": VID}]})

    def test_missing_ledger_is_visible_even_with_valid_text(self):
        with patch.object(Source, "errata", return_value=([], {"来源": "未检查"})):
            result = json.loads(self.cli("read", "--offline"))
        self.assertEqual(result["结果"], "告警")
        self.assertEqual(result["引用"][0]["原文"], "甲乙")
        self.assertEqual(result["勘误检查"]["来源"], "未检查")

    def test_network_failure_and_bad_ledger(self):
        source = Source(cache=self.cache)
        record = self.entry("第一条 甲丙丁")
        head = json.dumps({"sha": self.base}).encode()
        ledger = json.dumps({"格式版本": 1, "勘误": [record]}).encode()
        with patch.object(source, "remote", side_effect=[head, ledger]):
            self.assertEqual(source.errata()[1]["来源"], "远端")
        with patch.object(source, "remote", side_effect=OSError("中断")):
            entries, status = source.errata()
            self.assertEqual((entries, status["来源"]), ([record], "缓存"))
            self.assertTrue(status["截至"])
        with patch.object(source, "remote", side_effect=[head, b"{}"]), self.assertRaises(ValueError):
            source.errata()
        with patch.object(source, "remote", side_effect=[head, ledger]), \
                patch("law.source.atomic", side_effect=OSError("disk full")), self.assertRaises(OSError):
            source.errata()

    def test_init_rejects_invalid_coordinates(self):
        for positions in [["[0]"], ["[1:4,1:2]"], ["[1]", "[1, 1]"]]:
            out = self.root / "invalid"
            flags = [flag for pos in positions for flag in ("--range", pos)]
            self.cli("init", VID, *flags, project=out, ok=False)
            self.assertFalse(out.exists())


class Pilot(unittest.TestCase):
    @unittest.skipIf(tomllib is None, "Python 3.10 未安装 CLI 的 tomli 依赖")
    def test_committed_11_articles(self):
        from article_index import PILOT_VERSION
        project = Path("examples/law-pilot")
        lock = load(project, True)
        row = lock["references"][0]
        source = Source(".", offline=True)
        try:
            source.git("cat-file", "-e", lock["commit"])
        except OSError:
            self.skipTest("浅克隆未包含试点提交")
        doc = Document.parse(source.read(lock["commit"], row["path"]), PILOT_VERSION)
        self.assertEqual(doc.file_sha256, row["file_sha256"])
        self.assertEqual(len(row["ranges"]), 11)
        self.assertEqual(row["text_sha256"], [digest(doc.body.select(p)) for p in row["ranges"]])
        self.assertEqual(row["text_sha256"][0], "dcf1053b5be0cc5c913beedb042c34d0e3949fa95060b9ab137043bb5fa5ceda")

    def test_historical_errata(self):
        items = validate(json.loads(Path("errata/records.json").read_bytes()))
        with TemporaryDirectory() as folder:
            source = Source(".", cache=folder, offline=True)
            verified = 0
            for item in items:
                key = item["版本编号"]
                commits = set(item["受影响提交"])
                commits.update(item[k] for k in ("引入提交", "修复提交") if k in item)
                for commit in commits:
                    try:
                        source.git("cat-file", "-e", commit)
                    except OSError:
                        continue
                    path, sha = source.resolve(commit, {key})[key]
                    doc = Document.parse(source.blob(commit, path, sha), key)
                    self.assertEqual(affected(item, doc, commit, None), commit != item.get("修复提交"))
                    if item.get("引入提交") == commit and item["原文"] == "380吨":
                        self.assertTrue(affected(item, doc, commit, doc.body.bounds("[43:118, 43:121]")))
                        self.assertFalse(affected(item, doc, commit, doc.body.bounds("[43:119, 43:121]")))
                    verified += 1
            if not verified:
                self.skipTest("浅克隆未包含历史勘误提交")
