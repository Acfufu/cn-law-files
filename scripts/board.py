"""Manage the cn-law-files GitHub Projects using the active gh account."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time

REPO = "lean-cn-law/cn-law-files"
PROJECT = "PVT_kwDOFej--M4Bvrhw"
KINDS = {"B": "原件转换", "L": "历史补收", "V": "官方原文补全"}
BASE = f"https://github.com/{REPO}/blob/main/"
q = lambda x: json.dumps(x, ensure_ascii=False)


def api(query):
    response = subprocess.run(["gh", "api", "graphql", "--input", "-"],
                              input=json.dumps({"query": query}), capture_output=True, text=True)
    if response.returncode:
        raise SystemExit(response.stderr + response.stdout[:800])
    return json.loads(response.stdout)["data"]


def batch(lines):
    for start in range(0, len(lines), 10):
        api("mutation {" + " ".join(f"x{i}:{line}" for i, line in enumerate(lines[start:start+10])) + "}")
        print(min(start + 10, len(lines)), "/", len(lines), flush=True)


def inventory(laws=False):
    if laws:
        from progress import catalog
        return catalog()
    result = {}
    for p in sorted(Path("collections").glob("*/book.json")):
        b = json.loads(p.read_text())
        if b["类型"] not in ("附件", "重复"):
            result[b["书号"]] = b
    return result


def snapshot():
    items, fields, states = {}, {}, {}
    cursor = None
    kinds = {}
    while True:
        query = """{viewer{login} node(id:PROJECT){... on ProjectV2{
          public fields(first:40){nodes{... on ProjectV2Field{name id} ... on ProjectV2SingleSelectField{name id options{name id}}}}
          items(first:80,after:CURSOR){pageInfo{hasNextPage endCursor} nodes{
            id content{... on DraftIssue{id title body}} fieldValues(first:30){nodes{
              ... on ProjectV2ItemFieldTextValue{text field{... on ProjectV2Field{name}}}
              ... on ProjectV2ItemFieldSingleSelectValue{name field{... on ProjectV2SingleSelectField{name}}}
            }}
          }}
        }}}""".replace("PROJECT", q(PROJECT)).replace("CURSOR", q(cursor))
        data = api(query)
        project = data["node"]
        if not project:
            raise SystemExit("请检查看板访问权限和 project 授权")
        for f in project["fields"]["nodes"]:
            if f:
                fields[f["name"]] = f["id"]
                if f["name"] == "任务类型":
                    kinds = {o["name"]: o["id"] for o in f["options"]}
                if f["name"] == "Status":
                    states = {o["name"]: o["id"] for o in f["options"]}
        states.update(kinds)
        for item in project["items"]["nodes"]:
            title = (item["content"] or {}).get("title", "")
            match = re.match(r"^([BLVD][0-9]+) ", title)
            if match:
                key = match[1]
                if key in items:
                    raise SystemExit(f"重复任务 {key}")
                row = {"id": item["id"], "title": title, "draft": item["content"]}
                for v in item["fieldValues"]["nodes"]:
                    if v and v.get("field"):
                        row[v["field"]["name"]] = v.get("text", v.get("name"))
                items[key] = row
        page = project["items"]["pageInfo"]
        if not page["hasNextPage"]:
            return data["viewer"]["login"], fields, states, items
        cursor = page["endCursor"]


def change(row, fields, states, name, value):
    val = "singleSelectOptionId:" + q(states[value]) if name in ("Status", "任务类型") else "text:" + q(value)
    return ('updateProjectV2ItemFieldValue(input:{projectId:' + q(PROJECT) + ',itemId:' + q(row["id"])
            + ',fieldId:' + q(fields[name]) + ',value:{' + val + '}}){projectV2Item{id}}')


def published_base():
    """Only link to a published revision with the same registry as the working tree."""
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    local = subprocess.check_output(["git", "hash-object", "REGISTRY.md"], text=True).strip()
    remote = api('{repository(owner:"lean-cn-law",name:"cn-law-files"){'
                 'main:object(expression:"main:REGISTRY.md"){oid} '
                 'head:object(expression:"' + head + ':REGISTRY.md"){oid}}}')["repository"]
    for field, ref in [("main", "main"), ("head", head)]:
        if (remote[field] or {}).get("oid") == local:
            return f"https://github.com/{REPO}/blob/{ref}/"
    raise SystemExit("请先提交并推送与当前版本清单一致的分支")


def law_body(key, task, base, old=""):
    start, end = "<!-- law-list:start -->", "<!-- law-list:end -->"
    registry = Path("REGISTRY.md").read_text()
    section = registry.split(f"\n## {key}\n", 1)[1].split("\n## ", 1)[0].strip()
    section = section.replace("](corpus/", f"]({base}corpus/")
    link = f"[版本清单]({base}REGISTRY.md#{key.lower()})"
    block = f"{start}\n{link}\n\n{section}\n{end}"
    if start in old and end in old:
        return old.split(start, 1)[0] + block + old.split(end, 1)[1]
    legacy = f"[版本清单]({BASE}REGISTRY.md#{key.lower()}) · [目录依据]({task['目录依据']})"
    notes = old.removeprefix(legacy).strip()
    return block + ("\n\n" + notes if notes else "")


def refresh_body(row, key, task, base):
    draft = row["draft"]
    body = law_body(key, task, base, draft["body"])
    if body != draft["body"]:
        return ('updateProjectV2DraftIssue(input:{draftIssueId:' + q(draft["id"])
                + ',body:' + q(body) + '}){draftIssue{id}}')


def sync(books):
    from urllib.parse import quote
    items = snapshot()[3]
    base = published_base() if any(k.startswith("L") for k in books) else None
    lines = []
    for key, b in books.items():
        if "任务类型" in b:
            title = f"{key} {b['任务类型']} · {b['类别']}"
            body = (f"运行 `python3 scripts/community.py {key}` 获取一条记录。{b['任务']}"
                    f"用完整任务号提交 Fork PR。\n\n[社区指南]({BASE}CONTRIBUTING.md#交叉核验与差异处理)")
        elif key.startswith("V"):
            title = f"{key} 补全官方原文 · {b['类别']}"
            body = (f"运行 `python3 scripts/community.py {key}` 获取一份尚缺官方原文的版本。"
                    "直接采用同版官网全文，检查版本、首末条和附件，保留来源。无法确定同版时保留原稿。"
                    f"不同版本可并行，用完整任务号提交 Fork PR。\n\n[社区指南]({BASE}CONTRIBUTING.md#社区自助流程)")
        if "剩余" in b:
            if key in items:
                draft = items[key]["draft"]
                if draft["title"] != title or draft["body"] != body:
                    lines.append('updateProjectV2DraftIssue(input:{draftIssueId:' + q(draft["id"])
                                 + ',title:' + q(title) + ',body:' + q(body) + '}){draftIssue{id}}')
                continue
        elif key in items:
            if key.startswith("L") and (update := refresh_body(items[key], key, b, base)):
                lines.append(update)
            continue
        elif key.startswith("L"):
            title = f"{key} {b['名称']} · {b['优先级']}"
            body = law_body(key, b, base)
        else:
            title = f"{key} {b['书名']} · {Path(b['原件']).parent.name}"
            body = f"[书目]({BASE}collections/{key}/book.json) · [原件]({BASE}{quote(b['原件'])})"
            if b.get("类型") == "待检查":
                body += "\n\n内嵌压缩包，需先检查内容及权限。"
        lines.append(f'addProjectV2DraftIssue(input:{{projectId:{q(PROJECT)},title:{q(title)},body:{q(body)}}}){{projectItem{{id}}}}')
    batch(lines)
    for delay in (0, 1, 3, 5):
        time.sleep(delay)
        _, fields, states, items = snapshot()
        if books.keys() <= items.keys():
            break
    else:
        raise SystemExit("看板尚未返回全部新卡片，请稍后核对并重新同步")
    lines = []
    for key, b in books.items():
        row = items[key]
        kind = b.get("任务类型") or KINDS[key[0]]
        if row.get("任务类型") != kind:
            lines.append(change(row, fields, states, "任务类型", kind))
        lines.extend(progress_changes(row, b, fields, states))
    batch(lines)


def progress_changes(row, data, fields, states):
    """Preserve claims, manual blocks, notes and work-in-progress figures."""
    active = row.get("Status") == "处理中"
    if data.get("进度") and row.get("进度") != data["进度"] and not active:
        yield change(row, fields, states, "进度", data["进度"])
    if row.get("认领人") or row.get("Status") not in (None, "待领取", "已完成"):
        return
    if data.get("类型") == "待检查":
        status = "有阻塞"
    elif "剩余" in data:
        status = "待领取" if data["剩余"] else "已完成"
    elif "进度" in data:
        status = "已完成" if complete(data["进度"]) else "待领取"
    elif not row.get("Status"):
        status = "待领取"
    else:
        return
    if row.get("Status") != status:
        yield change(row, fields, states, "Status", status)


def all_tasks():
    from collections import Counter
    from opportunities import versions
    from reviews import review_pools
    books = inventory()
    laws = inventory(True)
    methods = {}
    actual = set()
    pending = Counter()
    for path, meta in versions():
        methods[str(path)] = meta["获取方式"]
        actual.add(meta["版本编号"])
        if meta["获取方式"] != "官方原文":
            pending[meta["类别"]] += 1
    for book in books.values():
        entries = book["条目"]
        linked = [methods[e["路径"]] for e in entries if e["路径"]]
        book["进度"] = (f"{len(linked)}/{len(entries)} · 官方 {linked.count('官方原文')} · OCR {linked.count('OCR')}"
                      if entries else "待检查" if book["类型"] == "待检查" else "待拆目")
    for key, value in law_progress(laws, actual).items():
        laws[key]["进度"] = value
    return {**books, **laws, **official_pools(pending), **review_pools()}


def pr_tasks(pulls):
    """Include drafts and fork stacks. Verification claims cover just one version."""
    busy = set()
    for pr in pulls:
        match = re.match(r"^(?:work|community)/([BL][0-9]{3,}|[VD][0-9]{3,}-[0-9a-f]{16})(?:/|$)", pr["head"]["ref"])
        if match:
            busy.add(match[1])
        title = re.match(r"^\[?([BL][0-9]{3,}|[VD][0-9]{3,}-[0-9a-f]{16})(?=[\s/\]]|$)", pr["title"])
        if title:
            busy.add(title[1])
    return busy


def claim(key, login, fields, states, items):
    row = items[key]
    if row.get("认领人") == login and row.get("Status") == "处理中":
        print(key, "继续已有任务")
        return
    if row.get("Status") != "待领取" or row.get("认领人"):
        raise SystemExit(f"{key} 不可认领")
    if key.startswith(("B", "L")):
        pulls = subprocess.check_output(
            ["gh", "api", "--paginate", f"repos/{REPO}/pulls?state=open&per_page=100",
             "--jq", ".[] | {title,head:{ref:.head.ref}} | @json"], text=True)
        if key in pr_tasks(json.loads(line) for line in pulls.splitlines()):
            raise SystemExit(f"{key} 已有开放 PR，请改选其他任务")
    # GitHub rejects a second create of the same ref, even for simultaneous claims.
    sha = subprocess.check_output(["gh", "api", f"repos/{REPO}/git/ref/heads/main", "--jq", ".object.sha"], text=True).strip()
    branch = f"work/{key}/01"
    subprocess.run(["gh", "api", f"repos/{REPO}/git/refs", "-f", f"ref=refs/heads/{branch}",
                    "-f", f"sha={sha}", "--silent"], check=True)
    batch([change(row, fields, states, "认领人", login), change(row, fields, states, "Status", "处理中")])
    current = snapshot()[3][key]
    if current.get("认领人") != login or current.get("Status") != "处理中":
        raise SystemExit("认领不完整，请核对分支和看板")
    print(key, login, branch)


def official_pools(pending=None):
    from collections import Counter
    from opportunities import POOLS, versions
    from versions import is_official
    if pending is None:
        pending = Counter(m["类别"] for _, m in versions() if not is_official(m))
    return {key: {"类别": name, "剩余": pending[name], "进度": f"待补官方原文 {pending[name]} 版"}
            for key, name in POOLS.items() if pending[name] or (Path("corpus") / name).is_dir()}


def law_progress(books, actual=None):
    from progress import counts
    from versions import ROOT, read_version
    if actual is None:
        actual = {read_version(p)[0]["版本编号"] for p in ROOT.rglob("versions/*.md")}
    result = {}
    for key, task in books.items():
        _, (n, total), (a, amendments) = counts([task], actual)
        result[key] = f"全文 {n}/{total}" + (f" · 独立文件 {a}/{amendments}" if amendments else "")
    return result


def complete(progress):
    pairs = re.findall(r"(\d+)/(\d+)", progress)
    return bool(pairs) and all(a == b and int(b) for a, b in pairs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["sync", "list", "mine", "claim", "update"])
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--status")
    parser.add_argument("--prs")
    parser.add_argument("--note")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="同步原件、历史、原文、交叉核验与差异处理")
    mode.add_argument("--laws", action="store_true", help="历史补收任务")
    mode.add_argument("--reviews", "--verify", action="store_true", help="同步或查看交叉核验和差异处理")
    mode.add_argument("--official", action="store_true", help="同步或查看官方原文补全任务")
    args = parser.parse_args()
    if args.all:
        if args.action != "sync":
            parser.error("--all 仅供 sync 使用")
        sync(all_tasks())
        return
    if args.reviews:
        from reviews import review_pools
        if args.action not in ("list", "sync"):
            parser.error("按记录领取，请用 community.py --kind verify 或 diff")
        books = review_pools()
    elif args.official and args.action not in ("list", "sync"):
        parser.error("官方原文按版本领取，请用 community.py --kind official")
    else:
        books = official_pools() if args.official else inventory(args.laws)
    if args.action == "sync":
        sync(books)
        if args.laws:
            _, fields, states, items = snapshot()
            changes = []
            for key, progress in law_progress(books).items():
                row = items[key]
                if row.get("进度") != progress:
                    changes.append(change(row, fields, states, "进度", progress))
                if not row.get("认领人") and row.get("Status") in ("待领取", "已完成"):
                    status = "已完成" if complete(progress) else "待领取"
                    if row.get("Status") != status:
                        changes.append(change(row, fields, states, "Status", status))
            batch(changes)
        return
    login, fields, states, items = snapshot()
    if args.action in ("list", "mine"):
        for key, row in sorted(items.items()):
            if key not in books:
                continue
            if args.action == "mine" and row.get("认领人") != login:
                continue
            if args.status and row.get("Status") != args.status:
                continue
            print(row["title"], row.get("Status"), row.get("认领人", ""), row.get("进度", ""), row.get("关联 PR", ""))
        return
    if not args.ids or not set(args.ids) <= (books.keys() & items.keys()):
        parser.error("请提供有效的任务编号")
    for key in args.ids:
        if args.action == "claim":
            claim(key, login, fields, states, items)
            continue
        row = items[key]
        if row.get("认领人") != login:
            raise SystemExit(f"{key} 非本人任务")
        if args.laws:
            progress = law_progress({key: books[key]})[key]
        else:
            entries = books[key]["条目"]
            mapped = [e for e in entries if e["路径"]]
            from check import document
            methods = [document(Path(e["路径"]))["获取方式"] for e in mapped]
            progress = (f"{len(mapped)}/{len(entries)} · 官方 {methods.count('官方原文')} · OCR {methods.count('OCR')}"
                        if entries else "待拆目")
        values = {"进度": progress,
                  "Status": args.status, "关联 PR": args.prs, "备注": args.note}
        if args.status and args.status not in ("处理中", "已完成", "有阻塞"):
            parser.error("状态可选处理中、已完成或有阻塞")
        if args.status == "已完成" and not complete(progress):
            parser.error("仍有收集缺口")
        changes = [change(row, fields, states, name, value) for name, value in values.items() if value]
        if args.laws and args.prs:
            update = refresh_body(row, key, books[key], published_base())
            if update:
                changes.append(update)
        batch(changes)


if __name__ == "__main__":
    main()
