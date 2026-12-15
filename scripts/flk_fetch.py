# -*- coding: utf-8 -*-
"""flk.npc.gov.cn 公布日期/制定机关离线取数核心。

国家法律法规数据库接口被瑞数 wzws WAF 保护:普通 HTTP 请求一律返回
「浏览器环境检查中」页;真实浏览器会话可过(2026-12-15 实测)。因此
本模块只承载与传输无关的纯函数,浏览器驱动留在仓库之外:

- 解析详情响应 → {公布日期, 制定机关, 题名};
- 断点续传进度(每条先验证再入进度,绝不写半截值);
- 台账回填 diff(只动空值列,题名不符不写入,交复核不静默)。

字段契约(2026-12-15 浏览器会话实测,端点
`/law-search/search/flfgDetails?bbbs=编号`;旧端点 `/api/detail`
对页面内 XHR 也只回 SPA 壳,不可用):
- 公布日期:`gbrq`,口径 = 公告发布日(非人大通过日/批准日);
- 制定机关:`zdjgName`,回填口径 = 公告发布机关全称;
- 题名:`title`(用于与台账核对,不符即拦截);
- 施行日期:`sxrq`(不入台账,仅核对)。

取数由外部浏览器驱动完成(如 ego-browser 脚本),与本模块通过
进度 JSON 文件交接,仓库零新依赖。典型工作流:

    python3 scripts/flk_fetch.py plan                       # 列待取编号
    # <外部驱动按编号取数,写入进度文件,每条为
    #  {"编号": {"gbrq": "...", "zdjgName": "...", "title": "..."}}>
    python3 scripts/flk_fetch.py apply --progress 进度.json \
        --out 回填.tsv                                      # 生成回填 diff
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

REQUEST_INTERVAL_S = 2.0  # 传输层限速下限(政府公开数据站点礼貌优先)

_DATE_ERR = "日期格式无效"


# ---------- TSV 读写 ----------

def read_tsv(text: str) -> list[list[str]]:
    rows = []
    for lineno, line in enumerate(text.split("\n"), start=1):
        if line == "":
            continue
        cols = line.split("\t")
        if len(cols) != 5:
            raise ValueError(f"第 {lineno} 行列数 {len(cols)} ≠ 5")
        rows.append(cols)
    return rows


def write_tsv(rows: list[list[str]]) -> str:
    return "".join("\t".join(r) + "\n" for r in rows)


def load_source_rows(root: Path) -> list[list[str]]:
    with (root / "history" / "来源清单.tsv").open(encoding="utf-8") as f:
        return read_tsv(f.read())


# ---------- 详情响应解析 ----------

def parse_detail(payload: dict) -> dict:
    """从详情接口响应提取 {publish, agency, title}。

    解析失败(缺日期/日期不合法)抛 ValueError,由调用方计入错误清单,
    绝不写半截值进进度文件。
    """
    raw = payload.get("gbrq") or payload.get("publish") or payload.get("publishDate") or ""
    if not raw:
        raise ValueError("缺少公布日期字段(gbrq/publish/publishDate 均空)")
    try:
        parsed = date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"{_DATE_ERR}: {raw!r}") from exc
    if parsed.isoformat() != raw:
        raise ValueError(f"{_DATE_ERR}: {raw!r}")
    title = (payload.get("title") or "").strip()
    agency = (payload.get("zdjgName") or payload.get("office") or payload.get("agency") or "").strip()
    return {"publish": raw, "agency": agency, "title": title}


# ---------- 断点续传进度 ----------

def progress_load(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as exc:
            raise ValueError(f"进度文件损坏: {path}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"进度文件损坏: {path}")
    return data


def progress_save(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0, sort_keys=True)
    tmp.replace(path)


def pending_keys(keys: list[str], done: dict) -> list[str]:
    return [k for k in keys if k not in done]


# ---------- 回填 diff 生成 ----------

def fill_rows(rows: list[list[str]], fetched: dict, only_empty_date: bool):
    """把取数结果按键回填进台账行。

    口径:
    - 公布日期:仅写入空日期行(only_empty_date=True)或全部匹配键;
      已有日期的行绝不覆盖,计入 skipped_has_date;
    - 制定机关:只在为空时回填,有值绝不覆盖;
    - 题名不一致:该键不写入,计入 mismatches(交复核,不静默)。
    返回 (新行, 报告)。
    """
    header, data = rows[0], rows[1:]
    want_keys = {r[0] for r in data if only_empty_date and not r[2] or not only_empty_date}
    out = [list(header)]
    report = {
        "filled": 0,
        "skipped_has_date": 0,
        "agency_filled": 0,
        "agency_skipped_has_value": 0,
        "mismatches": [],
        "fetched_missing": [],
        "errors": [],
    }
    seen = set()
    for r in data:
        row = list(r)
        key = row[0]
        if key in seen:
            raise ValueError(f"重复索引号 {key}")
        seen.add(key)
        if r[2] and key in fetched:
            # 取数命中但台账已有日期:绝不覆盖,报告跳过(无论 only_empty_date)
            report["skipped_has_date"] += 1
            out.append(row)
            continue
        if key not in want_keys:
            out.append(row)
            continue
        if key not in fetched:
            report["fetched_missing"].append(key)
            out.append(row)
            continue
        rec = fetched[key]
        fetched_title = rec.get("title", "")
        if not fetched_title:
            report["errors"].append({"key": key, "reason": "取数记录缺少题名,无法核对"})
            out.append(row)
            continue
        if fetched_title != row[1]:
            report["mismatches"].append({"key": key, "ledger": row[1], "fetched": fetched_title})
            out.append(row)
            continue
        try:
            parsed = parse_detail(rec)
        except ValueError as exc:
            report["errors"].append({"key": key, "reason": str(exc)})
            out.append(row)
            continue
        row[2] = parsed["publish"]
        report["filled"] += 1
        if parsed.get("agency") and not row[3]:
            row[3] = parsed["agency"]
            report["agency_filled"] += 1
        elif row[3]:
            report["agency_skipped_has_value"] += 1
        out.append(row)
    for key in fetched:
        if key not in seen:
            report["errors"].append({"key": key, "reason": "台账中无此编号"})
    return out, report


# ---------- CLI ----------

def _plan(root: Path):
    rows = load_source_rows(root)
    empty = [r[0] for r in rows[1:] if not r[2]]
    print(f"待取编号 {len(empty)} 条")
    for k in empty:
        print(k)


def _apply(root: Path, progress: Path, out: Path):
    rows = load_source_rows(root)
    fetched = progress_load(progress)
    new_rows, report = fill_rows(rows, fetched, only_empty_date=True)
    out.write_text(write_tsv(new_rows), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"回填结果 → {out}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="flk 公布日期取数离线核心")
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser("plan", help="列出待取编号(仅空日期行)")
    plan.add_argument("--root", default=".", help="仓库根目录")

    apply_ = sub.add_parser("apply", help="按进度文件生成回填 TSV 与报告")
    apply_.add_argument("--root", default=".", help="仓库根目录")
    apply_.add_argument("--progress", required=True, help="进度 JSON(外部浏览器驱动产出)")
    apply_.add_argument("--out", required=True, help="回填 TSV 输出路径(勿指向仓库树)")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "plan":
        _plan(root)
    elif args.command == "apply":
        _apply(root, Path(args.progress), Path(args.out))


if __name__ == "__main__":
    main()
