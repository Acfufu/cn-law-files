"""#1923 pilot drop helpers on top of the canonical `law.articles` slicer.

The SQLite index builder lives in `index_db.py`; `check.py` no longer generates
point-in-time artifacts under `dist/`.
"""
import hashlib
import json
from pathlib import Path

from law.articles import ARTICLE, ENUMERATED, article_heading, cn_number, slice_units
from versions import require

SNAPSHOT = Path("data/main_manifest.snapshot.json")
SNAPSHOT_COMMIT = "00617423680fa278882e2138b1cf29118e70a9a8"
SNAPSHOT_SHA256 = "a2a77c74af428d427c5b4ab6efd63640b3736e860b6acbaef7d8846ee231ce65"
SNAPSHOT_DATE = "2026-12-15"
POOL_METHOD = "官方原文"
POOL_VERIFIED = ("机器校验",)
PILOT_VERSION = "CN-SFJS-最高人民法院关于适用行政诉讼起诉期限若干问题的解释@2026-04-30"
PILOT_ID = "admin_litigation_filing_period_interp"
PILOT_ENTRY = {
    "department": "Procedural",
    "title_en": "SPC Interpretation on Several Issues Concerning the Application of the Time Limit for Filing Administrative Lawsuits",
    "enacted_date": "2026-01-12",
    "amended_date": "2026-01-12",
    "effective_date": "2026-05-01",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def unit_id(version_id, unit, occurrence=1):
    kind = unit["kind"]
    if kind == "article":
        base = f"art:{unit['number']}" + (f"-{unit['sub']}" if unit.get("sub") else "")
    elif kind == "enumerated":
        base = f"enum:{unit['number']}"
    else:
        base = "doc"
    suffix = f"#{occurrence}" if occurrence > 1 else ""
    return f"{version_id}#{base}{suffix}"


def body_sha256(unit, lines):
    """Digest of unit text with its article/item heading removed from the first line."""
    start, end = unit["line_start"] - 1, unit["line_end"]
    first = lines[start]
    if unit["kind"] == "article":
        match = ARTICLE.match(first)
        cut = match.end() if match else 0
    elif unit["kind"] == "enumerated":
        match = ENUMERATED.match(first)
        cut = match.end() if match else 0
    else:
        return sha256("\n".join(lines[start:end]).encode("utf-8"))
    rest = first[cut:].strip()
    body = ([rest] if rest else []) + lines[start + 1:end]
    return sha256("\n".join(body).strip().encode("utf-8"))


def in_pool(meta):
    return meta["获取方式"] == POOL_METHOD and meta["校对状态"] in POOL_VERIFIED


def drop_files(row, root=Path(".")):
    require(row["version_id"] == PILOT_VERSION, row["version_id"])
    require(row["layer"] == "article", "试点需要条号层")
    numbers = [unit["number"] for unit in row["units"]]
    require(numbers == list(range(1, len(numbers) + 1)), f"条号不连续 {numbers}")
    path = Path(row["source_file"])
    if not path.is_absolute():
        path = Path(root) / path
    lines = path.read_text().split("\n")
    files = {}
    for unit in row["units"]:
        require(unit["kind"] == "article" and "sub" not in unit, unit.get("label"))
        begin, end = unit["line_start"] - 1, unit["line_end"] - 1
        hit = article_heading(lines[begin])
        require(hit and hit[0]["label"] == unit["label"], unit["label"])
        rest = lines[begin][hit[1]:].strip()
        body = ([rest] if rest else []) + lines[begin + 1:end + 1]
        while body and not body[0].strip():
            body.pop(0)
        while body and not body[-1].strip():
            body.pop()
        require(body, unit["label"])
        name = f"第{unit['number']:03d}条.md"
        require(name not in files, name)
        files[name] = f"# {unit['label']}\n\n" + "\n".join(body) + "\n"
    return files


def directory_digest(pins):
    payload = json.dumps(pins, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode("utf-8"))


def manifest_entry(row, files):
    pins = {name: sha256(text.encode("utf-8")) for name, text in sorted(files.items())}
    return {
        "id": PILOT_ID,
        "department": PILOT_ENTRY["department"],
        "local_file": f"corpus/{PILOT_ID}",
        "lawrefbook_path": "",
        "china_law_path": "",
        "source_url": row["source"],
        "title_zh": row["title"],
        "title_en": PILOT_ENTRY["title_en"],
        "norm_level": "judicialInterpretation",
        "enacted_date": PILOT_ENTRY["enacted_date"],
        "amended_date": PILOT_ENTRY["amended_date"],
        "effective_date": PILOT_ENTRY["effective_date"],
        "expected_start_article": 1,
        "parent_law_id": None,
        "sha256": directory_digest(pins),
        "bytes": sum(len(text.encode("utf-8")) for text in files.values()),
        "lines": sum(text.count("\n") for text in files.values()),
        "document_number": row["document_number"],
        "format": "per_article_dir",
        "files_sha256": pins,
    }


def pretty(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"
