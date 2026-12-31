"""Resolve a title or version in a local checkout and return verifiable body positions."""
import csv
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

from .articles import body_offset, matching, parse_number, slice_units
from .body import SHA, Document, digest, require, title_key
from .source import CATALOG, INDEX, valid_path


def provenance(row):
    return {key: row.get(key) for key in (
        "title", "version", "version_id", "date_basis", "category", "authority", "document_number",
        "source", "method", "verification", "source_file", "source_sha256",
    )}


def read_units(row, root=Path(".")):
    """Load one official version. Legacy in-memory unit lists can also address a plain text file."""
    vid = row["version_id"]
    require(row["method"] == "官方原文" and row["verification"] == "机器校验", f"版本未通过校验 {vid}")
    raw = (root / row["source_file"]).read_bytes()
    text = raw.decode("utf-8")
    offset = 0
    if row["source_sha256"]:
        require(digest(raw) == row["source_sha256"], f"定位索引与源文件摘要不一致 {vid}")
        doc = Document.parse(raw, vid)
        doc.require_official()
        require(row["source"] == doc.meta["来源"] and row["title"] == doc.meta["名称"], f"定位索引与版本不符 {vid}")
        offset = body_offset(text)
    if "units" in row:
        units = row["units"]
    else:
        layer, units = slice_units(text)
        require(layer == row["layer"] and len(units) == row["unit_count"], f"条目索引过期 {vid}，请重建索引")
    return units, text.split("\n"), offset


def checked_text(unit, lines, vid):
    start, end = unit["line_start"], unit["line_end"]
    require(1 <= start <= end <= len(lines), f"索引位置越界 {vid}")
    text = "\n".join(lines[start - 1:end])
    require(len(text) == unit["chars"] and digest(text) == unit["text_sha256"],
            f"定位索引与源文件摘要不一致 {vid} {unit.get('label') or ''}")
    return text


def position(start, end, offset):
    first, last = start - offset, end - offset
    require(first > 0 and last >= first, "条目位置越界")
    return f"[{first}]" if first == last else f"[{first}, {last}]"


def describe(unit, lines, offset, vid, *, include_text=False, excerpt=False):
    text = checked_text(unit, lines, vid)
    start, end = unit["line_start"], unit["line_end"]
    result = {"label": unit.get("label"), "article_number": unit.get("number"),
              "sub_article": unit.get("sub"), "line_start": start, "line_end": end,
              "range": position(start, end, offset), "chars": len(text), "text_sha256": unit["text_sha256"]}
    if include_text:
        result["body"] = text
    if excerpt:
        result["excerpt"] = text[:120]
        result["preceding"] = next((lines[i][:120] for i in range(start - 2, offset - 1, -1)
                                    if lines[i].strip()), "")
    return result


def matches(row, units, value):
    number, sub = parse_number(value)
    selector = str(value).strip()
    if row["layer"] == "enumerated" and ("条" in selector or selector.startswith("第")):
        return []
    if row["layer"] == "article" and selector.endswith("、"):
        return []
    return matching(units, number, sub)


def load_rows(root=Path(".")):
    """Read the official pool index: local SQLite cache first, legacy tracked JSONL as fallback."""
    path = Path(root) / INDEX
    if path.is_file():
        with path.open(encoding="utf-8") as stream:
            return [json.loads(line) for line in stream]
    cache = Path(root) / ".cache" / "law.sqlite"
    require(cache.is_file(), f"未找到条级索引 {INDEX} 或 {cache}，请先运行 python3 scripts/index_db.py")
    db = sqlite3.connect(f"file:{cache}?mode=ro", uri=True)
    try:
        return [{
            "doc_id": row[0], "version_id": row[1], "title": row[2], "category": row[3],
            "authority": row[4], "version": row[5], "document_number": row[6],
            "source": row[7], "method": row[8], "verification": row[9],
            "source_file": row[10], "source_sha256": row[11], "layer": row[12],
            "unit_count": row[13], "event_count": row[14],
        } for row in db.execute(
            "SELECT v.doc_id, v.version_id, v.title, d.category, d.authority, v.version_date, "
            "v.document_number, v.source_url, v.method, v.verification, v.source_file, "
            "v.blob_sha256, v.structure, v.unit_count, v.event_count "
            "FROM versions v JOIN docs d ON d.doc_id = v.doc_id "
            "WHERE v.in_pool = 1 AND v.method = '官方原文' AND v.verification = '机器校验' "
            "ORDER BY v.version_id")]
    finally:
        db.close()


class Locator:
    """Index metadata once. Slice the selected versions on demand, including lock-only categories."""
    def __init__(self, rows, history=(), root=Path(".")):
        self.root = root
        self.docs = defaultdict(list)
        self.titles = defaultdict(set)
        self.pending = defaultdict(list)
        self.known = {}
        for row in rows:
            key, doc = row["version_id"], row["doc_id"]
            require(key == doc + "@" + row["version"] and key not in self.known, f"索引版本重复或不符 {key}")
            self.docs[doc].append(row)
            self.known[key] = row
            self.titles[title_key(row["title"])].add(doc)
            if row["document_number"]:
                self.titles[title_key(row["document_number"])].add(doc)
        for versions in self.docs.values():
            versions.sort(key=lambda r: r["version"], reverse=True)
        for entry in history:
            doc, date = entry["文献编号"], entry["版本日期"]
            key = doc + "@" + date
            self.titles[title_key(entry["当时名称"])].add(doc)
            if key in self.known:
                row = self.known[key]
                require(entry["校对状态"] == row["verification"] and entry["正文路径"] == row["source_file"],
                        f"馆藏清单与官方原文索引不符 {key}")
                row["date_basis"] = entry["日期依据"]
            else:
                self.pending[doc].append({"version": date, "version_id": key, "title": entry["当时名称"],
                                          "date_basis": entry["日期依据"], "verification": entry["校对状态"]})
        for versions in self.pending.values():
            versions.sort(key=lambda r: r["version"], reverse=True)

    @classmethod
    def open(cls, root):
        rows = load_rows(root)
        for row in rows:
            valid_path(row["source_file"])
            require(SHA.fullmatch(row["source_sha256"]) and row["method"] == "官方原文"
                    and row["verification"] == "机器校验", f"无效索引记录 {row['version_id']}")
        with (root / CATALOG).open(encoding="utf-8") as stream:
            result = cls(rows, csv.DictReader(stream, delimiter="\t"), root)
        require(all("date_basis" in row for row in rows), "馆藏清单缺少已校验版本，请重建索引")
        return result

    def candidates(self, name, doc=None):
        if name.startswith("CN-"):
            key = name.rsplit("@", 1)[0]
            docs = {key} if key in self.docs or key in self.pending else set()
        else:
            docs = self.titles.get(title_key(name), set())
        return sorted(docs if not doc else docs & {doc})

    def summary(self, doc, chosen=None):
        rows = self.docs.get(doc, [])
        pending = self.pending.get(doc, [])
        current = chosen or (rows[0] if rows else None)
        newer = [r for r in pending if current and r["version"] > current["version"]]
        return {"doc_id": doc, "authority": current["authority"] if current else None,
                "newer_unverified_exists": bool(newer), "newer_unverified": newer}

    def versions(self, name, doc=None):
        docs = self.candidates(name, doc)
        if not docs:
            return {"status": "not_found", "query": name}
        return {"status": "ok", "query": name,
                "docs": [{**self.summary(key), "versions": [provenance(r) for r in self.docs.get(key, ())],
                          "unverified": self.pending.get(key, [])} for key in docs]}

    def article(self, name, number=None, doc=None, version=None):
        docs = self.candidates(name, doc)
        if not docs:
            return {"status": "not_found", "query": name}
        if len(docs) > 1:
            return {"status": "ambiguous", "query": name, "reason": "multiple_documents",
                    "candidates": [self.summary(k) for k in docs]}
        key, = docs
        rows = self.docs.get(key, [])
        if name.startswith(key + "@"):
            pinned = name[len(key) + 1:]
            require(version is None or version == pinned, "版本编号与 --version 不符")
            version = pinned
        row = next((r for r in rows if version is None or r["version"] == version), None)
        if row is None:
            pending = [r for r in self.pending.get(key, ()) if version is None or r["version"] == version]
            return {"status": "not_found", "query": name, "doc_id": key, "version": version,
                    "reason": "unverified" if pending else "version_missing", "unverified": pending,
                    "verified_versions": [r["version_id"] for r in rows]}
        vid = row["version_id"]
        units, lines, offset = read_units(row, self.root)
        base = {"query": name, **self.summary(key, row), "version_id": vid, "layer": row["layer"],
                "selection": "pinned" if version else "latest_verified", "provenance": provenance(row)}
        if number is None:
            entries = [describe(u, lines, offset, vid) for u in units]
            if row["layer"] == "unnumbered":
                base.update(describe(units[0], lines, offset, vid, include_text=True))
            return {"status": "ok", **base, "units": entries}
        hits = matches(row, units, number)
        if len(hits) > 1:
            return {"status": "ambiguous", **base, "number": number, "reason": "multiple_units",
                    "candidates": [describe(u, lines, offset, vid, excerpt=True) for u in hits]}
        if not hits:
            others = [r["version_id"] for r in rows if r != row and
                      matches(r, read_units(r, self.root)[0], number)]
            return {"status": "not_found", **base, "number": number, "other_versions_with_number": others,
                    "reason": "unnumbered" if row["layer"] == "unnumbered" else "number_missing"}
        return {"status": "ok", **base, **describe(hits[0], lines, offset, vid, include_text=True)}
