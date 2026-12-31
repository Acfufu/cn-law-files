"""Build `.cache/law.sqlite` (schema v3) and the #1923 Release artifacts.

Determinism contract:
- fixed insertion order, one transaction, `journal_mode=OFF` on a scratch file
  that is atomically renamed into place;
- `build_meta.built_at` comes from `SOURCE_DATE_EPOCH` or the HEAD commit time
  (never wall-clock), so two builds of one checkout produce byte-identical files
  on the same SQLite version;
- every gzip member uses `mtime=0`, tar members use fixed metadata;
- incremental builds reuse slices of unchanged files from the previous DB by
  copying the exact rows, so an incremental rebuild equals a fresh build.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import time

import article_index as ai
from article_index import require
from versions import CODES, fields, read_version, title_key

DB_PATH = Path(".cache/law.sqlite")
SCHEMA_VERSION = "3"
SLICER_VERSION = "3"
GZIP_LEVEL = 6
CATEGORY_RANK = {name: rank for rank, name in enumerate(CODES)}
TIER_DETAIL = ("宪法", "法律", "行政法规", "监察法规", "司法解释", "规范性文件", "地方性法规")

SCHEMA = """
CREATE TABLE docs (
  doc_id        TEXT PRIMARY KEY,
  title         TEXT NOT NULL,
  first_title   TEXT NOT NULL,
  history_names TEXT NOT NULL,
  category      TEXT NOT NULL,
  category_rank INTEGER NOT NULL,
  authority     TEXT NOT NULL,
  same_name_sep INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE versions (
  version_id          TEXT PRIMARY KEY,
  doc_id              TEXT NOT NULL REFERENCES docs(doc_id),
  title               TEXT NOT NULL,
  version_date        TEXT NOT NULL,
  date_basis          TEXT NOT NULL,
  effective_date      TEXT,
  document_number     TEXT,
  source_url          TEXT NOT NULL,
  method              TEXT NOT NULL,
  verification        TEXT NOT NULL,
  retrieved_at        TEXT,
  source_file_sha256  TEXT,
  source_file         TEXT NOT NULL,
  blob_sha256         TEXT NOT NULL,
  bytes               INTEGER NOT NULL,
  lines               INTEGER NOT NULL,
  in_pool             INTEGER NOT NULL,
  has_body            INTEGER NOT NULL,
  structure           TEXT NOT NULL,
  unit_count          INTEGER NOT NULL DEFAULT 0,
  event_count         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_versions_doc ON versions(doc_id);

CREATE TABLE units (
  rowid_id       INTEGER PRIMARY KEY,
  unit_id        TEXT UNIQUE NOT NULL,
  version_id     TEXT NOT NULL REFERENCES versions(version_id),
  doc_id         TEXT NOT NULL,
  title          TEXT NOT NULL,
  kind           TEXT NOT NULL,
  label          TEXT,
  article_number INTEGER,
  sub_article    INTEGER,
  occurrence     INTEGER NOT NULL DEFAULT 1,
  line_start     INTEGER NOT NULL,
  line_end       INTEGER NOT NULL,
  chars          INTEGER NOT NULL,
  text_sha256    TEXT NOT NULL,
  body_sha256    TEXT NOT NULL,
  body           TEXT NOT NULL
);
CREATE INDEX idx_units_version ON units(version_id);
CREATE INDEX idx_units_doc ON units(doc_id);

CREATE VIRTUAL TABLE units_fts USING fts5(
  title, label, body,
  content='units', content_rowid='rowid_id',
  tokenize='trigram'
);

CREATE TABLE aliases (
  alias_key  TEXT NOT NULL,
  raw_alias  TEXT NOT NULL,
  doc_id     TEXT NOT NULL REFERENCES docs(doc_id),
  source     TEXT NOT NULL,
  PRIMARY KEY (alias_key, doc_id)
);

CREATE TABLE books (
  book_id    TEXT NOT NULL,
  book_title TEXT NOT NULL,
  entry_name TEXT NOT NULL,
  location   TEXT NOT NULL,
  doc_id     TEXT,
  version_id TEXT,
  source_file TEXT
);
CREATE INDEX idx_books_doc ON books(doc_id);

CREATE TABLE edges (
  edge_id         INTEGER PRIMARY KEY,
  src_unit_id     TEXT NOT NULL,
  src_version_id  TEXT NOT NULL,
  rel_type        TEXT NOT NULL,
  dst_kind        TEXT NOT NULL,
  dst_id          TEXT NOT NULL,
  dst_article     INTEGER,
  dst_sub_article INTEGER,
  evidence_quote  TEXT NOT NULL,
  extractor       TEXT NOT NULL,
  tier            TEXT NOT NULL,
  confidence      REAL
);

CREATE TABLE build_meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""

UNITS_COLUMNS = ("rowid_id, unit_id, version_id, doc_id, title, kind, label, "
                 "article_number, sub_article, occurrence, line_start, line_end, "
                 "chars, text_sha256, body_sha256, body")
UNITS_INSERT = f"INSERT INTO units({UNITS_COLUMNS}) VALUES ({', '.join('?' * 16)})"
UNIT_BATCH = 2000
LOGICAL_ORDER = (
    ("docs",
     "SELECT doc_id, title, first_title, history_names, category, category_rank, authority, "
     "same_name_sep FROM docs ORDER BY doc_id"),
    ("versions",
     "SELECT version_id, doc_id, title, version_date, date_basis, effective_date, document_number, "
     "source_url, method, verification, retrieved_at, source_file_sha256, source_file, blob_sha256, "
     "bytes, lines, in_pool, has_body, structure, unit_count, event_count FROM versions "
     "ORDER BY version_id"),
    ("units",
     "SELECT unit_id, version_id, doc_id, title, kind, label, article_number, sub_article, "
     "occurrence, line_start, line_end, chars, text_sha256, body_sha256, body FROM units "
     "ORDER BY rowid_id"),
    ("aliases",
     "SELECT alias_key, raw_alias, doc_id, source FROM aliases ORDER BY alias_key, doc_id"),
    ("books",
     "SELECT book_id, book_title, entry_name, location, doc_id, version_id, source_file "
     "FROM books ORDER BY book_id, rowid"),
    ("edges",
     "SELECT edge_id, src_unit_id, src_version_id, rel_type, dst_kind, dst_id, dst_article, "
     "dst_sub_article, evidence_quote, extractor, tier, confidence FROM edges ORDER BY edge_id"),
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as reader:
        for chunk in iter(lambda: reader.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stamp(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def git_output(root, *args):
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    except OSError:
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def logical_digest(conn):
    """Primary-key ordered logical dump hash; stable across SQLite/Python versions."""
    digest = hashlib.sha256()
    for name, query in LOGICAL_ORDER:
        digest.update(f"table:{name}\n".encode("utf-8"))
        for row in conn.execute(query):
            digest.update(json.dumps(list(row), ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()


def resolve_source_commit(root=Path(".")):
    return git_output(root, "rev-parse", "HEAD") or os.environ.get("GITHUB_SHA", "")


def resolve_built_at(root=Path(".")):
    epoch = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if epoch.isdigit():
        return stamp(int(epoch))
    committed = git_output(root, "log", "-1", "--format=%ct")
    if committed.isdigit():
        return stamp(int(committed))
    return stamp(int(time.time()))


def discover(root=Path(".")):
    root = Path(root)
    docs = {}
    for path in sorted((root / "corpus").rglob("metadata.yaml")):
        meta = fields(path.read_text())
        doc_id = meta["文献编号"]
        require(doc_id not in docs, f"重复文献 {doc_id}")
        docs[doc_id] = {
            "doc_id": doc_id,
            "title": meta["名称"],
            "first_title": meta["首次正式名称"],
            "history_names": list(meta["历史名称"]),
            "category": meta["类别"],
            "category_rank": CATEGORY_RANK[meta["类别"]],
            "authority": meta["制定机关"],
            "same_name_sep": int(meta.get("同名区分", False)),
        }
    versions, seen = [], set()
    for path in sorted((root / "corpus").rglob("versions/*.md")):
        meta, _ = read_version(path)
        require(meta["文献编号"] in docs, f"缺少文献级元数据 {path}")
        require(meta["版本编号"] not in seen, f"重复版本 {path}")
        seen.add(meta["版本编号"])
        versions.append((path.relative_to(root).as_posix(), meta))
    versions.sort(key=lambda item: item[1]["版本编号"])
    return docs, versions


def alias_rows(docs, root=Path(".")):
    rows = {}

    def add(raw, doc_id, source):
        key = title_key(raw)
        if key:
            rows.setdefault((key, doc_id), (key, raw, doc_id, source))

    curated = Path(root) / "registry" / "aliases.jsonl"
    if curated.is_file():
        for line in curated.read_text().splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            require(item["doc_id"] in docs, f"别名指向不存在文献 {item['doc_id']}")
            add(item["alias"], item["doc_id"], "curated")
    for doc_id in sorted(docs):
        doc = docs[doc_id]
        for name in doc["history_names"]:
            add(name, doc_id, "history_name")
        for name in [doc["title"], *doc["history_names"]]:
            if name.startswith("中华人民共和国") and len(name) > len("中华人民共和国"):
                add(name[len("中华人民共和国"):], doc_id, "prefix_strip")
    return [rows[key] for key in sorted(rows)]


def book_rows(root=Path(".")):
    rows = []
    for path in sorted((Path(root) / "collections").glob("*/book.json")):
        book = json.loads(path.read_text())
        book_id = path.parent.name
        for entry in book["条目"]:
            rows.append((book_id, book["书名"], entry["名称"], entry.get("定位") or "",
                         entry.get("文献编号") or None, entry.get("版本编号") or None,
                         entry.get("路径") or None))
    return rows


def open_cache(db_path):
    """Previous DB for slice reuse, or None when unusable."""
    if not Path(db_path).is_file():
        return None
    try:
        old = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        meta = dict(old.execute("SELECT key, value FROM build_meta"))
        if meta.get("schema_version") != SCHEMA_VERSION or meta.get("slicer_version") != SLICER_VERSION:
            old.close()
            return None
        old.execute("SELECT body_sha256 FROM units LIMIT 1").fetchall()
        return old
    except sqlite3.Error:
        return None


def slice_rows(version_id, doc_id, title, text, lines):
    layer, units = ai.slice_units(text)
    seen, rows = {}, []
    for unit in units:
        body = "\n".join(lines[unit["line_start"] - 1:unit["line_end"]])
        require(sha256(body.encode("utf-8")) == unit["text_sha256"],
                f"切条摘要不一致 {version_id} {unit.get('label') or ''}")
        is_article = unit["kind"] == "article"
        key = (unit.get("number"), unit.get("sub")) if is_article else (unit["kind"], unit.get("number"))
        seen[key] = seen.get(key, 0) + 1
        rows.append((ai.unit_id(version_id, unit, seen[key]), doc_id, title, unit["kind"],
                     unit.get("label"),
                     unit.get("number") if is_article else None,
                     unit.get("sub") if is_article else None,
                     seen[key], unit["line_start"], unit["line_end"], unit["chars"],
                     unit["text_sha256"], ai.body_sha256(unit, lines), body))
    return layer, rows


def cached_rows(old, version_id, doc_id, title, source_file, blob_sha256, in_pool):
    if old is None:
        return None
    row = old.execute(
        "SELECT title, source_file, blob_sha256, in_pool, has_body, structure, unit_count "
        "FROM versions WHERE version_id=?", (version_id,)).fetchone()
    if not row or row[0] != title or row[1] != source_file or row[2] != blob_sha256 \
            or row[3] != in_pool or row[4] != 1:
        return None
    structure, unit_count = row[5], row[6]
    units = old.execute(
        "SELECT unit_id, doc_id, title, kind, label, article_number, sub_article, occurrence, "
        "line_start, line_end, chars, text_sha256, body_sha256, body FROM units "
        "WHERE version_id=? ORDER BY rowid_id", (version_id,)).fetchall()
    if len(units) != unit_count:
        return None
    return structure, units


def tar_gz(members, path):
    with open(path, "wb") as writer:
        with gzip.GzipFile(filename="", mode="wb", fileobj=writer, compresslevel=GZIP_LEVEL, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
                for name in sorted(members):
                    data = members[name]
                    info = tarfile.TarInfo(name)
                    info.size, info.mtime, info.mode = len(data), 0, 0o644
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    tar.addfile(info, io.BytesIO(data))


def build(root=Path("."), db_path=None, all_versions=False, release_dir=None,
          built_at=None, source_commit=None, cache=True):
    root = Path(root)
    db_path = Path(db_path or DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if source_commit is None:
        source_commit = resolve_source_commit(root)
    if built_at is None:
        built_at = resolve_built_at(root)
    docs, version_items = discover(root)
    old = open_cache(db_path) if cache else None
    tmp = db_path.with_name(db_path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    stats = {"docs": len(docs), "versions": len(version_items), "pool_versions": 0,
             "units": 0, "duplicates": 0, "reused": 0, "sliced": 0,
             "source_commit": source_commit, "built_at": built_at}
    digest = hashlib.sha256()
    try:
        conn = sqlite3.connect(tmp)
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.executescript(SCHEMA)
        conn.execute("BEGIN")
        conn.executemany(
            "INSERT INTO docs(doc_id, title, first_title, history_names, category, "
            "category_rank, authority, same_name_sep) VALUES (?,?,?,?,?,?,?,?)",
            [(doc["doc_id"], doc["title"], doc["first_title"],
              json.dumps(doc["history_names"], ensure_ascii=False, separators=(",", ":")),
              doc["category"], doc["category_rank"], doc["authority"], doc["same_name_sep"])
             for doc in (docs[key] for key in sorted(docs))])
        conn.executemany(
            "INSERT INTO aliases(alias_key, raw_alias, doc_id, source) VALUES (?,?,?,?)",
            alias_rows(docs, root))
        conn.executemany(
            "INSERT INTO books(book_id, book_title, entry_name, location, doc_id, version_id, "
            "source_file) VALUES (?,?,?,?,?,?,?)", book_rows(root))
        next_rowid, batch = 1, []
        for source_file, meta in version_items:
            version_id = meta["版本编号"]
            doc_id = meta["文献编号"]
            title = meta["名称"]
            raw = (root / source_file).read_bytes()
            blob = sha256(raw)
            text = raw.decode("utf-8")
            lines = text.split("\n")
            pool = ai.in_pool(meta)
            want_units = pool or all_versions
            digest.update(f"{version_id}\t{blob}\n".encode("utf-8"))
            if pool:
                stats["pool_versions"] += 1
            if want_units:
                cached = cached_rows(old, version_id, doc_id, title, source_file, blob, int(pool))
                if cached is not None:
                    structure, rows = cached
                    stats["reused"] += 1
                else:
                    structure, rows = slice_rows(version_id, doc_id, title, text, lines)
                    stats["sliced"] += 1
                has_body, unit_count = 1, len(rows)
                stats["units"] += len(rows)
                stats["duplicates"] += sum(1 for row in rows if row[7] > 1)
                for row in rows:
                    batch.append((next_rowid, row[0], version_id, *row[1:]))
                    next_rowid += 1
                if len(batch) >= UNIT_BATCH:
                    conn.executemany(UNITS_INSERT, batch)
                    batch = []
            else:
                structure, has_body, unit_count = "unindexed", 0, 0
            event_count = len(meta.get("立法事件") or [])
            conn.execute(
                "INSERT INTO versions(version_id, doc_id, title, version_date, date_basis, "
                "effective_date, document_number, source_url, method, verification, retrieved_at, "
                "source_file_sha256, source_file, blob_sha256, bytes, lines, in_pool, has_body, "
                "structure, unit_count, event_count) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (version_id, doc_id, title, meta["版本"], meta["日期依据"],
                 meta.get("施行日期") or None, meta.get("文号") or None, meta["来源"],
                 meta["获取方式"], meta["校对状态"], meta.get("获取日期") or None,
                 meta.get("来源文件摘要") or None, source_file, blob, len(raw),
                 len(text.splitlines()), int(pool), has_body, structure, unit_count, event_count))
        if batch:
            conn.executemany(UNITS_INSERT, batch)
        corpus_digest = digest.hexdigest()
        # FTS5 'rebuild' 的物理页布局依赖重建历史（同内容二次重建字节不同），显式按序插入才能保证
        # 增量复用与从零重建逐字节一致。
        conn.execute(
            "INSERT INTO units_fts(rowid, title, label, body) "
            "SELECT rowid_id, title, label, body FROM units ORDER BY rowid_id")
        logical = logical_digest(conn)
        meta_rows = {
            "schema_version": SCHEMA_VERSION,
            "slicer_version": SLICER_VERSION,
            "mode": "all" if all_versions else "pool",
            "source_commit": source_commit,
            "built_at": built_at,
            "corpus_digest": corpus_digest,
            "docs": str(stats["docs"]),
            "versions": str(stats["versions"]),
            "pool_versions": str(stats["pool_versions"]),
            "units": str(stats["units"]),
            "duplicate_units": str(stats["duplicates"]),
            "logical_digest": logical,
        }
        conn.executemany("INSERT INTO build_meta(key, value) VALUES (?,?)",
                         sorted(meta_rows.items()))
        conn.commit()
        conn.close()
    finally:
        if old is not None:
            old.close()
    os.replace(tmp, db_path)
    stats["corpus_digest"] = corpus_digest
    stats["logical_digest"] = logical
    stats["db"] = str(db_path)
    if release_dir:
        stats["integrity"] = write_release(db_path, release_dir, root, source_commit, built_at)
    return stats


def gzip_copy(src, dst):
    with open(src, "rb") as reader, open(dst, "wb") as writer:
        with gzip.GzipFile(filename="", mode="wb", fileobj=writer,
                           compresslevel=GZIP_LEVEL, mtime=0) as gz:
            shutil.copyfileobj(reader, gz, 1024 * 1024)


def write_version_lock(db, path):
    query = (
        "SELECT v.version_id, v.doc_id, v.title, d.category, d.authority, v.version_date, "
        "v.document_number, v.source_url, v.method, v.verification, v.source_file, "
        "v.blob_sha256, v.structure, v.bytes, v.lines, v.unit_count, v.event_count "
        "FROM versions v JOIN docs d ON d.doc_id = v.doc_id "
        "WHERE v.in_pool = 1 ORDER BY v.version_id")
    count = 0
    with open(path, "wb") as writer:
        with gzip.GzipFile(filename="", mode="wb", fileobj=writer,
                           compresslevel=GZIP_LEVEL, mtime=0) as gz:
            for row in db.execute(query):
                record = {
                    "version_id": row[0], "doc_id": row[1], "title": row[2],
                    "category": row[3], "authority": row[4], "version": row[5],
                    "document_number": row[6], "source": row[7], "method": row[8],
                    "verification": row[9], "source_file": row[10], "source_sha256": row[11],
                    "layer": row[12], "bytes": row[13], "lines": row[14],
                    "unit_count": row[15],
                    "tier": "detail" if row[3] in TIER_DETAIL else "lock",
                }
                if row[16]:
                    record["event_count"] = row[16]
                gz.write((json.dumps(record, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")) + "\n").encode("utf-8"))
                count += 1
    require(count > 0, "官方池为空，无法写 version_lock")
    return count


def pilot_row(db):
    record = db.execute(
        "SELECT version_id, doc_id, title, document_number, source_url AS source, "
        "verification, source_file, blob_sha256 AS source_sha256, structure AS layer, "
        "unit_count FROM versions WHERE version_id=?", (ai.PILOT_VERSION,)).fetchone()
    require(record is not None, f"试点版本不在库中：{ai.PILOT_VERSION}")
    keys = ("version_id", "doc_id", "title", "document_number", "source", "verification",
            "source_file", "source_sha256", "layer", "unit_count")
    row = dict(zip(keys, record))
    require(row["layer"] == "article", f"试点版本不是条号层：{row['layer']}")
    units = []
    for kind, label, number, sub, occurrence, start, end, chars, text_sha, body_sha \
            in db.execute(
                "SELECT kind, label, article_number, sub_article, occurrence, line_start, "
                "line_end, chars, text_sha256, body_sha256 FROM units "
                "WHERE version_id=? ORDER BY rowid_id", (ai.PILOT_VERSION,)):
        unit = {"kind": kind, "label": label, "occurrence": occurrence,
                "line_start": start, "line_end": end, "chars": chars,
                "text_sha256": text_sha, "body_sha256": body_sha}
        if number is not None:
            unit["number"] = number
        if sub is not None:
            unit["sub"] = sub
        units.append(unit)
    require(len(units) == row["unit_count"], f"试点单元数不符 {len(units)}")
    row["units"] = units
    return row


def write_pilot_drop(db, root, snapshot, path):
    row = pilot_row(db)
    titles = {corpus["title_zh"] for corpus in snapshot["corpora"]}
    require(row["title"] not in titles
            and title_key(row["title"]) not in {title_key(t) for t in titles},
            "试点题名已在主仓 manifest")
    files = ai.drop_files(row, root=root)
    entry = ai.manifest_entry(row, files)
    members = {f"corpus/{ai.PILOT_ID}/{name}": text.encode("utf-8") for name, text in files.items()}
    members["manifest.fragment.json"] = ai.pretty(
        {"schema_version": snapshot["schema_version"], "corpora": [entry]}).encode("utf-8")
    members["id_map.json"] = ai.pretty({
        "schema_version": 1,
        "entries": [{
            "id": ai.PILOT_ID,
            "status": "new",
            "source_doc_id": row["doc_id"],
            "source_version_id": row["version_id"],
            "title_zh": row["title"],
            "document_number": row["document_number"],
            "source_file": row["source_file"],
            "source_sha256": row["source_sha256"],
            "local_file": entry["local_file"],
            "format": entry["format"],
            "verification": row["verification"],
        }],
    }).encode("utf-8")
    tar_gz(members, path)
    return {"id": ai.PILOT_ID, "version_id": row["version_id"], "files": len(files),
            "bytes": entry["bytes"], "lines": entry["lines"], "sha256": entry["sha256"]}


def write_release(db_path, out_dir, root=Path("."), commit="", built_at=""):
    db_path, out, root = Path(db_path), Path(out_dir), Path(root)
    out.mkdir(parents=True, exist_ok=True)
    snapshot_bytes = (root / ai.SNAPSHOT).read_bytes()
    require(sha256(snapshot_bytes) == ai.SNAPSHOT_SHA256,
            f"{ai.SNAPSHOT} 摘要与脚本常量不符，刷新快照时一并更新")
    snapshot = json.loads(snapshot_bytes)
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        meta = dict(db.execute("SELECT key, value FROM build_meta"))
        require(meta.get("mode") == "pool", "--all 构建仅限本机，不得产出发布资产")
        gzip_copy(db_path, out / "law.sqlite.gz")
        lock_count = write_version_lock(db, out / "version_lock.jsonl.gz")
        pilot = write_pilot_drop(db, root, snapshot, out / "pilot_drop.tar.gz")
    finally:
        db.close()
    artifacts = {}
    for name in ("law.sqlite.gz", "version_lock.jsonl.gz", "pilot_drop.tar.gz"):
        path = out / name
        artifacts[name] = {"bytes": path.stat().st_size, "sha256": file_sha256(path)}
    integrity = {
        "schema_version": 1,
        "tool": "scripts/index_db.py",
        "source_commit": commit or meta.get("source_commit", ""),
        "built_at": built_at or meta.get("built_at", ""),
        "snapshot": {
            "file": ai.SNAPSHOT.as_posix(),
            "sha256": ai.SNAPSHOT_SHA256,
            "commit": ai.SNAPSHOT_COMMIT,
            "date": ai.SNAPSHOT_DATE,
            "schema_version": snapshot["schema_version"],
            "corpora": len(snapshot["corpora"]),
            "historical_editions": len(snapshot.get("historical_editions", [])),
        },
        "sqlite": {
            "path": "law.sqlite",
            "schema_version": meta["schema_version"],
            "slicer_version": meta["slicer_version"],
            "mode": meta["mode"],
            "corpus_digest": meta["corpus_digest"],
            "docs": int(meta["docs"]),
            "versions": int(meta["versions"]),
            "pool_versions": int(meta["pool_versions"]),
            "version_lock_rows": lock_count,
            "units": int(meta["units"]),
            "duplicate_units": int(meta["duplicate_units"]),
            "logical_digest": meta.get("logical_digest", ""),
        },
        "pilot": pilot,
        "artifacts": artifacts,
    }
    (out / "integrity.json").write_text(ai.pretty(integrity))
    return integrity


def main():
    parser = argparse.ArgumentParser(description="构建 .cache/law.sqlite（schema v3）并按需产出 #1923 Release 资产")
    parser.add_argument("--db", default=DB_PATH.as_posix(), help="SQLite 路径（默认 .cache/law.sqlite）")
    parser.add_argument("--all", action="store_true", help="本机选项：全部版本切片入库（不产出发布资产）")
    parser.add_argument("--release-dir", help="同时写出 law.sqlite.gz / version_lock.jsonl.gz / pilot_drop.tar.gz / integrity.json")
    parser.add_argument("--check", action="store_true", help="以现有库的 mode/built_at 从零重建并逐字节比对（不覆盖）")
    parser.add_argument("--logical-digest", action="store_true", help="只输出现有库按主键逻辑导出的 SHA-256（跨环境比对）")
    args = parser.parse_args()
    if args.logical_digest:
        db_path = Path(args.db)
        require(db_path.is_file(), f"库不存在 {db_path}")
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            print(logical_digest(db))
        finally:
            db.close()
        return
    if args.check:
        require(not args.all and not args.release_dir, "--check 不接受 --all/--release-dir")
        db_path = Path(args.db)
        require(db_path.is_file(), f"库不存在 {db_path}")
        old = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        meta = dict(old.execute("SELECT key, value FROM build_meta"))
        old.close()
        with tempfile.TemporaryDirectory() as folder:
            fresh = Path(folder) / "law.sqlite"
            build(Path("."), fresh, all_versions=meta.get("mode") == "all",
                  built_at=meta.get("built_at"), source_commit=meta.get("source_commit", ""),
                  cache=False)
            require(fresh.read_bytes() == db_path.read_bytes(),
                    f"{db_path} 与全量重建不一致，请重新运行 python3 scripts/index_db.py")
        print(f"索引一致：{db_path}")
        return
    stats = build(Path("."), Path(args.db), all_versions=args.all, release_dir=args.release_dir)
    print(f"docs={stats['docs']} versions={stats['versions']} pool={stats['pool_versions']} "
          f"units={stats['units']} duplicates={stats['duplicates']} "
          f"reused={stats['reused']} sliced={stats['sliced']} -> {stats['db']}")
    if "integrity" in stats:
        print(f"release: {args.release_dir} commit={stats['source_commit']} built_at={stats['built_at']}")


if __name__ == "__main__":
    main()
