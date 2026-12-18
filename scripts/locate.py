"""P1 定位检索：官方原文池的只读条级检索（SQLite FTS5 trigram，不判效力、不生成答案）。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from article_index import cn_number
import versions

INDEX = Path(".cache/law.sqlite")
UNITS_COLUMNS = ("version_id", "doc_id", "title", "category", "authority", "version",
                 "document_number", "source", "method", "verification", "source_file", "layer",
                 "label", "article_number", "sub_article", "line_start", "line_end",
                 "chars", "text_sha256")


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


def require(ok, message):
    if not ok:
        raise ValueError(str(message))


def build_index(rows):
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE units(
        id INTEGER PRIMARY KEY, version_id TEXT, doc_id TEXT, title TEXT, category TEXT,
        authority TEXT, version TEXT, document_number TEXT, source TEXT, method TEXT,
        verification TEXT, source_file TEXT, layer TEXT, label TEXT, article_number INTEGER,
        sub_article INTEGER, line_start INTEGER, line_end INTEGER, chars INTEGER,
        text_sha256 TEXT, body TEXT)""")
    db.execute("CREATE VIRTUAL TABLE fts USING fts5(title, label, body, content='units', "
               "content_rowid='id', tokenize='trigram')")
    for row in rows:
        lines = Path(row["source_file"]).read_text().split("\n")
        for unit in row["units"]:
            body = "\n".join(lines[unit["line_start"] - 1:unit["line_end"]])
            digest = sha256(body.encode("utf-8")).hexdigest()
            require(digest == unit["text_sha256"],
                    f"定位索引与源文件摘要不一致 {row['version_id']} {unit.get('label') or ''}")
            cur = db.execute(
                "INSERT INTO units(version_id, doc_id, title, category, authority, version, "
                "document_number, source, method, verification, source_file, layer, label, "
                "article_number, sub_article, line_start, line_end, chars, text_sha256, body) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row["version_id"], row["doc_id"], row["title"], row["category"], row["authority"],
                 row["version"], row["document_number"], row["source"], row["method"],
                 row["verification"], row["source_file"], row["layer"], unit.get("label"),
                 unit.get("number"), unit.get("sub"), unit["line_start"], unit["line_end"],
                 unit["chars"], unit["text_sha256"], body))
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


def parse_number(value):
    if isinstance(value, int):
        return value, None
    text = value.strip()
    match = re.fullmatch(
        r"第?([零〇一二三四五六七八九十百千万两0-9]+)条?(?:之([零〇一二三四五六七八九十百千万两0-9]+))?",
        text)
    require(match is not None, f"无法解析条号 {value}")
    number = cn_number(match.group(1))
    sub = cn_number(match.group(2)) if match.group(2) else None
    return number, sub


def unit_by_number(row, number, sub=None):
    for unit in row["units"]:
        if unit.get("number") == number and (sub is None or unit.get("sub") == sub):
            return unit
    return None


def unit_body(row, unit):
    lines = Path(row["source_file"]).read_text().split("\n")
    return "\n".join(lines[unit["line_start"] - 1:unit["line_end"]])


def doc_versions(rows, doc_id):
    found = [row for row in rows if row["doc_id"] == doc_id]
    require(found, f"池内无此文献 {doc_id}")
    return sorted(found, key=lambda row: row["version"], reverse=True)


def pick_version(rows, doc_id, version=None):
    found = doc_versions(rows, doc_id)
    if version is None:
        return found[0]
    match = next((row for row in found if row["version"] == version), None)
    require(match is not None,
            f"版本不存在 {version}；可选：{', '.join(row['version'] for row in found)}")
    return match


def locate_article(rows, name, number=None, doc=None, version=None):
    pool = {row["doc_id"] for row in rows}
    candidates = [pair for pair in resolve(name, rows) if pair[0] in pool]
    if doc:
        candidates = [pair for pair in candidates if pair[0] == doc]
    if not candidates:
        return {"status": "not_found", "query": name}
    if len(candidates) > 1:
        return {"status": "ambiguous", "query": name,
                "candidates": [{"doc_id": doc_id, "authority": authority} for doc_id, authority in candidates]}
    doc_id, authority = candidates[0]
    row = pick_version(rows, doc_id, version)
    db_index = {unit["label"]: unit for unit in row["units"]}
    if number is None:
        units = [{**{key: unit.get(key) for key in ("label", "article_number", "sub_article",
                                                   "line_start", "line_end", "chars")}}
                 for unit in row["units"]]
        return {"status": "ok", "query": name, "doc_id": doc_id, "authority": authority,
                "version_id": row["version_id"], "provenance": provenance(row),
                "units": units}
    wanted_number, wanted_sub = parse_number(number)
    match = unit_by_number(row, wanted_number, wanted_sub)
    if match is None:
        others = [other["version_id"] for other in doc_versions(rows, doc_id)
                  if any(unit.get("number") == wanted_number for unit in other["units"])]
        return {"status": "not_found", "query": name, "number": number,
                "version_id": row["version_id"], "other_versions_with_number": others}
    return {"status": "ok", "query": name, "doc_id": doc_id, "authority": authority,
            "version_id": row["version_id"], "provenance": provenance(row),
            "label": match["label"], "line_start": match["line_start"], "line_end": match["line_end"],
            "chars": match["chars"], "text_sha256": match["text_sha256"], "body": unit_body(row, match)}


def provenance(row):
    return {"title": row["title"], "version": row["version"], "version_id": row["version_id"],
            "category": row["category"], "authority": row["authority"],
            "document_number": row["document_number"], "source": row["source"],
            "method": row["method"], "verification": row["verification"],
            "source_file": row["source_file"], "source_sha256": row["source_sha256"]}


def versions_of(rows, name, doc=None):
    pool = {row["doc_id"] for row in rows}
    candidates = [pair for pair in resolve(name, rows) if pair[0] in pool]
    if doc:
        candidates = [pair for pair in candidates if pair[0] == doc]
    if not candidates:
        return {"status": "not_found", "query": name}
    results = []
    for doc_id, authority in candidates:
        results.append({"doc_id": doc_id, "authority": authority,
                        "versions": [{"version": row["version"], "version_id": row["version_id"],
                                      "title": row["title"], "category": row["category"],
                                      "document_number": row["document_number"],
                                      "method": row["method"], "verification": row["verification"],
                                      "source": row["source"]}
                                     for row in doc_versions(rows, doc_id)]})
    return {"status": "ok", "query": name, "docs": results}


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
    p_article.add_argument("--version", help="版本日期 YYYY-MM-DD（默认最新）")
    p_versions = sub.add_parser("versions", help="列出题名对应的全部版本")
    p_versions.add_argument("name")
    p_versions.add_argument("--doc")
    args = parser.parse_args()
    rows = load_rows()
    if args.command == "search":
        db = build_index(rows)
        result = {"status": "ok", "query": args.keyword, "results": search(db, args.keyword, args.limit)}
    elif args.command == "article":
        result = locate_article(rows, args.name, args.number, doc=args.doc, version=args.version)
    else:
        result = versions_of(rows, args.name, doc=args.doc)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "ok" else (1 if result["status"] == "not_found" else 2)


if __name__ == "__main__":
    raise SystemExit(main())