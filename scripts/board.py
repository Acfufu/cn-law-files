"""Manage the cn-law-files GitHub Projects using the active gh account."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

REPO = "lean-cn-law/cn-law-files"
PROJECT = "PVT_kwDOFej--M4Bvrhw"
KINDS = {"B": "原件转换", "L": "历史补收", "V": "官方原文补全"}
BASE = f"https://github.com/{REPO}/blob/main/"
TASK_ID_RE = r"[BL][0-9]{3,}|[VD][0-9]{3,}-[0-9a-f]{16}"
CARD_KEY_RE = r"[BL][0-9]{3,}|[VD][0-9]{3,}(?:-[0-9a-f]{16})?"
AUTO_META_RE = re.compile(r"\n*<!-- auto-board:(\{[^\n>]+\}) -->\s*$")
IN_FLIGHT_RE = re.compile(r" · 在途 \d+ 个$")
q = lambda x: json.dumps(x, ensure_ascii=False)


def api(query):
    response = subprocess.run(["gh", "api", "graphql", "--input", "-"],
                              input=json.dumps({"query": query}), capture_output=True, text=True)
    if response.returncode:
        raise SystemExit(response.stderr + response.stdout[:800])
    return json.loads(response.stdout)["data"]


def batch(lines, dry_run=False, labels=None):
    if dry_run:
        for line in (labels or lines):
            print("[dry-run]", line)
        print(f"[dry-run] 共 {len(lines)} 项变更")
        return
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
    if not value:
        return ('clearProjectV2ItemFieldValue(input:{projectId:' + q(PROJECT) + ',itemId:' + q(row["id"])
                + ',fieldId:' + q(fields[name]) + '}){projectV2Item{id}}')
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


def parse_auto_meta(body):
    match = AUTO_META_RE.search(body or "")
    if not match:
        return {}
    try:
        data = json.loads(match[1])
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def set_auto_meta(body, claim=None, prs=None):
    cleaned = AUTO_META_RE.sub("", body or "").rstrip()
    meta = {}
    if claim:
        meta["claim"] = claim
    if prs:
        meta["prs"] = sorted(set(prs))
    if not meta:
        return cleaned
    tag = "<!-- auto-board:" + json.dumps(meta, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + " -->"
    return f"{cleaned}\n\n{tag}" if cleaned else tag


def fetch_pulls(full=False):
    jq = (".[] | {number,state,draft,merged_at,updated_at,title,html_url,"
          "user:(.user.login // \"\"),head_ref:.head.ref,head_repo:(.head.repo.full_name // \"\")} | @json")
    open_out = subprocess.check_output(
        ["gh", "api", "--paginate", f"repos/{REPO}/pulls?state=open&per_page=100", "--jq", jq], text=True)
    closed_cmd = ["gh", "api"]
    if full:
        closed_cmd.append("--paginate")
    closed_cmd.extend([f"repos/{REPO}/pulls?state=closed&sort=updated&direction=desc&per_page="
                       + ("100" if full else "30"), "--jq", jq])
    closed_out = subprocess.check_output(closed_cmd, text=True)
    return [json.loads(line) for line in (open_out.splitlines() + closed_out.splitlines()) if line.strip()]


def pulls_digest(pulls):
    """Hash open PRs plus the 30 most recently updated closed PRs consistently across --all and --prs."""
    open_prs = [p for p in pulls if p["state"] == "open"]
    closed_prs = sorted((p for p in pulls if p["state"] != "open"),
                        key=lambda p: (p.get("updated_at") or "", p["number"]), reverse=True)[:30]
    summary = sorted(
        ({k: p.get(k) for k in ("number", "state", "draft", "merged_at", "title", "head_ref", "user")}
         for p in open_prs + closed_prs),
        key=lambda p: p["number"],
    )
    return hashlib.sha256(json.dumps(summary, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def pr_matches(pulls):
    from collections import defaultdict
    matched = defaultdict(list)
    branch_re = re.compile(rf"^(?:work|community)/({CARD_KEY_RE})(?:/|$)")
    title_re = re.compile(rf"^\[?({CARD_KEY_RE})(?=[\s/\]]|$)")
    for pr in sorted(pulls, key=lambda p: p["number"]):
        keys = set()
        for pattern, text in ((branch_re, pr.get("head_ref") or ""), (title_re, pr.get("title") or "")):
            match = pattern.match(text)
            if match:
                keys.add(match[1].split("-", 1)[0])
        for key in sorted(keys):
            matched[key].append(pr)
    return matched


def is_formal_pr(pr, key):
    return pr.get("head_repo") == REPO and (pr.get("head_ref") or "").startswith(f"work/{key}/")


def merge_pr_urls(existing, open_prs, merged_prs, auto_pr_numbers, pr_by_number):
    urls = (existing or "").split()
    tracked = set(auto_pr_numbers)
    drop_urls = set()
    kept_tracked = set()
    for n in tracked:
        pr = pr_by_number.get(n)
        if not pr:
            kept_tracked.add(n)
        elif pr["state"] == "open":
            kept_tracked.add(n)
        elif not pr.get("merged_at"):
            drop_urls.add(pr["html_url"])
    urls = [u for u in urls if u not in drop_urls]
    seen = set(urls)
    for pr in open_prs:
        if pr["html_url"] not in seen:
            urls.append(pr["html_url"])
            seen.add(pr["html_url"])
            kept_tracked.add(pr["number"])
    for pr in merged_prs:
        if pr["html_url"] not in seen:
            urls.append(pr["html_url"])
            seen.add(pr["html_url"])
    return " ".join(urls), sorted(kept_tracked)


def base_progress(text):
    return IN_FLIGHT_RE.sub("", text or "")


def card_updates(key, row, data, fields, states, matched, body=None):
    """Compute unified field and body mutations for one card when PR context is available."""
    changes, notes = [], []
    prs = matched.get(key, [])
    open_prs = [p for p in prs if p["state"] == "open"]
    if key.startswith(("V", "D")):
        new_prs = " ".join(p["html_url"] for p in open_prs)
        old_prs = row.get("关联 PR") or ""
        if new_prs != old_prs:
            changes.append(change(row, fields, states, "关联 PR", new_prs))
            notes.append(f"{key} 关联 PR: {old_prs or '(空)'} -> {new_prs or '(空)'}")
        base = data.get("进度") if data.get("进度") is not None else base_progress(row.get("进度"))
        if base:
            new_progress = f"{base} · 在途 {len(open_prs)} 个" if open_prs else base
            if new_progress != (row.get("进度") or ""):
                changes.append(change(row, fields, states, "进度", new_progress))
                notes.append(f"{key} 进度: {row.get('进度') or '(空)'} -> {new_progress}")
        if not row.get("认领人") and row.get("Status") in (None, "待领取", "已完成") and "剩余" in data:
            status = "待领取" if data["剩余"] else "已完成"
            if row.get("Status") != status:
                changes.append(change(row, fields, states, "Status", status))
                notes.append(f"{key} Status: {row.get('Status') or '(空)'} -> {status}")
        return changes, notes

    # B/L tasks
    draft = row["draft"]
    current_body = draft["body"] if body is None else body
    meta = parse_auto_meta(current_body)
    merged_prs = [p for p in prs if p.get("merged_at")]
    pr_by_number = {p["number"]: p for p in prs}
    old_prs = row.get("关联 PR") or ""
    new_prs, new_auto_prs = merge_pr_urls(old_prs, open_prs, merged_prs, meta.get("prs", []), pr_by_number)
    if new_prs != old_prs:
        changes.append(change(row, fields, states, "关联 PR", new_prs))
        notes.append(f"{key} 关联 PR: {old_prs or '(空)'} -> {new_prs or '(空)'}")

    new_progress = data.get("进度") if data.get("进度") is not None else (row.get("进度") or "")
    if data.get("进度") and row.get("进度") != data["进度"]:
        changes.append(change(row, fields, states, "进度", data["进度"]))
        notes.append(f"{key} 进度: {row.get('进度') or '(空)'} -> {data['进度']}")

    current_owner = row.get("认领人") or ""
    auto_claim = meta.get("claim")
    blocked = row.get("Status") == "有阻塞"
    new_owner, new_auto, new_status = current_owner, auto_claim, row.get("Status")
    if open_prs:
        if not current_owner or (auto_claim and not any(p["user"] == current_owner for p in open_prs)):
            first = open_prs[0]
            new_owner = first["user"]
            new_auto = None if is_formal_pr(first, key) else first["user"]
        elif auto_claim and any(is_formal_pr(p, key) and p["user"] == current_owner for p in open_prs):
            new_auto = None
        if not blocked:
            new_status = "处理中"
    elif not blocked:
        if complete(new_progress):
            new_status = "已完成"
            new_auto = None
        elif auto_claim:
            if current_owner == auto_claim:
                new_owner = ""
            new_auto = None
            new_status = "待领取"
        elif not current_owner:
            if data.get("类型") == "待检查":
                new_status = "有阻塞"
            elif (data and row.get("Status") in (None, "待领取", "处理中", "已完成")) or row.get("Status") in (None, "处理中"):
                new_status = "待领取"

    if new_owner != current_owner:
        changes.append(change(row, fields, states, "认领人", new_owner))
        notes.append(f"{key} 认领人: {current_owner or '(空)'} -> {new_owner or '(空)'}")
    if new_status and new_status != row.get("Status"):
        changes.append(change(row, fields, states, "Status", new_status))
        notes.append(f"{key} Status: {row.get('Status') or '(空)'} -> {new_status}")
    final_body = set_auto_meta(current_body, new_auto, new_auto_prs)
    if final_body != draft["body"]:
        changes.append('updateProjectV2DraftIssue(input:{draftIssueId:' + q(draft["id"])
                       + ',body:' + q(final_body) + '}){draftIssue{id}}')
        notes.append(f"{key} body: 同步自动标记 (claim={new_auto or '无'}, prs={new_auto_prs or '无'})")
    return changes, notes


def sync(books, pulls=None, dry_run=False):
    from urllib.parse import quote
    items = snapshot()[3]
    base = published_base() if any(k.startswith("L") for k in books) else None
    lines, labels = [], []
    pending_bodies = {}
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
                    labels.append(f"{key} 更新池卡标题/说明")
                continue
        elif key in items:
            if key.startswith("L"):
                draft = items[key]["draft"]
                updated_body = law_body(key, b, base, draft["body"])
                if pulls is not None:
                    pending_bodies[key] = updated_body
                elif updated_body != draft["body"]:
                    lines.append('updateProjectV2DraftIssue(input:{draftIssueId:' + q(draft["id"])
                                 + ',body:' + q(updated_body) + '}){draftIssue{id}}')
                    labels.append(f"{key} 刷新版本清单")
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
        labels.append(f"{key} 新增卡片: {title}")
    batch(lines, dry_run=dry_run, labels=labels)
    if dry_run:
        _, fields, states, items = snapshot()
    else:
        for delay in (0, 1, 3, 5):
            time.sleep(delay)
            _, fields, states, items = snapshot()
            if books.keys() <= items.keys():
                break
        else:
            raise SystemExit("看板尚未返回全部新卡片，请稍后核对并重新同步")
    lines, labels = [], []
    matched = pr_matches(pulls) if pulls is not None else None
    for key, b in books.items():
        row = items.get(key)
        if not row:
            continue
        kind = b.get("任务类型") or KINDS[key[0]]
        if row.get("任务类型") != kind:
            lines.append(change(row, fields, states, "任务类型", kind))
            labels.append(f"{key} 任务类型: {row.get('任务类型') or '(空)'} -> {kind}")
        if matched is not None:
            c, n = card_updates(key, row, b, fields, states, matched, pending_bodies.get(key))
            lines.extend(c)
            labels.extend(n)
        else:
            lines.extend(progress_changes(row, b, fields, states))
    batch(lines, dry_run=dry_run, labels=labels)


def sync_prs(if_changed=None, dry_run=False):
    pulls = fetch_pulls(full=False)
    digest = pulls_digest(pulls)
    state = Path(if_changed) if if_changed else None
    if state and state.is_file() and state.read_text().strip() == digest:
        print("PR 无变化，跳过同步")
        return False
    _, fields, states, items = snapshot()
    matched = pr_matches(pulls)
    lines, labels = [], []
    for key, row in sorted(items.items()):
        c, n = card_updates(key, row, {}, fields, states, matched)
        lines.extend(c)
        labels.extend(n)
    batch(lines, dry_run=dry_run, labels=labels)
    if state and not dry_run:
        write_state(state, digest)
    return True


def write_state(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text + "\n")
    tmp.replace(path)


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
    branch_re = re.compile(rf"^(?:work|community)/({TASK_ID_RE})(?:/|$)")
    title_re = re.compile(rf"^\[?({TASK_ID_RE})(?=[\s/\]]|$)")
    for pr in pulls:
        match = branch_re.match(pr["head"]["ref"])
        if match:
            busy.add(match[1])
        title = title_re.match(pr["title"])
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
    parser.add_argument("--dry-run", action="store_true", help="仅打印拟执行的看板变更")
    parser.add_argument("--if-changed", help="配合 --pulls 使用的指纹状态文件")
    parser.add_argument("--pulls-state", help="配合 --all 使用的 PR 指纹输出文件")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="同步原件、历史、原文、交叉核验、差异处理与 PR 状态")
    mode.add_argument("--pulls", action="store_true", help="仅根据 PR 列表增量回填看板")
    mode.add_argument("--laws", action="store_true", help="历史补收任务")
    mode.add_argument("--reviews", "--verify", action="store_true", help="同步或查看交叉核验和差异处理")
    mode.add_argument("--official", action="store_true", help="同步或查看官方原文补全任务")
    args = parser.parse_args()
    if (args.dry_run or args.if_changed or args.pulls_state) and args.action != "sync":
        parser.error("--dry-run、--if-changed、--pulls-state 仅供 sync 使用")
    if args.if_changed and not args.pulls:
        parser.error("--if-changed 仅供 --pulls 使用")
    if args.pulls_state and not args.all:
        parser.error("--pulls-state 仅供 --all 使用")
    if args.pulls:
        if args.action != "sync":
            parser.error("--pulls 仅供 sync 使用")
        sync_prs(args.if_changed, dry_run=args.dry_run)
        return
    if args.all:
        if args.action != "sync":
            parser.error("--all 仅供 sync 使用")
        pulls = fetch_pulls(full=True)
        sync(all_tasks(), pulls=pulls, dry_run=args.dry_run)
        if args.pulls_state and not args.dry_run:
            write_state(Path(args.pulls_state), pulls_digest(pulls))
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
        sync(books, dry_run=args.dry_run)
        if args.laws:
            _, fields, states, items = snapshot()
            changes, labels = [], []
            for key, progress in law_progress(books).items():
                row = items[key]
                if row.get("进度") != progress:
                    changes.append(change(row, fields, states, "进度", progress))
                    labels.append(f"{key} 进度: {row.get('进度') or '(空)'} -> {progress}")
                if not row.get("认领人") and row.get("Status") in ("待领取", "已完成"):
                    status = "已完成" if complete(progress) else "待领取"
                    if row.get("Status") != status:
                        changes.append(change(row, fields, states, "Status", status))
                        labels.append(f"{key} Status: {row.get('Status') or '(空)'} -> {status}")
            batch(changes, dry_run=args.dry_run, labels=labels)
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
