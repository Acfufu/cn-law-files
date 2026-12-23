"""Read-only open-PR queue digest (stacked topology, conflicts, stale drafts, automerge funnel).

Uses only Python stdlib + read-only `gh api` calls. Never posts comments, edits
labels, or closes PRs.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import subprocess
import sys
import time

from board import REPO
import label
import prereview

DEFAULT_STALE_DAYS = 7
# 6 并发 gh 进程时 GitHub API 大量回 EOF（实测 43 个 PR 中 27 个失败）；3 并发实测 0 失败。
MAX_WORKERS = 3
RETRY_DELAY = 2.0


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def open_pulls():
    raw = run("gh", "api", "--paginate", "--slurp",
              f"repos/{REPO}/pulls?state=open&per_page=100")
    pages = json.loads(raw) if raw else []
    return [pr for page in pages for pr in page]


def fetch_pr_detail(number):
    pr = json.loads(run("gh", "api", f"repos/{REPO}/pulls/{number}"))
    files = prereview.pull_file_entries(number)
    return pr, files


def parse_iso(ts):
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def build_stacks(pulls):
    """Build stacked PR chains/trees from open PR base->head relationships.

    Defends against cyclic base->head references and identifies orphaned stacks
    whose non-main base branch has no open parent PR.
    """
    ordered = sorted(pulls, key=lambda p: p["number"])
    by_num = {p["number"]: p for p in ordered}
    by_head = {}
    for pr in ordered:
        head = pr.get("head") or {}
        if (head.get("repo") or {}).get("full_name") == REPO and head.get("ref") and head.get("ref") != "main":
            by_head.setdefault(head["ref"], pr["number"])

    parent_of = {}
    children_of = defaultdict(list)
    for pr in ordered:
        num = pr["number"]
        base_ref = (pr.get("base") or {}).get("ref", "")
        parent = by_head.get(base_ref)
        if parent is not None and parent != num:
            parent_of[num] = parent
            children_of[parent].append(num)

    visited = set()
    stacks = []

    def walk(root, *, cycle=False):
        members = []
        edges = []
        stack = [root]
        while stack:
            cur = stack.pop()
            if cur in visited:
                continue
            visited.add(cur)
            members.append(cur)
            kids = children_of.get(cur, [])
            for kid in kids:
                edges.append((cur, kid))
            for kid in reversed(kids):
                if kid not in visited:
                    stack.append(kid)
        base_ref = (by_num[root].get("base") or {}).get("ref", "")
        stacks.append({
            "root": root,
            "base": base_ref,
            "orphan": (not cycle) and bool(base_ref) and base_ref != "main",
            "cycle": cycle,
            "members": members,
            "edges": edges,
        })

    for pr in ordered:
        num = pr["number"]
        if num in visited or num in parent_of:
            continue
        base_ref = (pr.get("base") or {}).get("ref", "")
        if children_of.get(num) or (base_ref and base_ref != "main"):
            walk(num, cycle=False)

    # Remaining unvisited PRs with a parent form one or more cycles.
    for pr in ordered:
        num = pr["number"]
        if num not in visited and num in parent_of:
            walk(num, cycle=True)

    stacks.sort(key=lambda s: (not s["cycle"], not s["orphan"], -len(s["members"]), s["root"]))
    return stacks


def _automerge_bucket(reason):
    if reason.startswith("PR 当前为草稿"):
        return "草稿 PR"
    if reason.startswith("目标分支为"):
        return "非 main 目标分支（堆叠 PR）"
    if reason.startswith("含删除或重命名文件"):
        return "含删除或重命名文件"
    if reason.startswith("含自动合并白名单外文件"):
        return "含白名单外文件"
    return reason


def summarize_queue(pulls, details=None, *, now=None, stale_days=DEFAULT_STALE_DAYS, errors=None, fast=False):
    """Aggregate open PRs into topology, health buckets, and automerge funnel."""
    now = now or datetime.now(timezone.utc)
    details = details or {}
    errors = errors or {}
    ordered = sorted(pulls, key=lambda p: p["number"])
    if fast:
        details_state = "fast"
    elif not ordered:
        details_state = "empty"
    elif not details:
        details_state = "failed"
    elif errors:
        details_state = "partial"
    else:
        details_state = "full"

    stacks = build_stacks(ordered)
    conflicting = []
    pending_mergeability = []
    stale_drafts = []
    missing_labels = []
    high_impact = []
    external_forks = []
    repo_unavailable = []
    files_checked = 0
    official_total = 0
    official_path_ready = []
    automerge_blockers = Counter()

    for pr in ordered:
        num = pr["number"]
        full_pr, files = details.get(num, (pr, None))
        labels = [item["name"] for item in full_pr.get("labels", [])]
        author = (full_pr.get("user") or {}).get("login", "unknown")
        base_ref = (full_pr.get("base") or {}).get("ref", "")
        head_repo = ((full_pr.get("head") or {}).get("repo") or {}).get("full_name")
        updated = parse_iso(full_pr.get("updated_at") or full_pr.get("created_at"))
        age_days = max(0, int((now - updated).total_seconds() // 86400)) if updated else 0
        brief = {
            "number": num,
            "title": full_pr.get("title", ""),
            "author": author,
            "base": base_ref,
            "draft": bool(full_pr.get("draft")),
            "age_days": age_days,
            "labels": labels,
        }

        # 三态口径（复用 prereview.mergeability）：False/dirty 为「不可合」；
        # mergeable=null（GitHub 计算中）单列，不得默认视为「可合」。
        # 列表 API 无 mergeable 字段（--fast / 详情失败回退）时字段缺失，不判定、不误报。
        if "mergeable" in full_pr or "mergeable_state" in full_pr:
            mstate = prereview.mergeability(full_pr)
            if mstate == "不可合":
                conflicting.append(brief)
            elif mstate == "计算中":
                pending_mergeability.append(brief)
        if brief["draft"] and age_days >= stale_days:
            stale_drafts.append(brief)
        if not labels:
            missing_labels.append(brief)
        if head_repo is None:
            repo_unavailable.append(brief)
        elif head_repo != REPO:
            external_forks.append({**brief, "head_repo": head_repo})

        if files is not None:
            files_checked += 1
        predicted_labels = label.decide(brief["title"], sorted(files)) if files is not None else []
        if "高影响基建" in labels or "高影响基建" in predicted_labels:
            high_impact.append(brief)

        if files is not None:
            diag = prereview.diagnose_automerge(full_pr, files)
            if diag is not None:
                official_total += 1
                if not diag["reasons"]:
                    official_path_ready.append(brief)
                else:
                    for reason in diag["reasons"]:
                        automerge_blockers[_automerge_bucket(reason)] += 1

    stale_drafts.sort(key=lambda item: (-item["age_days"], item["number"]))
    return {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_open": len(ordered),
        "ready_open": sum(1 for p in ordered if not p.get("draft")),
        "draft_open": sum(1 for p in ordered if p.get("draft")),
        "stale_days": stale_days,
        "details_fetched": bool(details),
        "details_state": details_state,
        "high_impact_complete": (not fast) and files_checked == len(ordered),
        "detail_errors": dict(sorted(errors.items())),
        "stacks": stacks,
        "conflicting": conflicting,
        "mergeability_pending": pending_mergeability,
        "stale_drafts": stale_drafts,
        "missing_labels": missing_labels,
        "high_impact": high_impact,
        "external_forks": external_forks,
        "repo_unavailable": repo_unavailable,
        "automerge_funnel": {
            "official_prs": official_total,
            "path_eligible": official_path_ready,
            "blocker_counts": dict(automerge_blockers.most_common()),
        },
    }


def _fmt_chain(stack):
    members = stack["members"]
    edges = stack.get("edges", [])
    children = defaultdict(list)
    for parent, child in edges:
        children[parent].append(child)
    branching = any(len(kids) > 1 for kids in children.values())

    def walk_tree(node, seen):
        kids = [kid for kid in children.get(node, []) if kid not in seen]
        if not kids:
            return f"#{node}"
        seen = seen | {node}
        if len(kids) == 1:
            return f"#{node} → {walk_tree(kids[0], seen)}"
        return f"#{node} → ({'、'.join(walk_tree(kid, seen) for kid in kids)})"

    if len(members) <= 6:
        chain = walk_tree(stack["root"], set())
    else:
        chain = f"#{members[0]} → #{members[1]} → … → #{members[-2]} → #{members[-1]}"
    flags = []
    if stack["cycle"]:
        flags.append("检测到引用环")
    elif stack["orphan"]:
        flags.append(f"孤立基分支 `{prereview.sanitize_inline(stack['base'])}`")
    else:
        flags.append(f"根 base `{prereview.sanitize_inline(stack['base'])}`")
    if branching and len(members) > 6:
        flags.append("含分叉")
    return f"{chain}（共 {len(members)} 个，{'；'.join(flags)}）"


def _fmt_pr_list(items, *, limit=15, extra=None):
    lines = []
    for item in items[:limit]:
        suffix = f" · {extra(item)}" if extra else ""
        title = prereview.sanitize_inline(item["title"])
        lines.append(f"- #{item['number']}（@{item['author']}{suffix}）`{title}`")
    if len(items) > limit:
        lines.append(f"- … 其余 {len(items) - limit} 个未展开")
    return lines


def _incomplete_note(digest):
    if digest["details_state"] == "fast":
        return "--fast 模式"
    failed = len(digest["detail_errors"])
    return f"详情拉取失败 {failed} 个 PR" if failed else "详情未拉取"


def render_markdown(digest):
    funnel = digest["automerge_funnel"]
    state = digest["details_state"]
    hi_complete = digest.get("high_impact_complete", state in ("full", "empty"))
    hi_mark = "" if hi_complete else "（未完整检查）"
    pending_list = digest.get("mergeability_pending", [])
    pending_note = f" · 合并性计算中 **{len(pending_list)}**" if pending_list else ""
    lines = [
        "## 开放 PR 队列巡检摘要（只读）",
        "",
        (f"快照时间：`{digest['generated_at']}` · 开放 PR 共 **{digest['total_open']}** 个"
         f"（Ready **{digest['ready_open']}** / Draft **{digest['draft_open']}**）"
         f" · 冲突 **{len(digest['conflicting'])}**{pending_note}"
         f" · 滞留 Draft（≥{digest['stale_days']}天）**{len(digest['stale_drafts'])}**"
         f" · 零标签 **{len(digest['missing_labels'])}** · 高影响基建 **{len(digest['high_impact'])}**{hi_mark}"),
        "",
        "### 1. 堆叠 PR 拓扑",
    ]
    if digest["stacks"]:
        for stack in digest["stacks"]:
            lines.append("- " + _fmt_chain(stack))
    else:
        lines.append("- 当前无堆叠分支链")

    lines.extend(["", "### 2. 需关注分桶"])
    if digest["conflicting"]:
        lines.append(f"**合并冲突（{len(digest['conflicting'])}）**")
        lines.extend(_fmt_pr_list(
            digest["conflicting"], extra=lambda x: f"base `{prereview.sanitize_inline(x['base'])}`"))
    elif state in ("full", "empty"):
        lines.append("- 合并冲突：0")
    else:
        lines.append(f"- 合并冲突：未完整检查（{_incomplete_note(digest)}）")

    if pending_list:
        lines.append(f"**合并性计算中（{len(pending_list)}）**"
                     "（`mergeable` 为空，GitHub 可能仍在计算，勿视为已确认可合）")
        lines.extend(_fmt_pr_list(
            pending_list, extra=lambda x: f"base `{prereview.sanitize_inline(x['base'])}`"))

    if digest["high_impact"]:
        head = f"**高影响基建（{len(digest['high_impact'])}"
        head += "）**" if hi_complete else "，仅统计已有标签，未完整检查）**"
        lines.append(head)
        lines.extend(_fmt_pr_list(digest["high_impact"], extra=lambda x: "Draft" if x["draft"] else "Ready"))
    elif hi_complete:
        lines.append("- 高影响基建：0")
    else:
        lines.append(f"- 高影响基建：未完整检查（{_incomplete_note(digest)}，仅统计已有标签）")

    if digest["stale_drafts"]:
        lines.append(f"**滞留 Draft ≥ {digest['stale_days']} 天（{len(digest['stale_drafts'])}）**")
        lines.extend(_fmt_pr_list(digest["stale_drafts"], extra=lambda x: f"已静止 {x['age_days']} 天"))
    else:
        lines.append(f"- 滞留 Draft（≥{digest['stale_days']} 天）：0")

    if digest["missing_labels"]:
        nums = "、".join(f"#{x['number']}" for x in digest["missing_labels"][:20])
        more = f" 等共 {len(digest['missing_labels'])} 个" if len(digest["missing_labels"]) > 20 else ""
        lines.append(f"- **零标签 PR（{len(digest['missing_labels'])}）**：{nums}{more}")
    else:
        lines.append("- 零标签 PR：0")

    if digest["external_forks"]:
        lines.append(f"**外部 Fork PR（{len(digest['external_forks'])}）**")
        lines.extend(_fmt_pr_list(
            digest["external_forks"], extra=lambda x: f"`{prereview.sanitize_inline(x['head_repo'])}`"))
    if digest.get("repo_unavailable"):
        lines.append(f"**源仓库不可见 PR（{len(digest['repo_unavailable'])}）**（可能 Fork 已删除）")
        lines.extend(_fmt_pr_list(digest["repo_unavailable"], extra=lambda x: "head.repo 不可见"))

    lines.extend(["", "### 3. 官方原文自动合并离线漏斗（路径与状态级）"])
    if state == "fast":
        lines.append("- `--fast` 模式跳过逐 PR 文件清单查询")
    elif state == "failed":
        lines.append("- 逐 PR 文件清单拉取全部失败，本项未检查")
    else:
        if state == "partial":
            lines.append(f"- 详情拉取失败 {len(digest['detail_errors'])} 个 PR，以下仅统计成功拉取的部分")
        if funnel["official_prs"] == 0:
            lines.append("- 当前无新增、修改或删除（A/M/D/R）状态的版本正文开放 PR")
        else:
            lines.append(
                f"- 触及版本正文的开放 PR 共 **{funnel['official_prs']}** 个："
                f"路径与状态满足自合条件（待正文/官网核验）**{len(funnel['path_eligible'])}** 个"
            )
            if funnel["path_eligible"]:
                names = "、".join(f"#{x['number']}" for x in funnel["path_eligible"][:15])
                more = (f" 等共 {len(funnel['path_eligible'])} 个"
                        if len(funnel["path_eligible"]) > 15 else "")
                lines.append("  - 候选：" + names + more)
            for reason, count in funnel["blocker_counts"].items():
                lines.append(f"  - 阻断原因「{reason}」：{count} 个")

    if digest["detail_errors"]:
        errs = "、".join(f"#{n}" for n in digest["detail_errors"])
        lines.extend(["", f"> 注：以下 PR 详情拉取失败已跳过：{errs}"])

    return "\n".join(lines) + "\n"


def _fetch_detail_with_retry(number):
    last_exc = None
    for attempt in range(2):
        try:
            return fetch_pr_detail(number)
        except (OSError, subprocess.SubprocessError) as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(RETRY_DELAY)
    raise last_exc


def collect_details(pulls, *, workers=MAX_WORKERS):
    details = {}
    errors = {}
    if not pulls:
        return details, errors
    with ThreadPoolExecutor(max_workers=min(workers, len(pulls))) as pool:
        futures = {pool.submit(_fetch_detail_with_retry, pr["number"]): pr["number"] for pr in pulls}
        for future, number in futures.items():
            try:
                details[number] = future.result()
            except (ValueError, KeyError, OSError, AttributeError, subprocess.SubprocessError) as exc:
                errors[number] = str(exc)
    return details, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    fmt = parser.add_mutually_exclusive_group()
    fmt.add_argument("--markdown", action="store_true", help="输出 Markdown 巡检报告（默认）")
    fmt.add_argument("--json", action="store_true", help="输出结构化 JSON")
    parser.add_argument("--stale-days", type=int, default=DEFAULT_STALE_DAYS,
                        help=f"判定 Draft 滞留的天数阈值（默认 {DEFAULT_STALE_DAYS}）")
    parser.add_argument("--fast", action="store_true",
                        help="只调用 1 次开放 PR 列表接口；跳过逐 PR 冲突与文件清单检查（高敏仅统计已有标签）")
    args = parser.parse_args()

    pulls = open_pulls()
    details, errors = ({}, {}) if args.fast else collect_details(pulls)
    digest = summarize_queue(pulls, details, stale_days=args.stale_days, errors=errors, fast=args.fast)
    if args.json:
        print(json.dumps(digest, ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(render_markdown(digest))


if __name__ == "__main__":
    main()
