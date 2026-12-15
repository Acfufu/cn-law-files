"""Public, per-record assignments for cross-checks and discrepancies."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
import re

from history import FLK
from crosscheck import MATCHES, VERIFIED
from versions import is_official, read_version, require, title_key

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


GAPS = {
    "D004": ("差异处理", "目录同名或异写", "核对题名、机关和日期，复用同版或补收缺版，更新各书对应条目。"),
    "D005": ("差异处理", "目录缺文", "查重并核对同版官方全文，补入馆藏，回填所有同版书目。"),
    "D006": ("差异处理", "目录日期待核实", "查表列来源及文号，确认版本日期后关联或补收正文，不推测日期。"),
}
POOLS.update(GAPS)


def gap_candidates(root=Path("collections"), catalog=Path("history/馆藏版本.tsv"),
                   snapshot=Path("history/拆目核对-20261215.tsv")):
    dates = defaultdict(set)
    for _, day, _, title, _, _ in records(catalog):
        dates[title_key(title)].add(day)
    hints = {(title, day): hint for status, title, day, _, _, hint in records(snapshot)
             if status == "异写待辨"}
    groups = {}
    for path in sorted(root.glob("B*/book.json")):
        data = json.loads(path.read_text())
        if data["类型"] != "待整理":
            continue
        for entry in data["条目"]:
            if entry["路径"]:
                continue
            title, day = entry["名称"], entry["版本"]
            name = title_key(title)
            key = name + "\t" + day
            hint = hints.get((title, day))
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
                pool = "D006"
                key += "\t" + data["书号"] + "\t" + entry["定位"]
            else:
                pool = "D004" if name in dates or hint else "D005"
            item = groups.setdefault((pool, key), {"名称": title, "版本": day, "引用": []})
            if name in dates:
                item["同名日期"] = sorted(dates[name])
            if hint:
                item["异写线索"] = hint
            ref = {"书号": data["书号"], "书目": str(path), "定位": entry["定位"]}
            if entry.get("表列来源"):
                ref["表列来源"] = entry["表列来源"]
            proof = entry.get("缺版依据")
            if (isinstance(proof, dict) and proof.get("题名") == title and proof.get("日期") == day
                    and isinstance(proof.get("说明"), str) and proof["说明"].strip()
                    and isinstance(proof.get("来源"), str)):
                source = urlsplit(proof["来源"])
                if source.scheme in ("https", "http") and (source.hostname or "").endswith(".gov.cn"):
                    ref["缺版依据"] = proof
            item["引用"].append(ref)
    for (pool, key), item in groups.items():
        # A confirmed missing edition still needs a text. Recheck once that date appears.
        if (pool == "D004" and item.get("同名日期") and item["版本"] not in item["同名日期"]
                and not item.get("异写线索") and all("缺版依据" in ref for ref in item["引用"])):
            pool = "D005"
        yield pool, key, item


def proofs(path=VERIFIED):
    result = {}
    for key, reason, vid, digest in records(path):
        require(re.fullmatch("[a-f0-9]{32}", key) and key not in result
                and reason in MATCHES and "@" in vid and re.fullmatch("[a-f0-9]{64}", digest),
                f"比对凭据无效 {key}")
        result[key] = (reason, vid, digest)
    return result


def candidates(pools):
    if GAPS.keys() & set(pools):
        yield from (row for row in gap_candidates() if row[0] in pools)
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
    verified = proofs()
    for key, reason, vid in records(LAW):
        pool = "V101" if reason in MATCHES else "D002"
        path = paths.get(vid)
        if not path:
            pool = "D002"
        if pool not in pools:
            continue
        if path and is_official(read_version(Path(path))[0]):
            continue
        if pool == "V101" and key in verified:
            if verified[key] == (reason, vid, hashlib.sha256(Path(path).read_bytes()).hexdigest()):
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
        if pool in GAPS:
            yield {"任务号": code, "类型": POOLS[pool][0], **item, "任务": POOLS[pool][2]}
        elif code not in done:
            yield {"任务号": code, "类型": POOLS[pool][0], "核对对象": key, **item,
                   "任务": POOLS[pool][2], "记录": str(RESULTS / (code + ".json"))}


def review_pools():
    counts = Counter(t["任务号"].split("-")[0] for t in pending(POOLS))
    return {key: {"类别": title, "任务类型": kind, "任务": task, "剩余": counts[key],
                  "进度": f"待处理 {counts[key]} 条"}
            for key, (kind, title, task) in POOLS.items()}
