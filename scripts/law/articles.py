"""Locate articles and numbered items without rewriting the underlying text."""
import re

from .body import MARK, digest, require

NUMERALS = r"[零〇一二三四五六七八九十百千万两0-9]+"
ARTICLE = re.compile(rf"^[ \t]*(?:#{{1,6}}[ \t]*)?(?:\*\*)?第(?P<num>{NUMERALS})条(?:之(?P<sub>{NUMERALS}))?(?:\*\*)?")
ENUMERATED = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*)?(?P<label>[一二三四五六七八九十]+)、")
DIGITS = dict(zip("零一二三四五六七八九", range(10))) | {"〇": 0, "两": 2}
UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
LAYERS = ("article", "enumerated", "unnumbered")


def cn_number(value):
    require(not (re.search("[0-9]", value) and not value.isascii()), f"无效数字 {value}")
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
    match = ARTICLE.match(line)
    if not match:
        return None
    num, sub = match.group("num"), match.group("sub")
    label = "第" + num + "条" + ("之" + sub if sub else "")
    return {"label": label, "number": cn_number(num), **({"sub": cn_number(sub)} if sub else {})}, match.end()


def block_digest(block):
    text = "\n".join(block)
    return {"chars": len(text), "text_sha256": digest(text)}


# A citation can start a new line inside a provision, even after an empty line.
# Keep headings without a space ("第三条用人单位...") unless the suffix denotes a reference.
REFERENCE = re.compile(
    rf"(?:第(?:{NUMERALS}|[（(]{NUMERALS}[）)])[款项]|[（(]{NUMERALS}[）)]至|、第|"
    r"规定[的以之增]|所称|所列|所规定|确定的|修改为|改为第|中的[“「])"
)
DIVISION = re.compile(
    rf"^(?:#{{1,6}}\s*)?(?:\*\*)?(?:第{NUMERALS}[编章节篇]|附\s*则|附(?:件|表|录)?(?:\s*{NUMERALS})?)(?:[\s：:*]|$)"
)


def body_offset(raw):
    """Number of lines before body line 1, for converting legacy file coordinates."""
    before, marker, _ = raw.partition(MARK + "\n\n")
    require(marker and raw.count(MARK) == 1, "正文来源标记缺失或歧义")
    return before.count("\n") + 2


def slice_units(raw):
    lines = raw.split("\n")
    start = body_offset(raw)
    marks, items, boundaries = [], [], []
    previous = ""
    for index in range(start, len(lines)):
        line = lines[index].strip()
        if not line:
            continue
        hit = article_heading(line)
        if hit:
            meta, end = hit
            if not (REFERENCE.match(line[end:]) or
                    (previous.endswith("至") and "条" in previous and not line.startswith(("#", "**")))):
                marks.append((index, meta))
        elif match := ENUMERATED.match(line):
            label = match["label"]
            items.append((index, {"label": label + "、", "number": cn_number(label)}))
        elif DIVISION.match(line):
            boundaries.append(index)
        previous = line

    layer = "article" if marks else "enumerated" if items else "unnumbered"
    if layer == "unnumbered":
        begin = next((i for i in range(start, len(lines)) if lines[i].strip()), None)
        require(begin is not None, "正文为空")
        marks = [(begin, {})]
    else:
        marks = marks or items

    units = []
    boundary = 0
    for position, (index, meta) in enumerate(marks):
        following = marks[position + 1][0] if position + 1 < len(marks) else len(lines)
        # A chapter title or attachment between two articles belongs to neither.
        if layer == "article":
            while boundary < len(boundaries) and boundaries[boundary] <= index:
                boundary += 1
            if boundary < len(boundaries):
                following = min(following, boundaries[boundary])
        end = following - 1
        while end > index and not lines[end].strip():
            end -= 1
        units.append({"kind": layer, **meta, "line_start": index + 1, "line_end": end + 1,
                      **block_digest(lines[index:end + 1])})
    return layer, units


def parse_number(value):
    text = str(value).strip()
    match = re.fullmatch(rf"第?({NUMERALS})条?(?:之({NUMERALS}))?|({NUMERALS})、", text)
    require(match, f"无法解析条号 {value}")
    number = cn_number(match[1] or match[3])
    sub = cn_number(match[2]) if match[2] else None
    require(number > 0 and sub != 0, f"无效条号 {value}")
    return number, sub


def matching(units, number, sub=None):
    return [unit for unit in units if unit.get("number") == number and unit.get("sub") == sub]


def unit_by_number(row, number, sub=None):
    hits = matching(row["units"], number, sub)
    return hits[0] if len(hits) == 1 else None
