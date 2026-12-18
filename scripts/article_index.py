"""Corpus slicing (schema v2 units) and #1923 pilot drop helpers.

The SQLite index builder lives in `index_db.py`; `check.py` no longer generates
point-in-time artifacts under `dist/`.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from versions import require, title_key

SNAPSHOT = Path("data/main_manifest.snapshot.json")
SNAPSHOT_COMMIT = "00617423680fa278882e2138b1cf29118e70a9a8"
SNAPSHOT_SHA256 = "a2a77c74af428d427c5b4ab6efd63640b3736e860b6acbaef7d8846ee231ce65"
SNAPSHOT_DATE = "2026-12-15"
POOL_METHOD = "官方原文"
POOL_VERIFIED = ("机器校验", "人工校对", "复核完成")
PILOT_VERSION = "CN-SFJS-最高人民法院关于适用行政诉讼起诉期限若干问题的解释@2026-04-30"
PILOT_ID = "admin_litigation_filing_period_interp"
PILOT_ENTRY = {
    "department": "Procedural",
    "title_en": "SPC Interpretation on Several Issues Concerning the Application of the Time Limit for Filing Administrative Lawsuits",
    "enacted_date": "2026-01-12",
    "amended_date": "2026-01-12",
    "effective_date": "2026-05-01",
}
NUMERALS = r"[零〇一二三四五六七八九十百千万两0-9]+"
ARTICLE = re.compile(rf"^[ \t]*(?P<md>#{{1,6}}[ \t]*)?(?:\*\*)?第(?P<num>{NUMERALS})条(?:之(?P<sub>{NUMERALS}))?(?:\*\*)?")
ENUMERATED = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*)?(?P<label>[一二三四五六七八九十]+)、")
CHAPTER = re.compile(rf"^[ \t]*(?:#{{1,6}}[ \t]*)?第(?:{NUMERALS})[编章节]")
AMENDMENT_TITLE = re.compile(r"修改.*决定(?:（[^）]*）)?$")
# 条号后无空格直接接续写片段（如“第四十五条第二款规定的…”“第六条所称…”“第十八条确定的管理人”）
# 或修改决定的指令行（“第二条修改为：”“第一条增加第二款”），均非新条起首。
CONTINUATION = re.compile(
    rf"^(?:规定|确定的|所称|所列|所指|修改为|增加第|删去|删除第|第(?:[（(]?{NUMERALS}[）)]?)[条款项]|、|，|；|（|\(|之)")
SPACES = " \u3000\t\xa0\u200b\u2002\u2003\u2009\u200a\u202f\u205f"
DIGITS = dict(zip("零一二三四五六七八九", range(10))) | {"〇": 0, "两": 2}
UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
LAYERS = ("article", "enumerated", "unnumbered")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def cn_number(value):
    if value.isascii():
        return int(value)
    total = section = digit = 0
    for char in value:
        if char in DIGITS:
            digit = DIGITS[char]
            continue
        unit = UNITS[char]
        if unit == 10000:
            total += (section + digit) * unit
            section = digit = 0
        else:
            section += (digit or 1) * unit
            digit = 0
    return total + section + digit


def article_heading(line):
    """Return (meta, end) when `line` starts a real article, else None."""
    match = ARTICLE.match(line)
    if not match:
        return None
    rest = line[match.end():]
    if rest and rest[0] not in SPACES and CONTINUATION.match(rest):
        return None
    num, sub = match.group("num"), match.group("sub")
    label = "第" + num + "条" + ("之" + sub if sub else "")
    meta = {"label": label, "number": cn_number(num)}
    if sub:
        meta["sub"] = cn_number(sub)
    return meta, match.end()


def block_digest(block):
    text = "\n".join(block)
    return {"chars": len(text), "text_sha256": sha256(text.encode("utf-8"))}


def heading_text(block, kind):
    """Unit text without the leading heading marker/label and blank edges (body_sha256 input)."""
    first = block[0]
    if kind == "article":
        end = article_heading(first)[1]
    else:
        end = ENUMERATED.match(first).end()
    first = first[end:].strip()
    rest = ([first] if first else []) + block[1:]
    return "\n".join(rest).strip()


def _units(lines, marks, kind):
    seen = Counter()
    units = []
    for position, (index, meta) in enumerate(marks):
        following = marks[position + 1][0] if position + 1 < len(marks) else len(lines)
        end = following - 1
        while end > index and not lines[end].strip():
            end -= 1
        block = lines[index:end + 1]
        if kind == "article":
            key = (meta["number"], meta.get("sub"))
        else:
            key = (meta["section"], meta["number"])
        seen[key] += 1
        body = heading_text(block, kind)
        units.append({"kind": kind, **meta, "occurrence": seen[key],
                      "line_start": index + 1, "line_end": end + 1,
                      **block_digest(block),
                      "body_sha256": sha256(body.encode("utf-8"))})
    return units


def slice_units(raw):
    """Slice one version file into units. Returns (layer, units)."""
    lines = raw.split("\n")
    header = raw.split("\n---\n", 1)[0]
    start = len(header.split("\n")) + 1
    candidates = []
    for index in range(start, len(lines)):
        hit = article_heading(lines[index])
        if hit:
            candidates.append((index, hit[0], ARTICLE.match(lines[index]).group("md")))
    if candidates:
        accepted = [(index, meta) for index, meta, _ in candidates]
        if any(md for _, _, md in candidates):
            # 文档以 Markdown 标题为主时，普通行首“第X条”只在恰好补上紧邻缺号时
            # 才视为同一条款（如“第九十条公共航空运输企业…”漏写 ### 的真条文），
            # 其余是“第一条轨道是…”这类折行续写或附录外法条文。
            accepted, last = [], None
            for index, meta, md in candidates:
                if md:
                    accepted.append((index, meta))
                    last = meta["number"]
                elif "sub" not in meta and last is not None and meta["number"] == last + 1:
                    accepted.append((index, meta))
                    last = meta["number"]
        return "article", _units(lines, accepted, "article")
    marks, section, used, last = [], 1, False, None
    for index in range(start, len(lines)):
        line = lines[index]
        if CHAPTER.match(line):
            if used:
                section, used, last = section + 1, False, None
            continue
        match = ENUMERATED.match(line)
        if not match:
            continue
        label = match.group("label")
        number = cn_number(label)
        if used and number != 1 and number != last + 1:
            continue
        if number == 1 and used:
            section, last = section + 1, None
        used, last = True, number
        marks.append((index, {"label": label + "、", "number": number, "section": section}))
    if marks:
        return "enumerated", _units(lines, marks, "enumerated")
    banner = next((i for i in range(start, len(lines)) if "<!-- source -->" in lines[i]), None)
    require(banner is not None, "正文缺少来源行")
    begin = next((i for i in range(banner + 1, len(lines)) if lines[i].strip()), None)
    require(begin is not None, "正文为空")
    end = len(lines) - 1
    while end > begin and not lines[end].strip():
        end -= 1
    block = lines[begin:end + 1]
    digest = block_digest(block)
    return "unnumbered", [{"kind": "unnumbered", "label": "全文", "occurrence": 1,
                           "line_start": begin + 1, "line_end": end + 1, **digest,
                           "body_sha256": digest["text_sha256"]}]


def structure_of(layer, units, title):
    """Classify the version: amendment decisions are isolated from ordinary article lookup."""
    if not units:
        return "unindexed"
    restarts = sum(1 for unit in units if unit["kind"] == "article"
                   and "sub" not in unit and unit["number"] == 1)
    if AMENDMENT_TITLE.search(title) or restarts >= 2:
        return "amendment_list"
    return layer


def unit_id(version_id, unit):
    if unit["kind"] == "article":
        base = f"{version_id}#art:{unit['number']}" + (f"-{unit['sub']}" if "sub" in unit else "")
    elif unit["kind"] == "enumerated":
        base = f"{version_id}#enum:{unit['section']}-{unit['number']}"
    else:
        base = f"{version_id}#doc"
    return base + (f"#{unit['occurrence']}" if unit.get("occurrence", 1) > 1 else "")


def unit_text(raw, unit):
    lines = raw.split("\n")
    return "\n".join(lines[unit["line_start"] - 1:unit["line_end"]])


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
