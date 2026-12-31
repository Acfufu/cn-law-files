import contextlib
import gzip
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import article_index as ai
import index_db
import locate
import versions as vs
from index_db import build


def meta_text(meta, fenced=True):
    lines = "".join(f"{key}: {json.dumps(value, ensure_ascii=False)}\n" for key, value in meta.items())
    return "---\n" + lines + "---\n" if fenced else lines


def write_doc(root, category, name, authority, version_specs, history=()):
    first = name
    doc_id = vs.doc_id(category, first)
    folder = root / "corpus" / category / first
    (folder / "versions").mkdir(parents=True, exist_ok=True)
    (folder / "metadata.yaml").write_text(meta_text({
        "文献编号": doc_id, "名称": name, "类别": category, "制定机关": authority,
        "首次正式名称": first, "历史名称": list(history),
    }, fenced=False))
    for spec in version_specs:
        day = spec["date"]
        meta = {
            "名称": name, "文献编号": doc_id, "类别": category, "制定机关": authority,
            "版本": day, "版本编号": f"{doc_id}@{day}", "日期依据": "公布日期", "公布日期": day,
            "来源": spec.get("source", "https://example.gov.cn/x"),
            "获取方式": spec.get("method", "官方原文"),
            "校对状态": spec.get("verification", "机器校验"),
        }
        if spec.get("effective"):
            meta["施行日期"] = spec["effective"]
        if spec.get("number"):
            meta["文号"] = spec["number"]
        banner = f"> [官方原文](<{meta['来源']}>) <!-- source -->"
        text = meta_text(meta) + f"\n# {name}\n\n{banner}\n\n{spec['body']}"
        (folder / "versions" / f"{day}.md").write_text(text)
    return doc_id


def write_fixture(root):
    law = write_doc(root, "法律", "中华人民共和国示例法", "全国人民代表大会", [
        {"date": "2020-01-01", "effective": "2020-01-01", "number": "主席令第1号",
         "body": "第一条 诉讼时效期间为三年。\n\n第二条 依照本法第一条规定的期间计算。\n"},
        {"date": "2019-01-01", "method": "文本提取", "verification": "待核验",
         "body": "第一条 旧版规定。\n\n第二条 旧版附则。\n"},
    ], history=["示例法（旧名）"])
    interp = write_doc(root, "司法解释", "示例规定", "最高人民法院", [
        {"date": "2026-01-01", "number": "法释〔2026〕1号",
         "body": "第一条 甲条。\n\n第二条 乙条。\n"},
    ])
    books = root / "collections" / "B001"
    books.mkdir(parents=True)
    (books / "book.json").write_text(json.dumps({
        "书名": "示例书目", "条目": [
            {"名称": "中华人民共和国示例法", "定位": "PDF 1",
             "路径": "corpus/法律/中华人民共和国示例法/versions/2020-01-01.md",
             "文献编号": law, "版本编号": f"{law}@2020-01-01"},
            {"名称": "未收录资料", "定位": "PDF 2", "路径": None},
        ],
    }, ensure_ascii=False))
    return law, interp


def law_file():
    return "corpus/法律/中华人民共和国示例法/versions/2020-01-01.md"


def write_snapshot(root, titles=("别的法",)):
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"schema_version": "0.1.0",
                          "corpora": [{"title_zh": title} for title in titles],
                          "historical_editions": []}, ensure_ascii=False).encode("utf-8")
    (data / "main_manifest.snapshot.json").write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.law, self.interp = write_fixture(self.root)
        self.db = self.root / ".cache" / "law.sqlite"
        self.stamp = {"built_at": "2026-01-01T00:00:00Z", "source_commit": "deadbeef"}

    def connect(self, path=None):
        db = sqlite3.connect(path or self.db)
        self.addCleanup(db.close)
        return db


class Build(Fixture):
    def test_metadata_units_and_fts(self):
        stats = build(self.root, self.db, **self.stamp)
        self.assertEqual((stats["docs"], stats["versions"], stats["pool_versions"], stats["units"]),
                         (2, 3, 2, 4))
        self.assertEqual((stats["sliced"], stats["reused"], stats["duplicates"]), (2, 0, 0))
        db = self.connect()
        docs = db.execute("SELECT doc_id, title, first_title, history_names, category, "
                          "category_rank, authority, same_name_sep FROM docs ORDER BY doc_id").fetchall()
        self.assertEqual(docs[0][0], self.law)
        self.assertEqual(json.loads(docs[0][3]), ["示例法（旧名）"])
        self.assertEqual((docs[0][4], docs[0][5], docs[0][7]), ("法律", 1, 0))
        versions = {row[0]: row for row in db.execute(
            "SELECT version_id, effective_date, document_number, source_url, method, "
            "verification, retrieved_at, source_file_sha256, source_file, blob_sha256, "
            "bytes, lines, in_pool, has_body, structure, unit_count FROM versions")}
        current = versions[f"{self.law}@2020-01-01"]
        self.assertEqual(current[1], "2020-01-01")
        self.assertEqual(current[2], "主席令第1号")
        self.assertEqual((current[12], current[13], current[14], current[15]), (1, 1, "article", 2))
        self.assertIsNone(current[7])
        self.assertEqual(current[9], hashlib.sha256((self.root / current[8]).read_bytes()).hexdigest())
        old = versions[f"{self.law}@2019-01-01"]
        self.assertEqual((old[1], old[12], old[13], old[14], old[15]),
                         (None, 0, 0, "unindexed", 0))
        units = db.execute(
            "SELECT unit_id, version_id, doc_id, title, kind, label, article_number, "
            "sub_article, occurrence, line_start, line_end, chars, text_sha256, body_sha256, body "
            "FROM units ORDER BY rowid_id").fetchall()
        self.assertEqual([u[0] for u in units], [
            f"{self.law}@2020-01-01#art:1", f"{self.law}@2020-01-01#art:2",
            f"{self.interp}@2026-01-01#art:1", f"{self.interp}@2026-01-01#art:2"])
        first = units[0]
        self.assertEqual((first[4], first[5], first[6], first[7], first[8]), ("article", "第一条", 1, None, 1))
        self.assertEqual(first[14], "第一条 诉讼时效期间为三年。")
        self.assertEqual(first[12], hashlib.sha256(first[14].encode()).hexdigest())
        self.assertEqual(first[13], hashlib.sha256("诉讼时效期间为三年。".encode()).hexdigest())
        self.assertEqual(first[11], len(first[14]))
        hits = db.execute("SELECT rowid FROM units_fts WHERE units_fts MATCH ?",
                          ('"诉讼时效"',)).fetchall()
        self.assertEqual(hits, [(1,)])
        aliases = db.execute("SELECT alias_key, raw_alias, doc_id, source FROM aliases ORDER BY source, alias_key").fetchall()
        self.assertEqual(aliases, [
            ("示例法（旧名）", "示例法（旧名）", self.law, "history_name"),
            ("示例法", "示例法", self.law, "prefix_strip"),
        ])
        books = db.execute("SELECT book_id, book_title, entry_name, location, doc_id, version_id, "
                           "source_file FROM books ORDER BY rowid").fetchall()
        self.assertEqual(books[0], ("B001", "示例书目", "中华人民共和国示例法", "PDF 1", self.law,
                                    f"{self.law}@2020-01-01", law_file()))
        self.assertEqual(books[1][4:], (None, None, None))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM edges").fetchone()[0], 0)
        meta = dict(db.execute("SELECT key, value FROM build_meta"))
        self.assertEqual((meta["schema_version"], meta["slicer_version"], meta["mode"]),
                         (index_db.SCHEMA_VERSION, index_db.SLICER_VERSION, "pool"))
        self.assertEqual((meta["source_commit"], meta["built_at"]), ("deadbeef", "2026-01-01T00:00:00Z"))
        self.assertEqual((meta["docs"], meta["versions"], meta["pool_versions"], meta["units"]),
                         ("2", "3", "2", "4"))
        self.assertEqual(len(meta["corpus_digest"]), 64)
        self.assertEqual(len(meta["logical_digest"]), 64)
        self.assertEqual(meta["logical_digest"], index_db.logical_digest(db))

    def test_all_versions_option(self):
        stats = build(self.root, self.db, all_versions=True, **self.stamp)
        self.assertEqual((stats["pool_versions"], stats["units"]), (2, 6))
        db = self.connect()
        self.assertEqual(db.execute("SELECT COUNT(*) FROM units WHERE version_id=?",
                                    (f"{self.law}@2019-01-01",)).fetchone()[0], 2)
        self.assertEqual(db.execute("SELECT has_body, structure FROM versions WHERE version_id=?",
                                    (f"{self.law}@2019-01-01",)).fetchone(), (1, "article"))
        self.assertEqual(dict(db.execute("SELECT key, value FROM build_meta"))["mode"], "all")

    def test_layers_in_db(self):
        write_doc(self.root, "司法解释", "关于修改《示例规定》的决定", "最高人民法院", [
            {"date": "2026-02-01", "body": "第一条 将第一条修改为：甲。\n\n第二条 将第二条修改为：乙。\n"},
        ])
        write_doc(self.root, "规范性文件", "示例通知", "国务院办公厅", [
            {"date": "2026-02-01", "body": "一、甲。\n\n二、乙。\n\n第三章 其他\n\n一、丙。\n"},
        ])
        write_doc(self.root, "规范性文件", "示例公告", "国务院办公厅", [
            {"date": "2026-02-01", "body": "前文甲。\n\n后文乙。\n"},
        ])
        build(self.root, self.db, **self.stamp)
        db = self.connect()
        structures = dict(db.execute(
            "SELECT version_id, structure FROM versions WHERE version_date='2026-02-01'").fetchall())
        self.assertEqual(sorted(structures.values()), ["article", "enumerated", "unnumbered"])
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM units WHERE unit_id LIKE '%#enum:1#2'").fetchone()[0], 1)
        self.assertEqual(db.execute(
            "SELECT COUNT(*) FROM units WHERE occurrence > 1").fetchone()[0], 1)

    def test_rebuild_is_byte_identical(self):
        db2 = self.root / "other.sqlite"
        build(self.root, self.db, cache=False, **self.stamp)
        build(self.root, db2, cache=False, **self.stamp)
        self.assertEqual(self.db.read_bytes(), db2.read_bytes())

    def test_incremental_equals_fresh(self):
        build(self.root, self.db, cache=False, **self.stamp)
        path = self.root / law_file()
        path.write_text(path.read_text() + "\n第三条 新增条文。\n")
        stats = build(self.root, self.db, **self.stamp)
        self.assertEqual((stats["reused"], stats["sliced"], stats["units"]), (1, 1, 5))
        fresh = self.root / "fresh.sqlite"
        build(self.root, fresh, cache=False, **self.stamp)
        self.assertEqual(self.db.read_bytes(), fresh.read_bytes())

    def test_check_flag(self):
        build(self.root, self.db, **self.stamp)
        with contextlib.chdir(self.root), \
                patch("sys.argv", ["index_db.py", "--db", str(self.db), "--check"]):
            index_db.main()
        path = self.root / law_file()
        path.write_text(path.read_text() + "\n第三条 新增条文。\n")
        with contextlib.chdir(self.root), \
                patch("sys.argv", ["index_db.py", "--db", str(self.db), "--check"]), \
                self.assertRaises(ValueError):
            index_db.main()


class Release(Fixture):
    def setUp(self):
        super().setUp()
        self.snap_sha = write_snapshot(self.root)
        self.pilot_version = f"{self.interp}@2026-01-01"
        self.snapshot = patch.object(ai, "SNAPSHOT", Path("data/main_manifest.snapshot.json"))
        self.snapshot_sha = patch.object(ai, "SNAPSHOT_SHA256", self.snap_sha)
        self.pilot = patch.object(ai, "PILOT_VERSION", self.pilot_version)
        for active in (self.snapshot, self.snapshot_sha, self.pilot):
            active.start()
            self.addCleanup(active.stop)

    def release(self, out, db=None):
        return build(self.root, db or self.db, release_dir=out, **self.stamp)

    def test_release_artifacts_and_integrity(self):
        out = self.root / "out"
        self.release(out)
        integrity = json.loads((out / "integrity.json").read_text())
        self.assertEqual(integrity["source_commit"], "deadbeef")
        self.assertEqual(integrity["sqlite"]["pool_versions"], 2)
        self.assertEqual(integrity["sqlite"]["units"], 4)
        self.assertEqual(integrity["pilot"]["version_id"], self.pilot_version)
        self.assertEqual(integrity["snapshot"]["sha256"], self.snap_sha)
        for name, artifact in integrity["artifacts"].items():
            data = (out / name).read_bytes()
            self.assertEqual(artifact["bytes"], len(data))
            self.assertEqual(artifact["sha256"], hashlib.sha256(data).hexdigest())
        gz = (out / "law.sqlite.gz").read_bytes()
        self.assertEqual(gz[4:8], b"\0\0\0\0")
        self.assertEqual(gzip.decompress(gz), self.db.read_bytes())
        lock_gz = (out / "version_lock.jsonl.gz").read_bytes()
        self.assertEqual(lock_gz[4:8], b"\0\0\0\0")
        rows = [json.loads(line) for line in gzip.decompress(lock_gz).decode().splitlines()]
        self.assertEqual([r["version_id"] for r in rows],
                         sorted([f"{self.law}@2020-01-01", self.pilot_version]))
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["unit_count"] for r in rows], [2, 2])
        self.assertEqual((rows[0]["layer"], rows[0]["tier"]), ("article", "detail"))
        self.assertNotIn("event_count", rows[0])
        self.assertEqual(rows[0]["source_sha256"],
                         hashlib.sha256((self.root / rows[0]["source_file"]).read_bytes()).hexdigest())
        tar_bytes = (out / "pilot_drop.tar.gz").read_bytes()
        self.assertEqual(tar_bytes[4:8], b"\0\0\0\0")
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tar:
            names = sorted(tar.getnames())
            self.assertEqual(names, sorted([
                f"corpus/{ai.PILOT_ID}/第001条.md", f"corpus/{ai.PILOT_ID}/第002条.md",
                "manifest.fragment.json", "id_map.json"]))
            fragment = json.loads(tar.extractfile("manifest.fragment.json").read())
            entry = fragment["corpora"][0]
            self.assertEqual(entry["id"], ai.PILOT_ID)
            self.assertEqual(entry["document_number"], "法释〔2026〕1号")
            self.assertEqual(entry["files_sha256"]["第001条.md"],
                             hashlib.sha256(tar.extractfile(
                                 f"corpus/{ai.PILOT_ID}/第001条.md").read()).hexdigest())
            self.assertEqual(entry["sha256"], ai.directory_digest(entry["files_sha256"]))
            id_map = json.loads(tar.extractfile("id_map.json").read())
            self.assertEqual(id_map["entries"][0]["source_version_id"], self.pilot_version)

    def test_release_is_deterministic(self):
        out1, out2 = self.root / "out1", self.root / "out2"
        build(self.root, self.root / "a.sqlite", release_dir=out1, cache=False, **self.stamp)
        build(self.root, self.root / "b.sqlite", release_dir=out2, cache=False, **self.stamp)
        for name in ("law.sqlite.gz", "version_lock.jsonl.gz", "pilot_drop.tar.gz", "integrity.json"):
            self.assertEqual((out1 / name).read_bytes(), (out2 / name).read_bytes(), name)

    def test_all_mode_refuses_release(self):
        with self.assertRaises(ValueError):
            build(self.root, self.root / "all.sqlite", all_versions=True,
                  release_dir=self.root / "out", **self.stamp)

    def test_snapshot_digest_guarded(self):
        with patch.object(ai, "SNAPSHOT_SHA256", "0" * 64), self.assertRaises(ValueError):
            self.release(self.root / "out")


class LocateRows(Fixture):
    def test_load_rows_from_sqlite(self):
        build(self.root, self.db, **self.stamp)
        rows = locate.load_rows(self.db)
        self.assertEqual(len(rows), 2)
        row = next(r for r in rows if r["version_id"] == f"{self.law}@2020-01-01")
        self.assertEqual((row["title"], row["category"], row["authority"], row["version"]),
                         ("中华人民共和国示例法", "法律", "全国人民代表大会", "2020-01-01"))
        self.assertEqual((row["method"], row["verification"], row["layer"]), ("官方原文", "机器校验", "article"))
        self.assertEqual(row["source"], "https://example.gov.cn/x")
        self.assertEqual(row["source_sha256"],
                         hashlib.sha256((self.root / row["source_file"]).read_bytes()).hexdigest())
        self.assertEqual([u["label"] for u in row["units"]], ["第一条", "第二条"])
        unit = locate.unit_by_number(row, 1)
        self.assertEqual((unit["label"], unit["number"], unit["chars"]), ("第一条", 1, 14))
        self.assertEqual(unit["text_sha256"],
                         hashlib.sha256("第一条 诉讼时效期间为三年。".encode()).hexdigest())

if __name__ == "__main__":
    unittest.main()
