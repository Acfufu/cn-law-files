"""P1 定位检索：官方原文池的只读条级检索（SQLite FTS5 trigram，不判效力、不生成答案）。"""
import argparse
import json
from pathlib import Path
import sqlite3

from law.articles import parse_number as parse_number, unit_by_number as unit_by_number
from law.body import require
from law.locator import Locator, checked_text, position, read_units
import versions

INDEX = Path(".cache/law.sqlite")
UNITS_COLUMNS = ("version_id", "doc_id", "title", "category", "authority", "version",
                 "document_number", "source", "method", "verification", "source_file", "layer",
                 "label", "article_number", "sub_article", "line_start", "line_end",
                 "chars", "text_sha256", "body_offset")


def load_rows(path=INDEX):
    path = Path(path)
    if path.suffix == ".sqlite":
        return db_rows(path)
    return [json.loads(line) for line in path.read_text().splitlines()]


def db_rows(path):
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        units = {}
        for row in db.execute(
                "SELECT version_id, kind, label, article_number, sub_article, line_start, "
                "line_end, chars, text_sha256 FROM units ORDER BY rowid_id"):
            unit = {"kind": row[1], "label": row[2], "line_start": row[5], "line_end": row[6],
                    "chars": row[7], "text_sha256": row[8]}
            if row[3] is not None:
                unit["number"] = row[3]
            if row[4] is not None:
                unit["sub"] = row[4]
            units.setdefault(row[0], []).append(unit)
        rows = []
        for row in db.execute(
                "SELECT v.version_id, v.doc_id, v.title, d.category, d.authority, v.version_date, "
                "v.document_number, v.source_url, v.method, v.verification, v.source_file, "
                "v.blob_sha256, v.structure FROM versions v JOIN docs d ON d.doc_id = v.doc_id "
                "WHERE v.has_body = 1 ORDER BY v.version_id"):
            rows.append({
                "version_id": row[0], "doc_id": row[1], "title": row[2], "category": row[3],
                "authority": row[4], "version": row[5], "document_number": row[6],
                "source": row[7], "method": row[8], "verification": row[9],
                "source_file": row[10], "source_sha256": row[11], "layer": row[12],
                "units": units.get(row[0], []),
            })
        return rows
    finally:
        db.close()


def build_index(rows):
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE units(
        id INTEGER PRIMARY KEY, version_id TEXT, doc_id TEXT, title TEXT, category TEXT,
        authority TEXT, version TEXT, document_number TEXT, source TEXT, method TEXT,
        verification TEXT, source_file TEXT, layer TEXT, label TEXT, article_number INTEGER,
        sub_article INTEGER, line_start INTEGER, line_end INTEGER, chars INTEGER,
        text_sha256 TEXT, body_offset INTEGER, body TEXT)""")
    db.execute("CREATE VIRTUAL TABLE fts USING fts5(title, label, body, content='units', "
               "content_rowid='id', tokenize='trigram')")
    for row in rows:
        units, lines, offset = read_units(row)
        for unit in units:
            body = checked_text(unit, lines, row["version_id"])
            cur = db.execute(
                "INSERT INTO units(version_id, doc_id, title, category, authority, version, "
                "document_number, source, method, verification, source_file, layer, label, "
                "article_number, sub_article, line_start, line_end, chars, text_sha256, body_offset, body) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row["version_id"], row["doc_id"], row["title"], row["category"], row["authority"],
                 row["version"], row["document_number"], row["source"], row["method"],
                 row["verification"], row["source_file"], row["layer"], unit.get("label"),
                 unit.get("number"), unit.get("sub"), unit["line_start"], unit["line_end"],
                 unit["chars"], unit["text_sha256"], offset, body))
            db.execute("INSERT INTO fts(rowid, title, label, body) VALUES(?,?,?,?)",
                       (cur.lastrowid, row["title"], unit.get("label") or "", body))
    return db


def unit_row(db, rid):
    record = db.execute("SELECT " + ", ".join(UNITS_COLUMNS) + " FROM units WHERE id=?",
                        (rid,)).fetchone()
    require(record is not None, f"单元不存在 id={rid}")
    return dict(zip(UNITS_COLUMNS, record))


def search(db, keyword, limit=20):
    term = keyword.strip()
    require(term, "关键词为空")
    if len(term) >= 3:
        phrase = '"' + term.replace('"', '""') + '"'
        sql = "SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY rank LIMIT ?"
        params = (phrase, limit)
    else:
        like = "%" + term.replace("%", r"\%").replace("_", r"\_") + "%"
        sql = ("SELECT rowid FROM fts WHERE title LIKE ? ESCAPE '\\' OR label LIKE ? ESCAPE '\\' "
               "OR body LIKE ? ESCAPE '\\' LIMIT ?")
        params = (like, like, like, limit)
    results = []
    for (rid,) in db.execute(sql, params):
        item = unit_row(db, rid)
        item["range"] = position(item["line_start"], item["line_end"], item.pop("body_offset"))
        item["excerpt"] = db.execute("SELECT body FROM units WHERE id=?", (rid,)).fetchone()[0][:120]
        results.append(item)
    return results


def resolve(name, rows=None, lookup=True):
    """题名消歧：先用池内现名/历史版本名与文号精确匹配；未命中再走 versions.lookup 全库规则。

    `lookup=False` 只查池内，用于评测时避免重复扫描全库 metadata。
    """
    if rows is None:
        rows = load_rows()
    target = versions.title_key(name)
    candidates = {(row["doc_id"], row["authority"]) for row in rows
                  if versions.title_key(row["title"]) == target
                  or (row["document_number"] and row["document_number"] == name)}
    if candidates or not lookup:
        return sorted(candidates)
    candidates = {(doc_id, authority) for doc_id, authority, _ in versions.lookup(name)}
    return sorted(candidates)


def unit_body(row, unit):
    _, lines, _ = read_units(row)
    return checked_text(unit, lines, row["version_id"])


def lookup_alias(catalog, name):
    # The legacy CLI also accepts aliases registered only in metadata.yaml.
    if not catalog.candidates(name) and not name.startswith("CN-"):
        for key, _, _ in versions.lookup(name):
            if key in catalog.docs:
                catalog.titles[versions.title_key(name)].add(key)
    return catalog


def locate_article(rows, name, number=None, doc=None, version=None):
    return lookup_alias(Locator(rows), name).article(name, number, doc, version)


def versions_of(rows, name, doc=None):
    return lookup_alias(Locator(rows), name).versions(name, doc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_search = sub.add_parser("search", help="按关键词检索条级单元（≥3 字走 FTS5 trigram，否则子串匹配）")
    p_search.add_argument("keyword")
    p_search.add_argument("--limit", type=int, default=20)
    p_article = sub.add_parser("article", help="按题名定位条文（题名消歧复用 versions.lookup 规则）")
    p_article.add_argument("name")
    p_article.add_argument("number", nargs="?", help="条号，如 3、第三条、第三条之二；省略则列该版本条目录")
    p_article.add_argument("--doc", help="文献编号（题名对应多个文献时消歧）")
    p_article.add_argument("--version", help="版本日期 YYYY-MM-DD（默认取日期最晚的官方机器校验版）")
    p_versions = sub.add_parser("versions", help="列出题名对应的全部版本")
    p_versions.add_argument("name")
    p_versions.add_argument("--doc")
    args = parser.parse_args()
    if args.command == "search":
        db = build_index(load_rows())
        result = {"status": "ok", "query": args.keyword, "results": search(db, args.keyword, args.limit)}
    else:
        catalog = lookup_alias(Locator.open(Path(".")), args.name)
        if args.command == "article":
            result = catalog.article(args.name, args.number, args.doc, args.version)
        else:
            result = catalog.versions(args.name, args.doc)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "ok" else (1 if result["status"] == "not_found" else 2)


if __name__ == "__main__":
    raise SystemExit(main())