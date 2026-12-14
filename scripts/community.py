"""Read the public conversion board and offer one book without Projects credentials."""
import argparse
import json
from pathlib import Path
import random
import re
from urllib.error import URLError
from urllib.request import urlopen

from board import REPO, pr_books

PROJECT = "orgs/lean-cn-law/projectsV2/2"


def pages(endpoint):
    url = "https://api.github.com/" + endpoint
    while url:
        with urlopen(url, timeout=30) as response:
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
        if card.get("archived_at") or not re.fullmatch(r"B[0-9]{3,}", key):
            continue
        values = {f["name"]: f["value"] or {} for f in card["fields"]}
        if (values.get("Status", {}).get("name", {}).get("raw") == "待领取"
                and "认领人" in values and not values["认领人"].get("raw")):
            yield key


def tasks(keys, busy, root=Path("collections")):
    for key in keys:
        book = root / key / "book.json"
        if key in busy or not book.is_file():
            continue
        data = json.loads(book.read_text())
        entries = data["条目"]
        gaps = sum(not e["路径"] for e in entries)
        if data["类型"] != "待整理" or (entries and not gaps):
            continue
        yield {"书号": key, "书名": data["书名"], "原件": data["原件"],
               "书目": str(book), "任务": f"补充未关联条目（剩余 {gaps} 条）" if entries else "整理目录"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("book", nargs="?", help="复查指定书号是否仍可领取")
    args = parser.parse_args()
    try:
        keys = list(available())
        busy = pr_books(pages(f"repos/{REPO}/pulls?state=open&per_page=100"))
        for branch in pages(f"repos/{REPO}/branches?per_page=100"):
            match = re.fullmatch(r"work/(B[0-9]+)/[0-9]+", branch["name"])
            if match:
                busy.add(match[1])
    except (URLError, TimeoutError, KeyError, ValueError) as error:
        raise SystemExit(f"无法确认公开任务，请稍后重试或人工核对看板和开放 PR。{error}")
    random.shuffle(keys)
    if args.book:
        keys = [k for k in keys if k == args.book]
    task = next(tasks(keys, busy), None)
    if not task:
        raise SystemExit("当前没有符合条件的可领取任务")
    print(json.dumps(task, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
