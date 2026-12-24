# -*- coding: utf-8 -*-
"""批量同版官方原文的生产侧：取全文 → 组稿 → 本地预跑 CI 双闸 → 只交 PASS 集。

闸门直接复用 `automerge` 的 `npc_text` / `replacement` / `verify`，因此本脚本判
PASS 的每一份，CI 的 `automerge.py` 走的是同一份代码，不存在两套口径。

与历次一次性脚本的区别：

- 逐份记账：任何一份被拒都不中断整批，拒因全量落台账；
- 默认只读：仅 `--write` 才改语料；
- 只动 `replacement()` 允许的可变集（获取方式/获取日期/来源/校对状态/原来源）；
  题名首段对不上、含附件或复杂排版的件一律计入拒因。
  `日期依据` 为 文件名日期/上游标注日期 的件走「依据门」（口径 A′，用户定）：`check.py` 禁止
  「官方原文 × 弱依据」共存，所以晋升必须改写 日期依据 并补同名日期字段；本脚本按**官方题注里
  字面出现的动词**定标签（公布/发布→公布日期，修订→修订日期，修正→修正日期，批准→批准日期，
  通过→通过日期），不预测维护者历史写法。题注窗口与 `replacement()` 同源（去空白后取首条之前），
  事件片段止于下一个日期或括号/句读；推不出、片段里多个动词、或已有同名日期字段但取值不等于
  版本的，记「拒·依据门」交人工，且挡在 `verify()` 之前（省一半出站）。注意依据门改写的件过不了
  `replacement()` 的可变集白名单，不会进自动合并通道。

出站成本：抓取 2 请求/份，`verify()` 复核再 2 请求/份；`--no-verify` 只用于
摸底，PASS 集入库前必须带复核。

    python3 scripts/flk_batch.py plan --category 法律
    python3 scripts/flk_batch.py run --category 地方性法规 --limit 200 \
        --ledger /tmp/batch.json --tsv /tmp/batch.tsv
    python3 scripts/flk_batch.py run --ids-file pass.txt --write
"""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import functools
import json
from pathlib import Path
import re
import sys
import time

import automerge
from automerge import replacement, verify
from versions import banner, fields, is_official, require, strip_banner

FLK = re.compile(r"https://flk\.npc\.gov\.cn/detail\?id=([a-fA-F0-9]{32})")
# 只有传输类失败值得重试；结构性拒绝重跑还是同一个答案。
RETRYABLE = (OSError, KeyError, TimeoutError)
CATEGORIES = ("宪法", "法律", "行政法规", "监察法规", "司法解释", "地方性法规",
              "部门规章", "规范性文件")
LEDGER_KEYS = ("路径", "类别", "题名", "版本", "编号", "结果", "阶段", "拒因", "日期依据", "晋升依据", "题注依据原文",
               "题注日期数", "严格", "包含版本日期", "首日期等于版本", "末日期等于版本", "段数", "旧条号", "新条号", "时延",
               "出站请求", "缓存命中")

_last_request = [0.0]
CACHE_STATS = {"命中": 0, "出站": 0}


def throttle(interval):
    """给当前的出站函数套一层间隔下限，保持闸门代码不变。"""
    inner = automerge.download

    def download(url):
        wait = interval - (time.monotonic() - _last_request[0])
        if wait > 0:
            time.sleep(wait)
        try:
            return inner(url)
        finally:
            _last_request[0] = time.monotonic()

    automerge.download = download


def enable_cache(dirpath):
    """按 URL 缓存原始响应，供 `verify()` 复用同一次下载。

    必须在 `throttle()` 之后套：命中直接返回字节，不进节流分支，故缓存命中不付 sleep 成本；
    未命中才落到内层的「间隔 + 真实出站」。只缓存成功响应——失败若落盘，一次 TLS 重置
    会被固化成永久拒件。判定语义不变：CI 侧 `verify()` 仍独立重下重验。
    """
    root = Path(dirpath)
    root.mkdir(parents=True, exist_ok=True)
    inner = automerge.download

    def download(url):
        path = root / hashlib.sha256(url.encode("utf-8")).hexdigest()
        if path.exists():
            CACHE_STATS["命中"] += 1
            return path.read_bytes()
        CACHE_STATS["出站"] += 1  # 失败也算付过一次额度，否则配额会低报
        data = inner(url)
        path.write_bytes(data)
        return data

    automerge.download = download
    return root


def fetch(identifier, retries, interval):
    for attempt in range(retries + 1):
        try:
            return automerge.npc_text(identifier)
        except RETRYABLE:
            if attempt == retries:
                raise
            time.sleep(interval * (attempt + 1))


def candidates(root, categories=None):
    pools = set(categories or CATEGORIES)
    for path in sorted(Path(root).glob("corpus/*/**/versions/*.md")):
        text = path.read_text()
        if not text.startswith("---\n") or "\n---\n" not in text:
            continue
        meta = fields(text.split("\n---\n", 1)[0][4:])
        if is_official(meta) or meta.get("类别") not in pools:
            continue
        match = FLK.fullmatch((meta.get("官网链接") or "").strip())
        if match:
            yield path, meta, match[1]


def split_title(paragraphs, name, merge_lines):
    """对齐官方全文首段与馆藏题名：只接受前 N 段拼接后逐字相等，不做模糊合并。"""
    for taken in range(1, max(1, merge_lines) + 1):
        if "".join(paragraphs[:taken]).strip() == name.strip():
            return taken, paragraphs[taken:]
    return None


def draft(old_text, meta, identifier, today, merge_lines, get_text):
    header, _ = old_text.split("\n---\n", 1)
    require(header.startswith("---\n"), "缺少版本信息")
    url = (meta.get("官网链接") or "").strip()
    require(FLK.fullmatch(url), "缺少国家法律法规数据库线索")
    text = get_text(identifier)
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    require(paragraphs, "官方全文为空")
    merged = split_title(paragraphs, meta["名称"], merge_lines)
    require(merged, f"前 {merge_lines} 段拼不出馆藏题名：{paragraphs[0][:60]}")
    taken, rest = merged
    updates = {"校对状态": "机器校验", "来源": url, "获取方式": "官方原文",
               "原来源": meta.get("来源", ""), "获取日期": today}
    fields_text = rewrite(header[4:], updates)
    new_meta = fields(fields_text)
    body = "\n\n".join(rest)
    return ("---\n" + fields_text + "\n---\n\n# " + meta["名称"] + "\n\n" +
            banner(new_meta) + "\n\n" + body + "\n"), taken


def rewrite(header_text, updates):
    """按原字段顺序就地替换，缺失的可变字段接到尾部。"""
    out, applied = [], set()
    for line in header_text.rstrip("\n").split("\n"):
        key, value = line.split(": ", 1)
        if key in updates:
            applied.add(key)
            out.append(f'{key}: {json.dumps(updates[key], ensure_ascii=False)}')
        else:
            out.append(line)
    out.extend(f'{key}: {json.dumps(value, ensure_ascii=False)}'
               for key, value in updates.items() if key not in applied)
    # 不带结尾换行：调用方以 `字段文本 + "\n---\n"` 收尾，多一个换行会在闭合分隔符前留空行，
    # `law/body.py` 的严格解析随即报「元数据键无效」，条目进不了条号索引。
    return "\n".join(out)


HEAD_NUM = re.compile(r"(?m)^第[一二三四五六七八九十百千万零〇]+[\s　]*条")


def head_count(old_text, new_text):
    """新旧正文的行首条号数：条级检索的锚点数量，也是软换行塌陷的量尺。"""
    def count(text):
        return len(HEAD_NUM.findall(strip_banner(text.split("\n---\n", 1)[1])))
    return count(old_text), count(new_text)


def caption_window(text):
    """与 `replacement()` 逐字同源的题注窗口：去空白、截到首条前、限 1500 字。"""
    body = strip_banner(text.split("\n---\n", 1)[1])
    heading = automerge.compact(body.strip().split("\n", 1)[-1])
    return heading.split("第一条", 1)[0][:1500]


def caption_flags(new_text, version):
    """题注日期形态诊断位；判据以 `replacement()` 为准，不在此处复刻。"""
    day = version.split("-")
    wanted = f"{day[0]}年{int(day[1])}月{int(day[2])}日"
    dates = re.findall(r"\d{4}年\d{1,2}月\d{1,2}日", caption_window(new_text))
    return {"题注日期数": len(dates), "严格": dates == [wanted],
            "包含版本日期": wanted in dates, "首日期等于版本": dates[:1] == [wanted],
            "末日期等于版本": dates[-1:] == [wanted]}


TRANSPORT_RE = re.compile(r"^(URLError|TimeoutError|ConnectionResetError|RemoteDisconnected|ssl\.|OSError)")

# `check.py` 要求 日期依据 为这两类的件保持「待核验 + 非官方原文」，晋升就必须改写 日期依据；
# 而 `replacement()` 把它列为不可变字段。口径（A′，2026-12-23 定）：按官方题注里字面出现的
# 动词定标签，逐件留证，推不出的不入批、交人工。
CONFLICTING_DATE_BASES = ("文件名日期", "上游标注日期")
BASIS_VERBS = (("公布", "公布日期"), ("发布", "公布日期"), ("修订", "修订日期"),
               ("修正", "修正日期"), ("批准", "批准日期"), ("通过", "通过日期"))
# 片段止于下一个日期或括号/句读，避免把后一日期的动词算到本日期头上。
CAPTION_STOP_RE = re.compile(r"\d{4}年\d{1,2}月\d{1,2}日|[。；;）)]")


def caption_clause(text, version):
    """题注窗口内版本日所属事件片段；与题注门同窗口，软换行折行不挡动词。"""
    heading = caption_window(text)
    day = version.split("-")
    wanted = f"{day[0]}年{int(day[1])}月{int(day[2])}日"
    if wanted not in heading:
        return "", wanted
    start = heading.index(wanted)
    rest = heading[start + len(wanted):]
    boundary = CAPTION_STOP_RE.search(rest)
    stop = start + len(wanted) + (boundary.start() if boundary else len(rest))
    return heading[start:stop], wanted


def promote_basis(new_text, meta):
    """按题注字面动词推 日期依据；返回 (标签, 小句) 或 (None, 拒因)。"""
    clause, wanted = caption_clause(new_text, meta["版本"])
    if not clause:
        return None, f"题注内找不到版本日 {wanted}，需人工定日期依据"
    labels = {label for verb, label in BASIS_VERBS if verb in clause}
    if not labels:
        return None, f"题注小句无公布/修订/修正/通过/批准字样，需人工定日期依据：{clause[:60]}"
    if len(labels) > 1:
        return None, f"题注小句含多个日期动词 {sorted(labels)}，需人工定日期依据：{clause[:60]}"
    label = labels.pop()
    if meta.get(label) and meta[label] != meta["版本"]:
        return None, f'已有 {label}: "{meta[label]}" ≠ 版本 {meta["版本"]}，不覆盖既有日期字段'
    return label, clause


def apply_basis(text, label, version):
    """就地替换 日期依据 并补同名日期字段（`versions.py` 要求该字段值等于版本）。"""
    header, rest = text.split("\n---\n", 1)
    return ("---\n" + rewrite(header[4:], {"日期依据": label, label: version}) + "\n---\n" + rest)


def retryable(row):
    """抓取/复核阶段的传输类异常是偶发，续跑时重试；PASS 与题注门、组稿确定性判据跳过。"""
    return row.get("阶段") in ("组稿", "复核") and bool(TRANSPORT_RE.match(row.get("拒因") or ""))


def assess(path, meta, identifier, today, merge_lines, get_text, check):
    record = {"路径": str(path), "类别": meta["类别"], "题名": meta["名称"], "版本": meta["版本"],
              "编号": identifier[:8], "结果": "拒", "阶段": "组稿", "拒因": "",
              "日期依据": meta.get("日期依据", ""), "晋升依据": "", "题注依据原文": ""}
    try:
        new_text, taken = draft(path.read_text(), meta, identifier, today, merge_lines, get_text)
    except Exception as error:  # noqa: BLE001 - 拒因全量记账，不中断整批
        record["拒因"] = f"{type(error).__name__}: {str(error)[:200]}"
        return record, None
    record["段数"] = taken
    try:
        replacement(path.read_text(), new_text)
    except ValueError as error:
        record["阶段"] = "题注门"
        record["拒因"] = str(error)
        record.update(caption_flags(new_text, meta["版本"]))
        return record, None
    old_heads, new_heads = head_count(path.read_text(), new_text)
    record["旧条号"], record["新条号"] = old_heads, new_heads
    if new_heads < old_heads:
        record["阶段"] = "结构门"
        record["拒因"] = f"行首条号 {old_heads} → {new_heads}，条级结构塌陷（疑软换行丢失）"
        record.update(caption_flags(new_text, meta["版本"]))
        return record, None
    if meta.get("日期依据") in CONFLICTING_DATE_BASES:
        label, detail = promote_basis(new_text, meta)
        if label is None:
            record["阶段"] = "依据门"
            record["拒因"] = detail
            record.update(caption_flags(new_text, meta["版本"]))
            return record, None
        record["晋升依据"] = label
        record["题注依据原文"] = detail
        new_text = apply_basis(new_text, label, meta["版本"])
    record["阶段"] = "复核"
    if check:
        try:
            verify(new_text)
        except Exception as error:  # noqa: BLE001
            record["拒因"] = f"{type(error).__name__}: {str(error)[:200]}"
            return record, None
    record["结果"] = "PASS"
    record["拒因"] = ""
    record.update(caption_flags(new_text, meta["版本"]))
    return record, new_text


def install_hooks(interval, cache=None):
    """出站层装配：节流在外、缓存在内，命中直接回字节，不进节流分支。"""
    throttle(interval)
    if cache:
        enable_cache(cache)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("plan", "run"))
    parser.add_argument("--root", default=".", help="仓库根目录")
    parser.add_argument("--category", action="append", choices=CATEGORIES)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--ids-file", help="仅处理清单内路径（每行一个 corpus 相对路径）")
    parser.add_argument("--ledger", help="台账 JSON 输出路径")
    parser.add_argument("--tsv", help="台账 TSV 输出路径")
    parser.add_argument("--interval", type=float, default=2.0, help="出站请求间隔下限")
    parser.add_argument("--retries", type=int, default=1, help="传输类失败的额外重试次数")
    parser.add_argument("--merge-lines", type=int, default=3, help="允许前 N 段拼成题名")
    parser.add_argument("--no-verify", action="store_true", help="跳过逐字节复核（仅摸底用）")
    parser.add_argument("--resume", action="store_true",
                        help="沿用已有台账，跳过已记录路径（长批次被中断后可续跑）")
    parser.add_argument("--write", action="store_true", help="把 PASS 件写回语料")
    parser.add_argument("--cache", help="按 URL 缓存原始响应的目录（verify() 复用同一次下载；不缓存失败）")
    args = parser.parse_args()
    require(args.merge_lines >= 1, "--merge-lines 至少 1")
    require(not (args.write and args.command != "run"), "--write 仅 run 可用")

    root = Path(args.root).resolve()
    if args.command == "run":
        install_hooks(args.interval, args.cache)
    get_text = functools.partial(fetch, retries=args.retries, interval=args.interval)
    wanted = None
    if args.ids_file:
        wanted = {line.strip() for line in Path(args.ids_file).read_text().splitlines() if line.strip()}

    rows, done = [], 0
    seen = set()
    if args.resume:
        require(args.ledger, "--resume 需要 --ledger")
        if Path(args.ledger).exists():
            rows = json.loads(Path(args.ledger).read_text())
            seen = {row.get("路径") for row in rows if not retryable(row)}

    def save():
        if args.ledger:
            Path(args.ledger).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
        if args.tsv:
            Path(args.tsv).write_text(
                "\t".join(LEDGER_KEYS) + "\n" +
                "".join("\t".join(str(row.get(key, "")) for key in LEDGER_KEYS) + "\n" for row in rows))

    for path, meta, identifier in candidates(root, args.category):
        relative = str(path.relative_to(root))
        if wanted is not None and relative not in wanted:
            continue
        if relative in seen:
            continue
        if args.limit and done >= args.limit:
            break
        done += 1
        if args.command == "plan":
            print(relative)
            continue
        start = time.monotonic()
        out0, hit0 = CACHE_STATS["出站"], CACHE_STATS["命中"]
        record, new_text = assess(path, meta, identifier, date.today().isoformat(),
                                  args.merge_lines, get_text, not args.no_verify)
        record["路径"] = relative
        record["时延"] = round(time.monotonic() - start, 2)
        record["出站请求"] = CACHE_STATS["出站"] - out0
        record["缓存命中"] = CACHE_STATS["命中"] - hit0
        rows[:] = [row for row in rows if row.get("路径") != relative]
        rows.append(record)
        seen.add(relative)
        if new_text is not None and args.write:
            path.write_text(new_text)
        save()
        mark = record["结果"] if record["结果"] == "PASS" else f"{record['结果']}·{record['阶段']}"
        print(f"{mark} {record['类别']} {record['题名'][:26]} {record['版本']}"
              f"{' · ' + record['拒因'][:70] if record['拒因'] else ''}", flush=True)

    if args.command == "plan":
        print(f"可直取候选 {done} 份", file=sys.stderr)
        return
    counts = {}
    for row in rows:
        key = row["结果"] if row["结果"] == "PASS" else row["阶段"]
        counts[key] = counts.get(key, 0) + 1
    print(json.dumps({"处理": len(rows), "计数": counts,
                      "出站请求": sum(r.get("出站请求", 0) for r in rows),
                      "缓存命中": sum(r.get("缓存命中", 0) for r in rows),
                      "严格题注门": sum(1 for r in rows if r.get("严格")),
                      "包含版本日期": sum(1 for r in rows if r.get("包含版本日期"))},
                     ensure_ascii=False))
    save()


if __name__ == "__main__":
    main()
