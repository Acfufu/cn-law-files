"""Build dated views from the checked-out corpus, keeping sources separate from calculations."""
import csv
import json
import re
from collections import Counter

from .body import Document, digest, require, title_key
from .dates import DATES, commencement
from .events import as_list, build, iso, targets
from .locator import Locator
from .source import CATALOG, INDEX, valid_path


def catalog(root, name, category):
    paths, found = {}, set()
    by_title = name and not name.startswith("CN-")
    query = title_key(name) if by_title else None
    with (root / CATALOG).open(encoding="utf-8") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            doc = row["文献编号"]
            key = doc + "@" + row["版本日期"]
            path = valid_path(row["正文路径"])
            require(key not in paths, f"重复的版本编号 {key}")
            paths[key] = root / path
            if category and category != path.split("/")[1]:
                continue
            if not name or (by_title and title_key(row["当时名称"]) == query) or name in (doc, key):
                found.add(doc)
    require(found, f"未找到文献 {name or category}")
    require(not name or len(found) == 1, "同名文献请指定文献编号")
    keys = [key for key in paths if key.rsplit("@", 1)[0] in found]
    if name in paths:
        keys = [name]
    # The existing generated lock lists event carriers only. Read the original records at query time.
    authorities = []
    with (root / INDEX).open("rb") as stream:
        for line in stream:
            if b'"event_count"' in line:
                row = json.loads(line)
                if row.get("event_count"):
                    authorities.append(row["version_id"])
    return paths, keys, build(paths, authorities)


def compare(day, at, until=None):
    if day is None:
        return "日期未知"
    if at < day:
        return "尚未到达"
    if until and at > until:
        return "已过截止日"
    if until:
        return "区间内"
    return "当日" if at == day else "已到达"


def intersection(positions, doc, selected):
    if selected is None or positions is None:
        return True
    start, stop = selected
    return any(start < end and begin < stop
               for begin, end in map(doc.body.bounds, as_list(positions)))


def ending(events, start):
    if not events:
        return None, None
    dates = {day for day, _ in events}
    if None in dates:
        return None, "日期规则待核"
    if len(dates) != 1 or (start and min(dates) < start):
        return None, "日期冲突"
    return next(iter(dates)), "、".join(sorted({reason for _, reason in events}))


def view(doc, links, at=None, position=None):
    m, body = doc.meta, doc.body
    key, doc_id = m["版本编号"], m["文献编号"]
    facts = {k: m[k] for k in ("名称", "文献编号", "版本编号", "版本", "类别", "制定机关", "文号",
                              "获取方式", "校对状态", "来源", "日期依据", *DATES) if k in m}
    selection = body.bounds(position) if position else None
    if selection:
        text = body.select(position)
        facts["所查片段"] = {"位置": position, "原文": text, "摘要": digest(text)}
    starts, ends, document_ends = set(), set(), set()
    previous, following = set(), set()
    records, calculations = [], []
    # A document can set its own expiry. Both reverse links refer to the same array entry.
    unique = {e["事件引用"]: e for k in (key, doc_id) for e in links.get(k, ())}
    for event in unique.values():
        source = event["依据版本"]
        day = event.get("日期", event.get("依据文献施行日期"))
        kind = event["类型"]
        affected = targets(event)
        by_title = doc_id in affected
        if by_title and source != key and day and day < m["版本"]:
            continue
        related = key in affected or by_title
        positions = event.get("范围") if related else event["依据位置"]
        if not intersection(positions, doc, selection):
            continue
        records.append(event)
        result = {"事件引用": event["事件引用"], "类型": kind, "日期": day,
                  "角色": "对象" if related else "依据"}
        if at:
            result["时间比较"] = compare(day, at, event.get("截至日期"))
        if "范围" in event:
            result["范围"] = event["范围"]
        if "地域" in event or "条件" in event:
            result["限定"] = "只比较日期，条件及地域请核对原文"
        calculations.append(result)
        if not related or "范围" in event or "限定" in result:
            continue
        if kind in ("修正", "修订"):
            if key == event.get("变更后版本"):
                if "变更前版本" in event:
                    previous.add(event["变更前版本"])
                starts.add(day)
            if key == event.get("变更前版本"):
                if "变更后版本" in event:
                    following.add(event["变更后版本"])
                ends.add((day, "明示版本变更"))
        elif kind in ("废止", "失效", "期限届满"):
            if by_title:
                document_ends.add((day, "文献" + kind))
            else:
                ends.add((day, "版本" + kind))
            if not by_title and key != source and source.rsplit("@", 1)[0] == doc_id:
                following.add(source)
        elif kind == "施行" and not by_title:
            starts.add(day)
    # A repeal of a specific earlier edition by the same instrument is also provenance.
    for e in links.get(key, ()):
        old = e.get("目标版本")
        if (e["依据版本"] == key and old and old != key and old.rsplit("@", 1)[0] == doc_id
                and e["类型"] == "废止" and "范围" not in e):
            previous.add(old)
    quotes, start, basis = commencement(doc, starts)
    facts.update(正文日期依据=quotes, 立法事件=records)
    stop, reason = ending(ends, start)
    doc_stop, doc_reason = ending(document_ends, start)
    computed = {"版本起始日": start, "起始依据": basis, "版本终止日": stop, "终止依据": reason,
                "文献终止日": doc_stop, "文献终止依据": doc_reason,
                "前序版本": sorted(previous), "后续版本": sorted(following),
                "事件": sorted(calculations, key=lambda r: (r["日期"] or "", r["事件引用"]))}
    if at:
        computed.update(查询日期=at, 起始日比较=compare(start, at), 终止日比较=compare(stop, at),
                        文献终止日比较=compare(doc_stop, at))
    return {"原始信息": facts, "计算信息": computed}


def article_evidence(locator, key, number):
    hit = locator.article(key, number)
    require(hit["status"] == "ok", f"{key} 无法唯一定位 {number}，请用 law article 查看候选或缺口")
    return {"版本编号": key, "条号": hit["label"], "位置": hit["range"], "原文": hit["body"],
            "摘要": hit["text_sha256"], "来源": hit["provenance"]["source"]}


def compare_articles(locator, record, result, number):
    """Compare two exact positions only along an explicit legislative event."""
    from .dependencies import diff
    require("变更前版本" in record and "变更后版本" in record, "该事件没有明确记录变更前后两个版本")
    old = article_evidence(locator, record["变更前版本"], number)
    new = article_evidence(locator, record["变更后版本"], number)
    record.update(变更前条文=old, 变更后条文=new)
    result["同号条文对照"] = {"原文相同": old["摘要"] == new["摘要"],
                             "差异": diff(old["原文"], new["原文"])}


def query(args):
    require(bool(args.name) != bool(args.all or args.stats), "请指定一份文献或使用 --all、--stats")
    require(not (args.all and args.stats), "--all 与 --stats 不能同时指定")
    if args.at:
        iso(args.at)
    event = re.fullmatch(r"(CN-.+@\d{4}-\d\d-\d\d)#[1-9]\d*", args.name or "")
    paths, selected, links = catalog(args.source, event[1] if event else args.name, args.category)
    if args.position or args.lines:
        require(args.name in paths, "条款查询须指定完整版本编号")
    article = getattr(args, "article", None)
    position = args.position
    if article is not None:
        require(event or args.name in paths, "--article 须指定完整版本编号或版本编号#事件序号")
        locator = Locator.open(args.source)
        if not event:
            position = article_evidence(locator, args.name, article)["位置"]
    counts = Counter()
    for key in selected:
        doc = Document.parse(paths[key].read_bytes(), key)
        row = view(doc, links, args.at, position)
        if args.lines:
            row["原始信息"]["正文行"] = [{"行": n, "原文": line}
                                         for n, line in enumerate(doc.body.text.removesuffix("\n").split("\n"), 1)]
        if event:
            records = [e for e in row["原始信息"]["立法事件"] if e["事件引用"] == args.name]
            require(len(records) == 1, f"未找到立法事件 {args.name}")
            result = next(e for e in row["计算信息"]["事件"] if e["事件引用"] == args.name)
            facts = dict(records[0])
            if article is not None:
                compare_articles(locator, facts, result, article)
            yield {"原始信息": facts, "计算信息": dict(result, 查询日期=args.at) if args.at else result}
        elif args.stats:
            counts[row["计算信息"]["起始依据"]] += 1
        else:
            yield row
    if args.stats:
        official = len(selected) - counts["待核验"]
        dated = counts["原文明示"] + counts["立法事件"]
        carriers = Counter(k for k in selected for e in links.get(k, ()) if e["依据版本"] == k)
        yield {"版本数": len(selected), "官方机器校验版本数": official, "起始依据": dict(counts),
               "有起始日版本数": dated, "官方版起始日待补": official - dated,
               "事件依据版本数": len(carriers), "事件数": sum(carriers.values())}
