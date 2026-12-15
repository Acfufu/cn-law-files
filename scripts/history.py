"""Reconcile a pinned public catalogue against local version identifiers and book aliases."""
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import parse_qs, urlsplit

from versions import generated, is_official, require

ROOT = Path("history")
SNAPSHOT = ROOT / "来源清单.tsv"
SUPPLEMENT = ROOT / "法规索引增补.tsv"
LAWTEXT = ROOT / "lawtext增补.tsv"
UPSTREAM = "https://github.com/whthomas/china-laws/blob/fc520b5a25098df3ca6e5982ae4dfd87229a6902/new_list.json"
SHA = "88fb87da090cf2d2c15f166e1c4c8a019cd441396c27cbb67c583c131585a7e6"
FLK = "https://flk.npc.gov.cn/detail?id="


def snapshot(path):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == SHA, "上游快照摘要不符")
    rows = json.loads(data)["rows"]
    lines = ["索引号\t名称\t公布日期\t制定机关\t上游分类"]
    for row in sorted(rows, key=lambda x: x["bbbs"]):
        lines.append("\t".join(" ".join((row[k] or "").split()) for k in
                               ("bbbs", "title", "gbrq", "zdjgName", "flxz")) + ("" if row["flxz"] else "未分类"))
    merged = merge_rows(lines[1:], *supplements())
    SNAPSHOT.write_text("\n".join([lines[0], *merged]) + "\n")


def supplements():
    return (SUPPLEMENT.read_text().splitlines()[1:], LAWTEXT.read_text().splitlines()[1:])


def merge_rows(base, additions, lawtext=()):
    records = {}
    for line in base:
        key, title, day, agency, category = line.split("\t")
        require(key not in records, f"重复索引号 {key}")
        records[key] = line
    for line in additions:
        cols = line.split("\t")
        require(len(cols) == 5, f"增补记录应为五列：{line[:40]}")
        key, title, day, agency, category = cols
        require(re.fullmatch(r"[a-f0-9]{32}", key) and title.strip() and category.strip(),
                f"增补记录格式无效 {key}")
        require(all(c == c.strip() for c in cols), f"增补记录字段含多余空白 {key}")
        if day:
            try:
                parsed = date.fromisoformat(day)
            except ValueError:
                parsed = None
            require(parsed and parsed.isoformat() == day, f"增补记录日期格式无效 {day} {key}")
        require(key not in records, f"重复索引号 {key}")
        records[key] = line
    for line in lawtext:
        key, title, day, agency, category = line.split("\t")
        require(re.fullmatch(r"[a-f0-9]{32}", key) and title and agency and category
                and date.fromisoformat(day).isoformat() == day, "lawtext 记录格式无效")
        require(key not in records, f"重复索引号 {key}")
        records[key] = line
    return [records[k] for k in sorted(records)]


def norm(s):
    return re.sub(r"[\s\u200b\ufeff]+", "", s)


def flk_id(link):
    url = urlsplit(link or "")
    if (url.scheme not in ("http", "https") or url.hostname != "flk.npc.gov.cn"
            or url.path.rstrip("/") != "/detail"):
        return None
    ids = parse_qs(url.query, keep_blank_values=True).get("id", [])
    require(len(ids) == 1 and re.fullmatch(r"[a-zA-Z0-9_-]+", ids[0]),
            f"国家法律法规数据库详情编号缺失或不唯一 {link}")
    return ids[0].lower()


def number_key(value):
    text = norm(unicodedata.normalize("NFKC", value))
    return re.sub(r"[〔【(\[]([0-9]{4})[〕】)\]]", r"〔\1〕", text)


def reference_index(docs, books):
    ids, official, numbers = defaultdict(set), defaultdict(set), defaultdict(set)
    for path, meta in docs.items():
        source = flk_id(meta["来源"])
        if source:
            ids[source].add(path)
            if is_official(meta):
                official[source].add(path)
        for field in ("官网链接", "数据库链接"):
            if hint := flk_id(meta.get(field)):
                ids[hint].add(path)
        if number := meta.get("文号"):
            key = number_key(number)
            if re.search(r"\d", key):
                numbers[key].add(path)
    for book in books:
        for entry in book["条目"]:
            for field in ("官网链接", "数据库链接"):
                if entry["路径"] and (hint := flk_id(entry.get(field))):
                    ids[hint].add(entry["路径"])

    def versions(paths):
        return " / ".join(sorted(docs[p]["版本编号"] for p in paths))

    for key, paths in sorted(official.items()):
        if len(paths) > 1:
            raise ValueError(f"官方原文重复使用国家法律法规数据库编号 {key}：{versions(paths)}")
    for label, groups in (("官网线索关联冲突", ids), ("文号重复，请核查", numbers)):
        for key, paths in sorted(groups.items()):
            if len(paths) > 1:
                print(label, key, versions(paths))
    return ids


def snapshot_rows():
    rows = SNAPSHOT.read_text().splitlines()[1:]
    additions, lawtext = supplements()
    extra_ids = {row.split("\t", 1)[0] for row in additions + lawtext}
    base = [row for row in rows if row.split("\t", 1)[0] not in extra_ids]
    require(rows == merge_rows(base, additions, lawtext), "请重建来源清单")
    return rows


def reconcile(docs, books):
    ids = reference_index(docs, books)
    dates, titles = defaultdict(set), set()
    for path, m in docs.items():
        name = norm(m["名称"])
        titles.add(name)
        dates[name, m["版本"]].add(path)
    for line in snapshot_rows():
        key, title, day, agency, category = line.split("\t")
        name = norm(title)
        same = dates.get((name, day), set())
        links = ids.get(key.lower(), set())
        if links:
            state = "编号关联" if len(links) == 1 and (not same or same == links) else "关联冲突"
        elif len(same) == 1:
            state = "同名同日"
        elif same:
            state = "同名歧义"
        elif not day:
            state = "日期待查"
        elif name in titles:
            state = "同名异日"
        else:
            state = "名称未匹配"
        yield state, title, day, agency, category, key


def build(docs, books, write):
    counts, gaps = Counter(), []
    for state, title, day, agency, category, key in reconcile(docs, books):
        counts[state] += 1
        if state not in ("编号关联", "同名同日"):
            gaps.append(f"| {state} | [{title}]({FLK}{key}) | {day or '未标'} | {agency} | {category} |")
    lines = ["文献编号\t版本日期\t日期依据\t当时名称\t校对状态\t正文路径"]
    for path, m in sorted(docs.items(), key=lambda item: item[1]["版本编号"]):
        lines.append("\t".join([m["文献编号"], m["版本"], m["日期依据"], m["名称"], m["校对状态"], path]))
    generated(ROOT / "馆藏版本.tsv", "\n".join(lines) + "\n", write)
    overview = ["# 全库历史版本对照", "",
                f"[馆藏版本清单](馆藏版本.tsv)覆盖 {len({m['文献编号'] for m in docs.values()})} 部文献、{len(docs)} 份版本正文，按文献编号和日期排列。大文件建议下载查看。",
                "", f"[外部清单](来源清单.tsv)按详情编号合并 [china-laws 固定快照]({UPSTREAM})、[法规索引增补](法规索引增补.tsv)和 [lawtext/laws 增补](lawtext增补.tsv)，共 {counts.total()} 条。"
                "不同编号可能指向同一版本。缺少的日期和机关保留空值。[来源和合并方法](../CONTRIBUTING.md#索引来源)见贡献指南。", "",
                "只将国家法律法规数据库详情编号或唯一的同名同日记录作为匹配线索，不据此判断效力、全文一致或历次版本齐全。",
                "", "本库可用通过、修订、批准等日期定位版本，上游使用公布日期。日期不同、标题异写或曾经更名都可能造成未匹配。"
                "下表需核对制定机关、题注和全文再决定是否增补，不能直接计为缺失版本。",
                "", " | ".join(f"{k} {v}" for k, v in sorted(counts.items())), "",
                f"## 待核对的索引记录（{len(gaps)} 条）", "",
                "| 原因 | 文献及官网线索 | 公布日期 | 制定机关 | 上游分类 |", "| --- | --- | --- | --- | --- |"]
    generated(ROOT / "README.md", "\n".join(overview + sorted(gaps)) + "\n", write)
    return counts.total(), len(gaps)


if __name__ == "__main__":
    import sys
    snapshot(Path(sys.argv[1]))
