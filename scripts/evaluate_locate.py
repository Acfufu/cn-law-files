"""P1 gold 评测：用外部条号引用测定位命中率（只读、不落盘、不判效力）。

gold JSONL 每行至少含 `title`，可选 `number` / `sub` / `expected` / `short_title` /
`quoted_title` / `group`；`number` 为空时只统计题名解析。
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import time

import locate


def require(ok, message):
    if not ok:
        raise ValueError(str(message))


def load_gold(path):
    rows = []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        require(isinstance(row.get("title"), str) and row["title"], f"gold 缺少 title：{line[:60]}")
        rows.append(row)
    return rows


def build_resolver(pool_rows):
    cache = {}

    def resolve(name, lookup=True):
        key = (name, lookup)
        if key not in cache:
            cache[key] = locate.resolve(name, pool_rows, lookup=lookup)
        return cache[key]

    return resolve


def parse_gold_number(number, sub=None):
    """gold 条号可为整数或 `第三条之二` 形式；sub 为 0/None 表示无。"""
    wanted_number, wanted_sub = locate.parse_number(number)
    if sub:
        wanted_sub = locate.parse_number(sub)[0]
    return wanted_number, wanted_sub


def evaluate(gold, pool_rows):
    docs = defaultdict(list)
    for row in pool_rows:
        docs[row["doc_id"]].append(row)
    for rows in docs.values():
        rows.sort(key=lambda row: row["version"], reverse=True)
    resolve = build_resolver(pool_rows)
    pool_ids = {row["doc_id"] for row in pool_rows}
    groups = defaultdict(lambda: Counter())
    misses = []
    start = time.monotonic()
    for item in gold:
        group = item.get("group") or "ungrouped"
        counter = groups[group]
        counter["rows"] += 1
        title = item["title"]
        pool_hits = resolve(title, lookup=False)
        if pool_hits:
            counter["title_pool"] += 1
        else:
            lookup_hits = resolve(title, lookup=True)
            in_pool = [pair for pair in lookup_hits if pair[0] in pool_ids]
            if in_pool:
                counter["title_lookup_in_pool"] += 1
                pool_hits = in_pool
            elif lookup_hits:
                counter["title_lookup_outside_pool"] += 1
            else:
                counter["title_unresolved"] += 1
        short = item.get("short_title")
        if short and resolve(short, lookup=False):
            counter["short_title_ok"] += 1
        elif short:
            counter["short_title_miss"] += 1
        quoted = item.get("quoted_title")
        if quoted:
            counter["quoted_present"] += 1
            if quoted != title:
                counter["quoted_differs"] += 1
            if resolve(quoted, lookup=False):
                counter["quoted_pool"] += 1
            elif resolve(quoted, lookup=True):
                counter["quoted_lookup"] += 1
            else:
                counter["quoted_unresolved"] += 1
                misses.append({"group": group, "title": title, "quoted_title": quoted,
                               "reason": "quoted_unresolved"})
        if len(pool_hits) > 1:
            counter["title_ambiguous"] += 1
            misses.append({"group": group, "title": title, "reason": "ambiguous",
                           "candidates": [pair[0] for pair in pool_hits]})
            continue
        if not pool_hits:
            misses.append({"group": group, "title": title, "reason": "unresolved"})
            continue
        doc_id = pool_hits[0][0]
        doc_rows = docs[doc_id]
        number = item.get("number")
        if number is None:
            counter["title_only"] += 1
            continue
        try:
            wanted_number, wanted_sub = parse_gold_number(number, item.get("sub"))
        except ValueError as error:
            counter["number_unparsable"] += 1
            misses.append({"group": group, "title": title, "number": number,
                           "reason": "number_unparsable", "error": str(error)})
            continue
        if locate.unit_by_number(doc_rows[0], wanted_number, wanted_sub):
            counter["number_latest"] += 1
        else:
            counter["number_missing"] += 1
            misses.append({"group": group, "title": title, "number": number, "sub": wanted_sub,
                           "reason": "number_missing", "version": doc_rows[0]["version"],
                           "versions": len(doc_rows)})
        if any(locate.unit_by_number(row, wanted_number, wanted_sub) for row in doc_rows):
            counter["number_any_version"] += 1
        expected = item.get("expected")
        if expected is not None:
            counter["expected_present"] += 1
            expected_number, expected_sub = parse_gold_number(expected)
            if locate.unit_by_number(doc_rows[0], expected_number, expected_sub):
                counter["expected_latest"] += 1
            else:
                misses.append({"group": group, "title": title, "number": expected,
                               "reason": "expected_missing", "version": doc_rows[0]["version"]})
    elapsed = time.monotonic() - start
    return groups, misses, elapsed


def with_rates(counts):
    def n(key):
        return counts.get(key, 0)

    rows = n("rows")
    numbered = n("number_latest") + n("number_missing") + n("number_unparsable")
    resolved = n("title_pool") + n("title_lookup_in_pool")
    short = n("short_title_ok") + n("short_title_miss")
    return {
        "title_resolved": resolved,
        "title_resolve_rate": round(resolved / rows, 4) if rows else None,
        "number_queries": numbered,
        "number_latest_rate": round(n("number_latest") / numbered, 4) if numbered else None,
        "number_any_version_rate": round(n("number_any_version") / numbered, 4) if numbered else None,
        "short_title_rate": round(n("short_title_ok") / short, 4) if short else None,
        "expected_rate": (round(n("expected_latest") / n("expected_present"), 4)
                          if n("expected_present") else None),
    }


def summarize(groups, misses, elapsed, gold_path, rows):
    total = Counter()
    for counter in groups.values():
        total.update(counter)
    by_group = {}
    for name, counter in sorted(groups.items()):
        by_group[name] = dict(counter)
        by_group[name].update(with_rates(by_group[name]))
    return {
        "gold": str(gold_path),
        "rows": rows,
        "elapsed_s": round(elapsed, 2),
        "queries_per_s": round(rows / elapsed, 1) if elapsed else None,
        "overall": dict(total, **with_rates(dict(total))),
        "by_group": by_group,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", required=True, help="gold JSONL 路径")
    parser.add_argument("--index", default=locate.INDEX.as_posix(),
                        help="条级索引（默认 .cache/law.sqlite，也兼容旧 JSONL）")
    parser.add_argument("--limit", type=int, help="只评前 N 行")
    parser.add_argument("--misses", type=int, default=10, help="输出前 N 条未命中样例")
    parser.add_argument("--out", help="结果写入文件（默认 stdout）")
    args = parser.parse_args()
    pool_rows = locate.load_rows(args.index)
    gold = load_gold(args.gold)
    if args.limit:
        gold = gold[:args.limit]
    groups, misses, elapsed = evaluate(gold, pool_rows)
    report = summarize(groups, misses, elapsed, args.gold, len(gold))
    report["misses"] = misses[:args.misses]
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()