"""Generate collection coverage from exact document and version identifiers."""
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlsplit

from versions import CODES, doc_id, generated, require

BOARD = "https://github.com/orgs/lean-cn-law/projects/3/views/2"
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


def build(docs, write=False):
    tasks = catalog()
    paths = {m["版本编号"]: path for path, m in docs.items()}
    actual = set(paths)
    plan = {key for t in tasks.values() for extra in (False, True) for key, _ in targets(t, extra)}
    matched = {paths[k] for k in actual & plan if docs[paths[k]]["获取方式"] == "官方原文"}
    metrics = counts(tasks.values(), actual)
    total = len(docs)
    official = sum(m["获取方式"] == "官方原文" for m in docs.values())
    n = len({m["文献编号"] for m in docs.values()})
    rows = ["| 收集指标 | 进度 |", "| --- | --- |"]
    for title, pair in zip(["目标文献至少一版", "已知全文版本", "独立修正案及决议", "全库官方来源"],
                           [*metrics, (official, total)]):
        rows.append(f"| {title} | {bar(*pair)} |")
    intro = f"全库共 **{n}** 部文献、**{total}** 份版本正文。前三项只统计已列入[目标目录](REGISTRY.md)的任务。覆盖数包含待核验版本，官方来源率只统计直接收录的官方原文。"
    summary = [intro, "", *rows, "", f"[查看进度与缺口](DASHBOARD.md) · [法律文献看板（需授权）]({BOARD}) · [浏览已收录正文](corpus/INDEX.md)"]
    home = Path("README.md")
    text = home.read_text()
    require(text.count(START) == text.count(END) == 1 and text.index(START) < text.index(END), home)
    generated(home, text.split(START)[0]+START+"\n"+"\n".join(summary)+"\n"+END+text.split(END)[1], write)
    dash = ["# 文献收集进度", "", *summary, "", "## 分项进度", "",
            "| 范围 | 至少一版 | 全文版本 | 独立文件 |", "| --- | --- | --- | --- |"]
    for field in ("优先级", "类别"):
        for value in sorted({t[field] for t in tasks.values()}):
            group = [t for t in tasks.values() if t[field] == value]
            dash.append(f"| {value} | " + " | ".join(bar(*p) for p in counts(group, actual)) + " |")
    dash.extend(["", "## 已入库版本分布", "", "没有明确目标的类别仅列数量。", "", "| 类别 | 独立文献 | 版本正文 |", "| --- | ---: | ---: |"])
    totals = Counter(m["类别"] for m in docs.values())
    for cat in CODES:
        keys = {m["文献编号"] for m in docs.values() if m["类别"] == cat}
        dash.append(f"| {cat} | {len(keys)} | {totals[cat]} |")
    dash.extend(["", "## 尚缺全文的版本", "", "按收集优先级排列。修正案与修正后的完整文本分开计算。", ""])
    reg = ["# 法律文献总目录", "", f"[进度仪表盘](DASHBOARD.md) · [法律文献看板（需授权）]({BOARD}) · [全库文献索引](corpus/INDEX.md)",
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
                if key in actual and docs[paths[key]]["校对状态"] == "待核验":
                    link += "（待核验）"
                details.append(f"| {entry['日期']} | {entry.get('名称','全文')} | {link} | [核对依据]({entry['依据']}) |")
    if metrics[1][0] == metrics[1][1]:
        dash.append("已覆盖当前清单中所有全文版本。")
    generated(Path("REGISTRY.md"), "\n".join(reg+details)+"\n", write)
    generated(Path("DASHBOARD.md"), "\n".join(dash)+"\n", write)
    return matched
