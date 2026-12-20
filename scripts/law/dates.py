"""Conservative date extraction from the instrument itself, never cited instruments."""
import re
import unicodedata
from datetime import date

from .body import digest

DIGITS = {c: str(n) for n, c in enumerate("零一二三四五六七八九")} | {"〇": "0", "○": "0"}
PART = r"(?:[0-9]{1,2}|[一二三]?十[一二三四五六七八九]?|[一二三四五六七八九])"
CALENDAR = rf"([0-9零〇○一二三四五六七八九]{{4}})年({PART})月({PART})日"
SELF = r"本(法|条例|规定|解释|规则|办法|决定|细则|修正案)"
START = re.compile(rf"{SELF}自{CALENDAR}起(?:施行|生效)[。,;]")
RELATIVE = re.compile(rf"{SELF}自公布之日起施行[。,;]")
LAW_TITLES = {"中华人民共和国民法典", "中华人民共和国民法总则", "中华人民共和国民法通则"}
HEADING = re.compile(r"^(?:#{1,6})?(?:\*\*)?第[一二三四五六七八九十百千万两零〇0-9]+条(?:之[一二三四五六七八九十百零〇0-9]+)?(?:\*\*)?")
DATES = ("通过日期", "批准日期", "制定日期", "公布日期", "修正日期", "修订日期", "施行日期",
         "落款日期", "网页发布日期", "文件名日期", "上游标注日期", "获取日期")


def compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def calendar(parts):
    def number(value):
        left, sep, right = value.partition("十")
        if sep:
            return int(left or 1) * 10 + int(right or 0)
        return int(value)
    try:
        return date(*(number(p.translate(str.maketrans(DIGITS))) for p in parts)).isoformat()
    except ValueError:
        return None


def same_subject(m, title, kind):
    if kind == "法":
        return m["类别"] == "法律" and (title.endswith("法") or title in LAW_TITLES)
    return title.endswith(kind)


def provisions(doc):
    """Extract evidence and return interpretations separately. No dates from untrusted copies."""
    m = doc.meta
    name = compact(m["名称"]).strip("\u200b\ufeff")
    if name.startswith("《") and name.endswith("》"):
        name = name[1:-1]
    title = re.sub(r"\((?:[一二三四五六七八九十]+|试行|暂行)\)$", "", name)
    preamble = []
    in_articles = False
    for n, raw in enumerate(doc.body.text.split("\n"), 1):
        if not raw.strip():
            continue
        if re.match(r"^(?:#{1,6}\s*)?(?:附件|附录)(?:[一二三四五六七八九0-9、：: \t]|$)", raw):
            break
        if not in_articles and len(preamble) < 4:
            preamble.append(compact(raw))
        if HEADING.match(raw.strip()):
            in_articles = True
        if "施行" not in raw and "生效" not in raw:
            continue
        line = compact(raw)
        text = HEADING.sub("", line, count=1)
        if m["类别"] == "法律":
            text = re.sub(r"^[一二三四五六七八九十百零〇0-9]+、", "", text)
        evidence = {"位置": f"[{n}]", "原文": raw, "摘要": digest(raw)}
        start = START.match(text)
        relative = RELATIVE.match(text)
        clause = start or relative
        if clause and same_subject(m, title, clause[1]):
            if start:
                yield evidence, calendar(start.groups()[1:]), "明示日期"
            else:
                # In a consolidated text '公布之日' may refer to an earlier enactment.
                yield evidence, None, "公布日条款"
        elif not in_articles and text.startswith("《" + name + "》") and len(text) <= len(name) + 275:
            match = re.fullmatch(r"《" + re.escape(name) + rf"》[^《》]{{0,250}}现予公布,自{CALENDAR}起施行。", text)
            if match:
                yield evidence, calendar(match.groups()), "公布公告"
        elif not in_articles and m.get("公布日期") and m.get("施行日期"):
            note = re.fullmatch(rf"\({CALENDAR}[^《》()]{{1,90}}(?:公布|发布),?自{CALENDAR}起施行。?\)", text)
            if (len(preamble) == 1 and note and not re.search("修正|修订|修改", text)
                    and calendar(note.groups()[:3]) == m["公布日期"]):
                yield evidence, calendar(note.groups()[3:]), "公布题注"
            elif (len(preamble) >= 2 and preamble[0].startswith("(") and preamble[-2].endswith("公布")
                  and preamble[-1] == text and (wrapped := re.fullmatch(rf"{CALENDAR}起施行\)", text))):
                yield evidence, calendar(wrapped.groups()), "公布题注"


def commencement(doc, incoming):
    """Return original quotes, an extracted date for this version and an explicit explanation."""
    m = doc.meta
    if m["获取方式"] != "官方原文" or m["校对状态"] != "机器校验":
        return [], None, "待核验"
    evidence = list(provisions(doc))
    quotes = [q for q, _, _ in evidence]
    direct = {day for _, day, kind in evidence if kind != "公布日条款"}
    if m.get("施行日期"):
        direct.add(m["施行日期"])
    if incoming:
        if None in incoming:
            return quotes, None, "日期规则待核"
        # A retained commencement provision of the original law is not a re-enactment.
        direct = {d for d in direct if not d or d >= m["版本"]}
        direct.update(incoming)
    elif any(kind == "公布日条款" for _, _, kind in evidence):
        if m.get("公布日期") and m.get("施行日期") and m["公布日期"] != m["施行日期"]:
            return quotes, None, "日期冲突"
        if not direct:
            return quotes, None, "公布日条款待核"
    if not direct:
        return quotes, None, "未记录"
    if len(direct) != 1 or None in direct:
        return quotes, None, "日期冲突"
    day = next(iter(direct))
    if day < m["版本"]:
        return quotes, None, "原始日期早于版本"
    if incoming:
        return quotes, day, "立法事件"
    if any(d == day for _, d, _ in evidence):
        return quotes, day, "原文明示"
    return quotes, None, "仅元数据"
