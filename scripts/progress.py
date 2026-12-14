"""Generate collection coverage from exact document and version identifiers."""
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlsplit

import history
from versions import CODES, is_official, doc_id, generated, require

BOARD = "https://github.com/orgs/lean-cn-law/projects/2/views/3"
START, END = "<!-- coverage:start -->", "<!-- coverage:end -->"


def targets(task, extra=False):
    for item in task["独立文件" if extra else "已知版本"]:
        key = item["文献编号"] if extra else task["文献编号"]
        yield key + "@" + item["日期"], item


def catalog(root=Path("registry")):
    tasks, ids, versions = {}, set(), set()
    for path in sorted(root.rglob("*.json")):
        task = json.loads(path.read_text())
        key, code = task["文献编号"], task["任务"]
        require(key == doc_id(task["类别"], task.get("首次正式名称", task["名称"]), task.get("同名机关")), path)
        require(key not in ids and code not in tasks and re.fullmatch(r"L\d{3,}", code), path)
        require(task["优先级"] in ("P0", "P1", "P2") and task["已知版本"], path)
        require(urlsplit(task["目录依据"]).hostname, path)
        ids.add(key)
        for extra in (False, True):
            for vid, item in targets(task, extra):
                require(date.fromisoformat(item["日期"]).isoformat() == item["日期"], path)
                require(vid not in versions and urlsplit(item["依据"]).hostname, f"重复版本或依据错误 {vid}")
                if extra:
                    require(item["文献编号"] == doc_id(task["类别"], item["名称"]), path)
                versions.add(vid)
        tasks[code] = task
    require(tasks, "目标目录为空")
    return dict(sorted(tasks.items(), key=lambda pair: (pair[1]["优先级"], pair[0])))


def counts(tasks, actual):
    main, extra = set(), set()
    for task in tasks:
        main.update(k for k, _ in targets(task))
        extra.update(k for k, _ in targets(task, True))
    keys = lambda s: {v.rsplit("@", 1)[0] for v in s}
    return [(len(keys(main & actual)), len(keys(main))),
            (len(main & actual), len(main)), (len(extra & actual), len(extra))]


def bar(done, total):
    if not total:
        return "—"
    blocks = 10 * done // total
    value = f"{done/total:.1%}" if done != total else "100%"
    return f"`{'█'*blocks}{'░'*(10-blocks)}` **{value}** · {done}/{total}"


def book_counts(books, docs):
    result = Counter()
    details = []
    for book in books:
        if book["类型"] in ("重复", "附件"):
            continue
        result["原件"] += 1
        entries = book["条目"]
        total = len(entries)
        mapped = [docs[e["路径"]] for e in entries if e["路径"]]
        checked = sum(is_official(m) for m in mapped)
        if total:
            result["有清单"] += 1
            result["条目"] += total
            result["关联"] += len(mapped)
            result["官方原文"] += checked
            result["完整"] += len(mapped) == total
            result["全部官方"] += checked == total
            state = "已退出" if "退出记录" in book else "在库"
            key = book["书号"]
            details.append(f"| [{key}](collections/{key}/book.json) | {total} | {len(mapped)} | {checked} | {state} |")
        elif book["类型"] == "待检查":
            result["待检查"] += 1
    return result, details


def build(docs, write, books):
    tasks = catalog()
    paths = {m["版本编号"]: path for path, m in docs.items()}
    actual = set(paths)
    plan = {key for t in tasks.values() for extra in (False, True) for key, _ in targets(t, extra)}
    matched = {paths[k] for k in actual & plan if is_official(docs[paths[k]])}
    metrics = counts(tasks.values(), actual)
    total = len(docs)
    official = sum(is_official(m) for m in docs.values())
    n = len({m["文献编号"] for m in docs.values()})
    hints = sum(bool(m.get("官网链接")) for m in docs.values() if not is_official(m))
    external, gaps = history.build(docs, books, write)
    raw, details_raw = book_counts(books, docs)
    retired = [b["退出记录"] for b in books if "退出记录" in b]
    rows = ["| 收集指标 | 进度 |", "| --- | --- |"]
    for title, pair in [
        ("目标文献至少一版", metrics[0]), ("已知全文版本", metrics[1]), ("独立修正案及决议", metrics[2]),
        ("目标清单官方原文", (len(matched), len(plan))), ("全库官方原文", (official, total)),
        ("原件已建立清单", (raw["有清单"], raw["原件"])),
        ("原件已全部关联正文", (raw["完整"], raw["原件"])),
        ("原件全部关联官方原文", (raw["全部官方"], raw["原件"])),
    ]:
        rows.append(f"| {title} | {bar(*pair)} |")
    intro = f"全库共 **{n}** 部文献、**{total}** 份版本正文。前四项限[目标目录](REGISTRY.md)。全库尚有 **{total-official}** 份已收录版本待补官方原文，其中 {hints} 份有官网线索，[历史清单](history/README.md)另有 **{gaps}** 条外部记录需辨别。"
    summary = [intro, "", *rows, "", f"[查看进度与缺口](DASHBOARD.md) · [社区任务看板]({BOARD}) · [浏览已收录正文](corpus/INDEX.md)"]
    home = Path("README.md")
    text = home.read_text()
    require(text.count(START) == text.count(END) == 1 and text.index(START) < text.index(END), home)
    generated(home, text.split(START)[0]+START+"\n"+"\n".join(summary)+"\n"+END+text.split(END)[1], write)
    pending = len(plan & actual) - len(matched)
    dash = ["# 文献收集进度", "", *summary, "", "## 历史版本与官方来源", "",
            f"目标清单共有 {len(plan)} 个版本及独立文件，缺 {len(plan - actual)} 份，已收录但待补官方原文 {pending} 份。"
            f"全库另与 {external} 条外部索引比对，[查看 {gaps} 条待核对记录](history/README.md)。外部清单不覆盖全部历史沿革。",
            "", "按版本编号去重。仅直接取自同版官方全文的正文计入官方原文。官网线索、校对状态和原包比对结果单独保留。",
            "", "## 原件整理", "",
            f"累计 {len(books)} 份原件，扣除附件和重复件后共 {raw['原件']} 份。"
            f"已有清单 {raw['有清单']} 份，尚未拆目 {raw['原件']-raw['有清单']-raw['待检查']} 份，待检查 {raw['待检查']} 份。"
            f"已拆目条目中 {raw['关联']}/{raw['条目']} 已关联，{raw['官方原文']} 条关联官方原文。同一版本在多本书出现时逐条统计。",
            "", f"当前 LFS 原件 {len(books)-len(retired)} 份，已退出 {len(retired)} 份，当前树减少 {sum(r['字节'] for r in retired):,} 字节。"
            "[退出规则及批量比对结果](history/原件核对.md)记录检查范围。历史 LFS 配额另计。",
            "", "| 书号 | 条目 | 已关联 | 官方原文 | 原件 |", "| --- | ---: | ---: | ---: | --- |", *details_raw,
            "", "## 分项进度", "", "| 范围 | 至少一版 | 全文版本 | 独立文件 |", "| --- | --- | --- | --- |"]
    for field in ("优先级", "类别"):
        for value in sorted({t[field] for t in tasks.values()}):
            group = [t for t in tasks.values() if t[field] == value]
            dash.append(f"| {value} | " + " | ".join(bar(*p) for p in counts(group, actual)) + " |")
    dash.extend(["", "## 已入库版本分布", "", "没有明确目标的类别仅列数量。", "", "| 类别 | 独立文献 | 版本正文 | 官方原文 | 待补官方原文 |", "| --- | ---: | ---: | ---: | ---: |"])
    totals = Counter(m["类别"] for m in docs.values())
    for cat in CODES:
        keys = {m["文献编号"] for m in docs.values() if m["类别"] == cat}
        done = sum(m["类别"] == cat and is_official(m) for m in docs.values())
        dash.append(f"| {cat} | {len(keys)} | {totals[cat]} | {done} | {totals[cat]-done} |")
    dash.extend(["", "## 尚缺全文的版本", "", "按收集优先级排列。修正案与修正后的完整文本分开计算。", ""])
    reg = ["# 法律文献总目录", "", f"[进度仪表盘](DASHBOARD.md) · [社区任务看板]({BOARD}) · [全库文献索引](corpus/INDEX.md)",
           "", "下表是已建立版本清单的收集目标。未列入计划的馆藏仍可从全库索引查阅。日期依据见各项来源，未收录的版本不据修正案自行拼接。", "",
           "| 任务 | 文献 | 优先级 | 全文版本 | 独立文件 |", "| --- | --- | --- | --- | --- |"]
    details = []
    for code, task in tasks.items():
        name = task["名称"]
        _, full, extra = counts([task], actual)
        reg.append(f"| [{code}](#{code.lower()}) | {name} | {task['优先级']} | {bar(*full)} | {bar(*extra)} |")
        missing = [v["日期"] for k, v in targets(task) if k not in actual]
        if missing:
            dash.append(f"- [{name}](REGISTRY.md#{code.lower()}) · " + "、".join(missing))
        details.extend(["", f"## {code}", "", f"**{name}** · {task['部门']} · [目录依据]({task['目录依据']})", "",
                        "| 日期 | 对象 | 收录情况 | 来源 |", "| --- | --- | --- | --- |"])
        for is_extra in (False, True):
            for key, entry in targets(task, is_extra):
                link = f"[查阅正文]({quote(paths[key])})" if key in paths else "待收录"
                if key in actual and paths[key] not in matched:
                    link += "（待补官方原文）"
                details.append(f"| {entry['日期']} | {entry.get('名称','全文')} | {link} | [核对依据]({entry['依据']}) |")
    if metrics[1][0] == metrics[1][1]:
        dash.append("已覆盖当前清单中所有全文版本。")
    dash.extend(["", "## 目标清单中待补官方原文的版本", "",
                 "优先从[社区任务看板](" + BOARD + ")选择同版官方全文。链接指向当前收录稿。", ""])
    for vid in sorted(plan & actual):
        path = paths[vid]
        if path not in matched:
            dash.append(f"- [{docs[path]['名称']} · {docs[path]['版本']}]({quote(path)})")
    if not pending:
        dash.append("已收录的目标版本均有官方原文。")
    generated(Path("REGISTRY.md"), "\n".join(reg+details)+"\n", write)
    generated(Path("DASHBOARD.md"), "\n".join(dash)+"\n", write)
    return matched
