"""Find an available community task without Projects credentials."""
import argparse
import json
import os
from pathlib import Path
import random
import re
from urllib.error import URLError
from urllib.request import Request, urlopen

from board import REPO, pr_tasks
from opportunities import POOLS, history, official_task, versions
from progress import catalog, targets
import reviews

PROJECT = "orgs/lean-cn-law/projectsV2/2"


def request(url):
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    return Request(url, headers=headers)


def pages(endpoint):
    url = "https://api.github.com/" + endpoint
    while url:
        with urlopen(request(url), timeout=30) as response:
            yield from json.load(response)
            link = response.headers.get("Link", "")
        match = re.search(r'<(https://api\.github\.com/[^>]+)>; rel="next"', link)
        url = match[1] if match else None


def available():
    fields = {f["name"]: f["id"] for f in pages(f"{PROJECT}/fields?per_page=100")}
    ids = ",".join(str(fields[k]) for k in ("Status", "认领人"))
    for card in pages(f"{PROJECT}/items?fields={ids}&per_page=100"):
        title = (card.get("content") or {}).get("title", "")
        key = title.split(" ", 1)[0]
        if card.get("archived_at") or not re.fullmatch(r"[BLVD][0-9]{3,}", key):
            continue
        values = {f["name"]: f["value"] or {} for f in card["fields"]}
        if (values.get("Status", {}).get("name", {}).get("raw") == "待领取"
                and "认领人" in values and not values["认领人"].get("raw")):
            yield key


def tasks(keys, busy, root=Path("collections"), *, catalog_only=False):
    for key in keys:
        book = root / key / "book.json"
        if key in busy or not book.is_file():
            continue
        data = json.loads(book.read_text())
        entries = data["条目"]
        if catalog_only and entries:
            continue
        gaps = sum(not e["路径"] for e in entries)
        if data["类型"] != "待整理" or (entries and not gaps):
            continue
        yield {"任务号": key, "类型": "原件转换", "书号": key, "书名": data["书名"], "原件": data["原件"],
               "书目": str(book), "任务": f"补充未关联条目（剩余 {gaps} 条）" if entries else "整理目录"}


def source_task(keys, busy, requested=None):
    pools = {POOLS[key]: key for key in keys if key in POOLS}
    priority = {vid: t["优先级"] for t in catalog().values()
                for extra in (False, True) for vid, _ in targets(t, extra)}
    best = None
    selected = None
    count = 0
    for path, meta in versions():
        pool = pools.get(meta["类别"])
        if not pool:
            continue
        task = official_task(path, meta, pool)
        if not task or task["任务号"] in busy:
            continue
        level = priority.get(meta["版本编号"])
        task["优先级"] = level or "计划外"
        if requested:
            if task["任务号"] == requested:
                return task
        else:
            rank = (level is None, level or "", not task["官网线索"])
            if best is not None and rank > best:
                continue
            if best != rank:
                best, count = rank, 0
            count += 1
            if random.randrange(count) == 0:
                selected = task
    return selected


TEMPLATES = {
    "官方原文补全": ".github/PULL_REQUEST_TEMPLATE/official.md",
    "历史补收": ".github/PULL_REQUEST_TEMPLATE/official.md",
    "原件转换": ".github/PULL_REQUEST_TEMPLATE/correction.md",
    "交叉核验": ".github/PULL_REQUEST_TEMPLATE/correction.md",
    "差异处理": ".github/PULL_REQUEST_TEMPLATE/correction.md",
}


def template_for(task):
    return TEMPLATES.get(task.get("类型"), ".github/pull_request_template.md")


def choose(keys, busy, requested=None, kind=None):
    kinds = {"official": "V", "history": "L", "convert": "B", "verify": "check", "diff": "D", "gap": "gap"}
    books_free = {k for k in keys if k.startswith("B")} - busy
    if any(k.startswith(tuple(reviews.GAPS)) for k in busy):
        occupied = {ref["书号"] for pool, key, item in reviews.gap_candidates()
                    if reviews.ident(pool, key) in busy for ref in item["引用"]}
        keys = [k for k in keys if k not in occupied]
    if requested:
        keys = [k for k in keys if k == requested.split("-", 1)[0]]
    random.shuffle(keys)
    if kind in (None, "convert", "catalog"):
        books = (key for key in keys if key.startswith("B"))
        book = next(tasks(books, busy, catalog_only=True), None)
        if book or kind == "catalog":
            return {**book, "推荐模板": template_for(book)} if book else None

    # After cataloguing, check historical gaps and rotate through other pools.
    order = ["L", "V", "B"]
    if any(key in reviews.POOLS for key in keys):
        order = ["L", *random.sample(["D", "check", "gap", "V", "B"], 5)]
    if kind:
        order = [kinds[kind]]

    def group(key):
        if key in reviews.GAPS:
            return "gap"
        return "check" if key == "V101" else key[0]

    for prefix in order:
        free = [k for k in keys if group(k) == prefix and k not in busy]
        if not free:
            continue
        if prefix in ("check", "D", "gap"):
            options = [item for item in reviews.pending(free) if item["任务号"] not in busy
                       and all(r["书号"] in books_free for r in item.get("引用", []))
                       and (not requested or "-" not in requested or requested == item["任务号"])]
            task = random.choice(options) if options else None
        elif prefix == "B":
            task = next(tasks(free, busy), None)
        elif prefix == "L":
            actual = {m["版本编号"] for _, m in versions()}
            task = next(history(catalog(), actual, free, busy), None)
        else:
            task = source_task(free, busy, requested if requested and "-" in requested else None)
        if task:
            return {**task, "推荐模板": template_for(task)}
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", nargs="?", help="指定看板卡片或复查完整任务号")
    parser.add_argument("--kind", choices=("official", "history", "verify", "diff", "gap", "convert", "catalog"))
    args = parser.parse_args()
    if args.task and not re.fullmatch(r"[BL]\d{3,}|[VD]\d{3,}(?:-[a-f0-9]{16})?", args.task):
        parser.error("任务号格式无效")
    try:
        keys = list(available())
        busy = pr_tasks(pages(f"repos/{REPO}/pulls?state=open&per_page=100"))
        for branch in pages(f"repos/{REPO}/branches?per_page=100"):
            match = re.fullmatch(r"work/([BL][0-9]+)/[0-9]+", branch["name"])
            if match:
                busy.add(match[1])
    except (URLError, TimeoutError, KeyError, ValueError) as error:
        raise SystemExit(f"无法确认公开任务，请稍后重试或人工核对看板和开放 PR。{error}")
    task = choose(keys, busy, args.task, args.kind)
    if not task:
        raise SystemExit("当前没有符合条件的可领取任务")
    print(json.dumps(task, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
