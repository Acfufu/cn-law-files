"""Article-level locator index for the official-text pool and the #1923 pilot drop."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from law.articles import ARTICLE, LAYERS, cn_number as cn_number, slice_units
from versions import CODES, read_version, require, title_key

DIST = Path("dist")
SNAPSHOT = DIST / "main_manifest.snapshot.json"
SNAPSHOT_COMMIT = "00617423680fa278882e2138b1cf29118e70a9a8"
SNAPSHOT_SHA256 = "a2a77c74af428d427c5b4ab6efd63640b3736e860b6acbaef7d8846ee231ce65"
SNAPSHOT_DATE = "2026-12-15"
POOL_METHOD = "官方原文"
POOL_VERIFIED = ("机器校验",)
# 池内类别分级：未列出的类别只进版本级 lock，避免批量导入的规章把条级地址一次性带进生成物
TIER_DETAIL = ("宪法", "法律", "行政法规", "监察法规", "司法解释", "规范性文件", "地方性法规")
PILOT_VERSION = "CN-SFJS-最高人民法院关于适用行政诉讼起诉期限若干问题的解释@2026-04-30"
PILOT_ID = "admin_litigation_filing_period_interp"
PILOT_ENTRY = {
    "department": "Procedural",
    "title_en": "SPC Interpretation on Several Issues Concerning the Application of the Time Limit for Filing Administrative Lawsuits",
    "enacted_date": "2026-01-12",
    "amended_date": "2026-01-12",
    "effective_date": "2026-05-01",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def in_pool(meta):
    return meta["获取方式"] == POOL_METHOD and meta["校对状态"] in POOL_VERIFIED


def rows(docs, full=False):
    return build_rows(docs, full)[0]


def build_rows(docs, full=False):
    """返回 (详表行, lock 行)：详表行带条级单元，lock 行覆盖池内全部版本。"""
    index_rows, lock_rows = [], []
    for path, meta in docs.items():
        if not in_pool(meta):
            continue
        raw = Path(path).read_bytes()
        text = raw.decode("utf-8")
        layer, units = slice_units(text)
        tier = "detail" if full or meta["类别"] in TIER_DETAIL else "lock"
        common = {
            "doc_id": meta["文献编号"],
            "version_id": meta["版本编号"],
            "title": meta["名称"],
            "category": meta["类别"],
            "authority": meta["制定机关"],
            "version": meta["版本"],
            "document_number": meta.get("文号"),
            "source": meta["来源"],
            "method": meta["获取方式"],
            "verification": meta["校对状态"],
            "source_file": path,
            "source_sha256": sha256(raw),
            "layer": layer,
        }
        if tier == "detail":
            index_rows.append({**common, "units": units})
        lock_rows.append({**common, "bytes": len(raw),
                          "lines": len(text.splitlines()),
                          "unit_count": len(units), "tier": tier})
        if "立法事件" in meta:
            lock_rows[-1]["event_count"] = len(meta["立法事件"])
    key = lambda row: row["version_id"]
    return sorted(index_rows, key=key), sorted(lock_rows, key=key)


def summarize(docs, index_rows, lock_rows, snapshot):
    by_method = Counter(meta["获取方式"] for meta in docs.values())
    by_verification = Counter(meta["校对状态"] for meta in docs.values())
    categories = {}
    for row in lock_rows:
        entry = categories.setdefault(row["category"], {"docs": set(), "versions": 0})
        entry["docs"].add(row["doc_id"])
        entry["versions"] += 1
    layers = {layer: {"versions": 0, "units": 0} for layer in LAYERS}
    duplicates = {"versions": 0, "extra_units": 0}
    for row in lock_rows:
        layers[row["layer"]]["versions"] += 1
        layers[row["layer"]]["units"] += row["unit_count"]
    for row in index_rows:
        labels = Counter(unit.get("label") for unit in row["units"])
        extra = sum(count - 1 for count in labels.values() if count > 1)
        if extra:
            duplicates["versions"] += 1
            duplicates["extra_units"] += extra
    pool_docs = len({row["doc_id"] for row in lock_rows})
    titles = [corpus["title_zh"] for corpus in snapshot["corpora"]]
    exact = set(titles)
    normalized = {title_key(title) for title in titles}
    hit_exact = [row for row in lock_rows if row["title"] in exact]
    hit_normalized = [row for row in lock_rows if title_key(row["title"]) in normalized]
    exact_docs = len({row["doc_id"] for row in hit_exact})
    normalized_docs = len({row["doc_id"] for row in hit_normalized})
    tier_stats = {}
    for tier in ("detail", "lock"):
        subset = [row for row in lock_rows if row["tier"] == tier]
        tier_stats[tier] = {
            "docs": len({row["doc_id"] for row in subset}),
            "versions": len(subset),
            "units": sum(row["unit_count"] for row in subset),
            "categories": sorted({row["category"] for row in subset}),
        }
    return {
        "schema_version": 1,
        "artifact": "dist/article_index.jsonl",
        "pool_gate": {"method": POOL_METHOD, "verification": list(POOL_VERIFIED),
                      "detail_categories": list(TIER_DETAIL)},
        "corpus": {
            "docs": len({meta["文献编号"] for meta in docs.values()}),
            "versions": len(docs),
            "by_method": dict(sorted(by_method.items(), key=lambda pair: (-pair[1], pair[0]))),
            "by_verification": dict(sorted(by_verification.items(), key=lambda pair: (-pair[1], pair[0]))),
        },
        "pool": {
            "docs": pool_docs,
            "versions": len(lock_rows),
            "by_category": {name: {"docs": len(categories[name]["docs"]), "versions": categories[name]["versions"]}
                            for name in CODES if name in categories},
            "layers": layers,
            "units": sum(row["unit_count"] for row in lock_rows),
            "duplicate_labels": duplicates,
        },
        "tiers": tier_stats,
        "main_overlap": {
            "snapshot": SNAPSHOT.as_posix(),
            "snapshot_sha256": SNAPSHOT_SHA256,
            "corpora": len(titles),
            "exact_title": {"docs": exact_docs, "versions": len(hit_exact)},
            "normalized_title": {"docs": normalized_docs, "versions": len(hit_normalized)},
            "unmatched_docs": {"exact": pool_docs - exact_docs, "normalized": pool_docs - normalized_docs},
        },
    }


def drop_files(row):
    require(row["version_id"] == PILOT_VERSION, row["version_id"])
    require(row["layer"] == "article", "试点需要条号层")
    numbers = [unit["number"] for unit in row["units"]]
    require(numbers == list(range(1, len(numbers) + 1)), f"条号不连续 {numbers}")
    raw = Path(row["source_file"]).read_text()
    lines = raw.split("\n")
    files = {}
    for unit in row["units"]:
        require(unit["kind"] == "article" and "sub" not in unit, unit.get("label"))
        begin, end = unit["line_start"] - 1, unit["line_end"] - 1
        match = ARTICLE.match(lines[begin])
        rest = lines[begin][match.end():].strip()
        body = ([rest] if rest else []) + lines[begin + 1:end + 1]
        while body and not body[0].strip():
            body.pop(0)
        while body and not body[-1].strip():
            body.pop()
        require(body, unit["label"])
        name = f"第{unit['number']:03d}条.md"
        require(name not in files, name)
        files[name] = f"# {unit['label']}\n\n" + "\n".join(body) + "\n"
    return files


def directory_digest(pins):
    payload = json.dumps(pins, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode("utf-8"))


def manifest_entry(row, files):
    pins = {name: sha256(text.encode("utf-8")) for name, text in sorted(files.items())}
    return {
        "id": PILOT_ID,
        "department": PILOT_ENTRY["department"],
        "local_file": f"corpus/{PILOT_ID}",
        "lawrefbook_path": "",
        "china_law_path": "",
        "source_url": row["source"],
        "title_zh": row["title"],
        "title_en": PILOT_ENTRY["title_en"],
        "norm_level": "judicialInterpretation",
        "enacted_date": PILOT_ENTRY["enacted_date"],
        "amended_date": PILOT_ENTRY["amended_date"],
        "effective_date": PILOT_ENTRY["effective_date"],
        "expected_start_article": 1,
        "parent_law_id": None,
        "sha256": directory_digest(pins),
        "bytes": sum(len(text.encode("utf-8")) for text in files.values()),
        "lines": sum(text.count("\n") for text in files.values()),
        "document_number": row["document_number"],
        "format": "per_article_dir",
        "files_sha256": pins,
    }


def pretty(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def readme(summary):
    pool = summary["pool"]
    lines = [
        "# dist · 条级定位索引与 #1923 试点 drop",
        "",
        "生成物，勿手改。重建 `python3 scripts/article_index.py`（或 `python3 scripts/check.py --index`），"
        "校验 `python3 scripts/article_index.py --check`。",
        "",
        "跨仓依赖见 [law 使用指南](../docs/law-v0.2.md)。`law.lock` 按 `version_id` 和正文相对行列定位，"
        "`law article` 可查询全部入池版本，返回可填入 `law.toml` 的 `range`。下表行号从整个 Markdown 文件首行计数。",
        "",
        "| 文件 | 内容 |",
        "| --- | --- |",
        f"| `article_index.jsonl` | 详表层 {summary['tiers']['detail']['versions']} 版 / "
        f"{summary['tiers']['detail']['units']:,} 个单元，每行一版；"
        "原文不随行存储，按 `source_file` + `line_start`–`line_end` 行号切取（1 起始、闭区间），"
        "`text_sha256` = `sha256(\"\\n\".join(lines[line_start-1:line_end]))` |",
        f"| `version_lock.jsonl` | 池内全部 {pool['versions']:,} 版逐版一行（`source_sha256`/`bytes`/`lines`/"
        "`layer`/`unit_count`/`tier`），有立法事件时增加 `event_count`。不含条级地址 |",
        "| `summary.json` | 池口径计数、分层与重复条号、类别分级、主仓快照去重 |",
        "| `manifest.fragment.json` | 试点条目片段（主仓 manifest 字段） |",
        "| `id_map.json` | 试点 ASCII id ↔ 文献编号 |",
        "| `integrity.json` | 源文件摘要、生成物摘要、主仓快照 SHA |",
        "| `corpus/<slug>/第NNN条.md` | 试点逐条正文（`# 第一条` + 正文） |",
        "| `main_manifest.snapshot.json` | 主仓 `corpus/manifest.json` 快照（commit `" + SNAPSHOT_COMMIT + "`，"
        + SNAPSHOT_DATE + " 取） |",
        "",
        f"池门槛：`获取方式 == {POOL_METHOD}` 且 `校对状态 ∈ {'、'.join(POOL_VERIFIED)}`。",
        f"类别分级：仅 {'、'.join(TIER_DETAIL)} 进 `article_index.jsonl` 详表，其余类别只进 "
        f"`version_lock.jsonl`（`--tier full` 可对照全量体积，不落盘）。",
        "",
        "分层：行首 `第X条`（含 `### 第X条`、`之X`）→ `enumerated`（行首 `一、`）→ `unnumbered`（整篇一个单元，"
        "自来源行之后起）。排除常见的跨行引文。重复条号保留所有候选，计数见 `summary.json`。",
        "",
    ]
    return "\n".join(lines)


def artifacts(docs, full=False):
    snapshot_bytes = SNAPSHOT.read_bytes()
    require(sha256(snapshot_bytes) == SNAPSHOT_SHA256, f"{SNAPSHOT} 摘要与脚本常量不符，刷新快照时一并更新")
    snapshot = json.loads(snapshot_bytes)
    index_rows, lock_rows = build_rows(docs, full)
    summary = summarize(docs, index_rows, lock_rows, snapshot)
    pilot = next((row for row in index_rows if row["version_id"] == PILOT_VERSION), None)
    require(pilot is not None, f"试点版本不在详表层（池门槛或类别分级排除）：{PILOT_VERSION}")
    titles = {corpus["title_zh"] for corpus in snapshot["corpora"]}
    require(pilot["title"] not in titles and title_key(pilot["title"]) not in {title_key(t) for t in titles},
            "试点题名已在主仓 manifest")
    files = drop_files(pilot)
    entry = manifest_entry(pilot, files)
    outputs = {
        "dist/article_index.jsonl": "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n" for row in index_rows),
        "dist/version_lock.jsonl": "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n" for row in lock_rows),
        "dist/summary.json": pretty(summary),
        "dist/manifest.fragment.json": pretty({"schema_version": snapshot["schema_version"], "corpora": [entry]}),
        "dist/id_map.json": pretty({
            "schema_version": 1,
            "entries": [{
                "id": PILOT_ID,
                "status": "new",
                "source_doc_id": pilot["doc_id"],
                "source_version_id": pilot["version_id"],
                "title_zh": pilot["title"],
                "document_number": pilot["document_number"],
                "source_file": pilot["source_file"],
                "source_sha256": pilot["source_sha256"],
                "local_file": entry["local_file"],
                "format": entry["format"],
                "verification": pilot["verification"],
            }],
        }),
        "dist/README.md": readme(summary),
    }
    for name, text in files.items():
        outputs[f"dist/corpus/{PILOT_ID}/{name}"] = text
    outputs["dist/integrity.json"] = pretty({
        "schema_version": 1,
        "tool": "scripts/article_index.py",
        "snapshot": {
            "file": SNAPSHOT.as_posix(),
            "sha256": SNAPSHOT_SHA256,
            "commit": SNAPSHOT_COMMIT,
            "retrieved": SNAPSHOT_DATE,
            "schema_version": snapshot["schema_version"],
            "corpora": len(snapshot["corpora"]),
            "historical_editions": len(snapshot.get("historical_editions", [])),
        },
        "artifacts": {name: {"sha256": sha256(text.encode("utf-8")), "bytes": len(text.encode("utf-8"))}
                      for name, text in outputs.items()},
        "records": [{
            "id": PILOT_ID,
            "source_doc_id": pilot["doc_id"],
            "source_version_id": pilot["version_id"],
            "source_file": pilot["source_file"],
            "source_sha256": pilot["source_sha256"],
            "generated_directory": f"dist/corpus/{PILOT_ID}",
            "files_sha256": entry["files_sha256"],
            "sha256": entry["sha256"],
            "bytes": entry["bytes"],
            "lines": entry["lines"],
        }],
    })
    return outputs


def sync(docs, write=False, full=False):
    outputs = artifacts(docs, full)
    if full:
        return outputs
    expected = set(outputs) | {SNAPSHOT.as_posix()}
    for name, text in outputs.items():
        path = Path(name)
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.is_file() or path.read_text() != text:
                path.write_text(text)
        require(path.is_file() and path.read_text() == text,
                f"{name} 已过期，请运行 python3 scripts/article_index.py（或 python3 scripts/check.py --index）")
    for path in sorted(DIST.rglob("*")):
        if path.is_file() and path.as_posix() not in expected:
            require(write, f"未预期的 dist 文件 {path}")
            path.unlink()


def load():
    docs = {}
    for path in sorted(Path("corpus").rglob("versions/*.md")):
        meta, _ = read_version(path)
        docs[str(path)] = meta
    return docs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只校验 dist/ 与重建结果逐字节一致")
    parser.add_argument("--tier", choices=("detail", "full"), default="detail",
                        help="detail=按类别分级（默认）；full=全部类别进详表，仅报告不落盘")
    args = parser.parse_args()
    outputs = sync(load(), write=not args.check, full=args.tier == "full")
    if outputs:
        for name, text in sorted(outputs.items(), key=lambda pair: -len(pair[1].encode())):
            print(f"{len(text.encode()):>12,}  {name}")
        print(f"{sum(len(t.encode()) for t in outputs.values()):>12,}  合计 / {len(outputs)} 文件")


if __name__ == "__main__":
    main()
