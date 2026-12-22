# -*- coding: utf-8 -*-
"""批量同版官方原文的生产侧：取全文 → 组稿 → 本地预跑 CI 双闸 → 只交 PASS 集。

闸门直接复用 `automerge` 的 `npc_text` / `replacement` / `verify`，因此本脚本判
PASS 的每一份，CI 的 `automerge.py` 走的是同一份代码，不存在两套口径。

与历次一次性脚本的区别：

- 逐份记账：任何一份被拒都不中断整批，拒因全量落台账；
- 默认只读：仅 `--write` 才改语料；
- 只动 `replacement()` 允许的可变集（获取方式/获取日期/来源/校对状态/原来源）；
  需要改 `日期依据`、题名首段对不上、含附件或复杂排版的件一律计入拒因。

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
LEDGER_KEYS = ("路径", "类别", "题名", "版本", "编号", "结果", "阶段", "拒因",
               "题注日期数", "严格", "包含版本日期", "首日期等于版本", "末日期等于版本", "段数", "时延")

_last_request = [0.0]
_DOWNLOAD = automerge.download


def throttle(interval):
    """给 `automerge.download` 套一层出站间隔下限，保持闸门代码不变。"""

    def download(url):
        wait = interval - (time.monotonic() - _last_request[0])
        if wait > 0:
            time.sleep(wait)
        try:
            return _DOWNLOAD(url)
        finally:
            _last_request[0] = time.monotonic()

    automerge.download = download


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
    return "\n".join(out) + "\n"


def caption_flags(new_text, version):
    """题注日期形态诊断位；判据以 `replacement()` 为准，不在此处复刻。"""
    day = version.split("-")
    wanted = f"{day[0]}年{int(day[1])}月{int(day[2])}日"
    heading = strip_banner(new_text.split("\n---\n", 1)[1]).strip().split("\n", 1)[-1]
    dates = re.findall(r"\d{4}年\d{1,2}月\d{1,2}日",
                       re.sub(r"\s+", "", heading).split("第一条", 1)[0][:1500])
    return {"题注日期数": len(dates), "严格": dates == [wanted],
            "包含版本日期": wanted in dates, "首日期等于版本": dates[:1] == [wanted],
            "末日期等于版本": dates[-1:] == [wanted]}


def assess(path, meta, identifier, today, merge_lines, get_text, check):
    record = {"路径": str(path), "类别": meta["类别"], "题名": meta["名称"], "版本": meta["版本"],
              "编号": identifier[:8], "结果": "拒", "阶段": "组稿", "拒因": ""}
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
    parser.add_argument("--write", action="store_true", help="把 PASS 件写回语料")
    args = parser.parse_args()
    require(args.merge_lines >= 1, "--merge-lines 至少 1")
    require(not (args.write and args.command != "run"), "--write 仅 run 可用")

    root = Path(args.root).resolve()
    if args.command == "run":
        throttle(args.interval)
    get_text = functools.partial(fetch, retries=args.retries, interval=args.interval)
    wanted = None
    if args.ids_file:
        wanted = {line.strip() for line in Path(args.ids_file).read_text().splitlines() if line.strip()}

    rows, done = [], 0
    for path, meta, identifier in candidates(root, args.category):
        relative = str(path.relative_to(root))
        if wanted is not None and relative not in wanted:
            continue
        if args.limit and done >= args.limit:
            break
        done += 1
        if args.command == "plan":
            print(relative)
            continue
        start = time.monotonic()
        record, new_text = assess(path, meta, identifier, date.today().isoformat(),
                                  args.merge_lines, get_text, not args.no_verify)
        record["路径"] = relative
        record["时延"] = round(time.monotonic() - start, 2)
        rows.append(record)
        if new_text is not None and args.write:
            path.write_text(new_text)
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
                      "严格题注门": sum(1 for r in rows if r.get("严格")),
                      "包含版本日期": sum(1 for r in rows if r.get("包含版本日期"))},
                     ensure_ascii=False))
    if args.ledger:
        Path(args.ledger).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    if args.tsv:
        Path(args.tsv).write_text(
            "\t".join(LEDGER_KEYS) + "\n" +
            "".join("\t".join(str(row.get(key, "")) for key in LEDGER_KEYS) + "\n" for row in rows))


if __name__ == "__main__":
    main()
