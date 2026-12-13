"""Manage the cn-law-files GitHub Projects using the active gh account."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time

REPO = "lean-cn-law/cn-law-files"
PROJECT = "PVT_kwDOFej--M4Bvrhw"
LAW_PROJECT = "PVT_kwDOFej--M4BvsIM"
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


def inventory():
    if PROJECT == LAW_PROJECT:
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
    while True:
        query = """{viewer{login} node(id:PROJECT){... on ProjectV2{
          public fields(first:40){nodes{... on ProjectV2Field{name id} ... on ProjectV2SingleSelectField{name id options{name id}}}}
          items(first:80,after:CURSOR){pageInfo{hasNextPage endCursor} nodes{
            id content{... on DraftIssue{title}} fieldValues(first:30){nodes{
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
                if f["name"] == "Status":
                    states = {o["name"]: o["id"] for o in f["options"]}
        for item in project["items"]["nodes"]:
            title = (item["content"] or {}).get("title", "")
            match = re.match(r"^([BL][0-9]+) ", title)
            if match:
                key = match[1]
                if key in items:
                    raise SystemExit(f"重复任务 {key}")
                row = {"id": item["id"], "title": title}
                for v in item["fieldValues"]["nodes"]:
                    if v and v.get("field"):
                        row[v["field"]["name"]] = v.get("text", v.get("name"))
                items[key] = row
        page = project["items"]["pageInfo"]
        if not page["hasNextPage"]:
            return data["viewer"]["login"], fields, states, items
        cursor = page["endCursor"]


def change(row, fields, states, name, value):
    val = "singleSelectOptionId:" + q(states[value]) if name == "Status" else "text:" + q(value)
    return ('updateProjectV2ItemFieldValue(input:{projectId:' + q(PROJECT) + ',itemId:' + q(row["id"])
            + ',fieldId:' + q(fields[name]) + ',value:{' + val + '}}){projectV2Item{id}}')


def sync(books):
    from urllib.parse import quote
    items = snapshot()[3]
    lines = []
    for key, b in books.items():
        if key in items:
            continue
        if PROJECT == LAW_PROJECT:
            title = f"{key} {b['名称']} · {b['优先级']}"
            body = f"[版本清单]({BASE}REGISTRY.md#{key.lower()}) · [目录依据]({b['目录依据']})"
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
        if not row.get("认领人") and (not row.get("Status") or
                (b.get("类型") == "待检查" and row.get("Status") == "待领取")):
            state = "有阻塞" if b.get("类型") == "待检查" else "待领取"
            lines.append(change(row, fields, states, "Status", state))
    batch(lines)


def claim(key, login, fields, states, items):
    row = items[key]
    if row.get("认领人") == login and row.get("Status") == "处理中":
        print(key, "继续已有任务")
        return
    if row.get("Status") != "待领取" or row.get("认领人"):
        raise SystemExit(f"{key} 不可认领")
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


def law_progress(books):
    from progress import counts
    from versions import ROOT, read_version
    actual = {read_version(p)[0]["版本编号"] for p in ROOT.rglob("versions/*.md")}
    result = {}
    for key, task in books.items():
        _, (n, total), (a, amendments) = counts([task], actual)
        result[key] = f"全文 {n}/{total}" + (f" · 独立文件 {a}/{amendments}" if amendments else "")
    return result


def main():
    global PROJECT
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["sync", "list", "mine", "claim", "update"])
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--status")
    parser.add_argument("--prs")
    parser.add_argument("--note")
    parser.add_argument("--laws", action="store_true", help="使用法律文献收集看板")
    args = parser.parse_args()
    if args.laws:
        PROJECT = LAW_PROJECT
    books = inventory()
    if args.action == "sync":
        sync(books)
        if args.laws:
            _, fields, states, items = snapshot()
            batch([change(items[k], fields, states, "进度", v) for k,v in law_progress(books).items()
                   if items[k].get("进度") != v])
        return
    login, fields, states, items = snapshot()
    if args.action in ("list", "mine"):
        for key, row in sorted(items.items()):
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
        if args.status and args.status not in ("处理中", "待审核", "有阻塞"):
            parser.error("复核和完结由审核者在看板操作")
        batch([change(row, fields, states, name, value) for name, value in values.items() if value])


if __name__ == "__main__":
    main()
