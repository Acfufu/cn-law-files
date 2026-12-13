"""Manage the private cn-law-files GitHub Project using the active gh account."""
import argparse
import json
from pathlib import Path
import re
import subprocess

REPO = "lean-cn-law/cn-law-files"
PROJECT = "PVT_kwDOFej--M4Bvrhw"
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
    result = {}
    for p in sorted(Path("collections").glob("*/book.json")):
        b = json.loads(p.read_text())
        if b["kind"] not in ("附件", "重复"):
            result[b["id"]] = b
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
        if not project or project["public"]:
            raise SystemExit("请检查私有看板与 project 权限")
        for f in project["fields"]["nodes"]:
            if f:
                fields[f["name"]] = f["id"]
                if f["name"] == "Status":
                    states = {o["name"]: o["id"] for o in f["options"]}
        for item in project["items"]["nodes"]:
            title = (item["content"] or {}).get("title", "")
            match = re.match(r"^(B[0-9]+) ", title)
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
        title = f"{key} {b['title']} · {Path(b['raw']).parent.name}"
        body = f"[书目]({BASE}collections/{key}/book.json) · [原件]({BASE}{quote(b['raw'])})"
        if b["kind"] == "待检查":
            body += "\n\n内嵌压缩包，需先检查内容及权限。"
        lines.append(f'addProjectV2DraftIssue(input:{{projectId:{q(PROJECT)},title:{q(title)},body:{q(body)}}}){{projectItem{{id}}}}')
    batch(lines)
    _, fields, states, items = snapshot()
    lines = []
    for key, b in books.items():
        row = items[key]
        if not row.get("认领人") and (not row.get("Status") or
                (b["kind"] == "待检查" and row.get("Status") == "待领取")):
            state = "有阻塞" if b["kind"] == "待检查" else "待领取"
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["sync", "list", "mine", "claim", "update"])
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--status")
    parser.add_argument("--prs")
    parser.add_argument("--note")
    args = parser.parse_args()
    books = inventory()
    if args.action == "sync":
        sync(books)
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
        parser.error("请提供可用书号，可一次指定多本")
    for key in args.ids:
        if args.action == "claim":
            claim(key, login, fields, states, items)
            continue
        row = items[key]
        if row.get("认领人") != login:
            raise SystemExit(f"{key} 非本人任务")
        entries = books[key]["entries"]
        mapped = [e for e in entries if e["path"]]
        from check import document
        methods = [document(Path(e["path"]))["source_type"] for e in mapped]
        progress = (f"{len(mapped)}/{len(entries)} · 官方 {methods.count('official')} · OCR {methods.count('ocr')}"
                    if entries else "待拆目")
        values = {"进度": progress,
                  "Status": args.status, "关联 PR": args.prs, "备注": args.note}
        if args.status and args.status not in ("处理中", "待审核", "有阻塞"):
            parser.error("复核和完结由审核者在看板操作")
        batch([change(row, fields, states, name, value) for name, value in values.items() if value])


if __name__ == "__main__":
    main()
