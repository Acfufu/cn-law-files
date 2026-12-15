"""Public, per-record assignments for cross-checks and discrepancies."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from history import FLK
from versions import is_official, read_version, require

POOLS = {
    "V101": ("交叉核验", "lawtext 一致项", "核对同版题名、日期、首末条和附件，回填交叉比对依据。"),
    "D001": ("差异处理", "历史索引", "核对索引与馆藏名称、机关及日期，修正关联或补收缺文。"),
    "D002": ("差异处理", "lawtext 疑点", "对照固定快照和同版原件，检查定位、文字或附件差异。"),
    "D003": ("差异处理", "原件文字差异", "比对指定原件与馆藏，查明异文来源，必要时纠正转录。"),
}
RESULTS = Path("history/核对记录")
LAW = Path("history/lawtext比对.tsv")


def records(path):
    with path.open() as stream:
        next(stream)
        for line in stream:
            yield line.rstrip("\n").split("\t")


def ident(pool, key):
    return pool + "-" + hashlib.sha256(key.encode()).hexdigest()[:16]


def candidates(pools):
    if "D001" in pools:
        for line in Path("history/README.md").read_text().splitlines():
            if line.startswith("| ") and FLK in line:
                key = line.split(FLK)[1].split(")")[0]
                yield "D001", key, {"索引号": key, "线索": line, "依据": "history/README.md"}
    if not set(pools).intersection(("V101", "D002", "D003")):
        return
    paths = {v[0] + "@" + v[1]: v[-1] for v in records(Path("history/馆藏版本.tsv"))}
    if "D003" in pools:
        for book, reason, member, vid in records(Path("history/原件比对例外.tsv")):
            if reason == "文字差异" and vid in paths:
                yield "D003", book + "\t" + member, {
                    "书号": book, "定位": member, "版本编号": vid, "路径": paths[vid],
                    "依据": f"collections/{book}/book.json"}
    if not set(pools).intersection(("V101", "D002")):
        return
    for key, reason, vid in records(LAW):
        pool = "V101" if reason in ("文字一致", "仅题头或括号差异") else "D002"
        path = paths.get(vid)
        if not path:
            pool = "D002"
        if pool not in pools:
            continue
        if path and is_official(read_version(Path(path))[0]):
            continue
        yield pool, key, {"索引号": key, "官网线索": FLK + key, "比对结果": reason,
                          "版本编号": None if vid == "-" else vid, "路径": path, "依据": "history/交叉核对.md"}


def evidence(root=RESULTS):
    for path in root.glob("*.json"):
        data = json.loads(path.read_text())
        require(re.fullmatch(r"(V101|D00[123])-[0-9a-f]{16}", path.stem)
                and isinstance(data, dict) and data.get("任务号") == path.stem
                and all(isinstance(data.get(k), str) and data[k].strip()
                        for k in ("核对对象", "依据", "定位", "结论"))
                and ident(path.stem.split("-")[0], data["核对对象"]) == path.stem,
                f"核对记录无效 {path}")
        yield path.stem


def pending(pools):
    done = set(evidence())
    for pool, key, item in candidates(pools):
        code = ident(pool, key)
        if code not in done:
            yield {"任务号": code, "类型": POOLS[pool][0], "核对对象": key, **item,
                   "任务": POOLS[pool][2], "记录": str(RESULTS / (code + ".json"))}


def review_pools():
    counts = Counter(t["任务号"].split("-")[0] for t in pending(POOLS))
    return {key: {"类别": title, "任务类型": kind, "任务": task, "剩余": counts[key],
                  "进度": f"待处理 {counts[key]} 条"}
            for key, (kind, title, task) in POOLS.items()}
