"""Pure-offline PR pre-review diagnostics and conditional sticky comment.

Run strictly from trusted main. Read PR metadata via `gh api` and PR file blobs
via `git show` as inert data; never checkout/execute PR code and never fetch
external government websites.

Failure contract (口径同 label.py): every failed `gh`/git call must surface —
prereview.py exits non-zero with greppable ``[prereview-read-failure]`` /
``[prereview-write-failure]`` lines so the job goes red, and a 401/403 permission-class
rejection aborts the whole round with exit 3. A failed PR blob fetch is a deliberate
degrade (path-level check still valid) but still prints ``[prereview-blob-degraded]``,
never a silent (None, None). 零新增远端写调用：唯一写路径仍是既有预审评论 POST/PATCH，
不做任何写前探针。
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

import automerge
from board import REPO
import label
from progress import END, START
from versions import fields, strip_banner

MARKER = "<!-- cn-law-files:prereview -->"
META_PREFIX = "<!-- cn-law-files:prereview-meta "
META_RE = re.compile(r"<!-- cn-law-files:prereview-meta (\{[^\n]*\}) -->")
BOT_LOGIN = "github-actions[bot]"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
BOOK_PATH = re.compile(r"^collections/B\d+/book\.json$")
INDEX_PAGE = re.compile(r"^corpus/索引/[^/]+/[0-9]+/README\.md$")
DIST_TOP = re.compile(r"^dist/[^/]+$")
OFFICIAL_URL = re.compile(r"^https://(?:(?:[a-z0-9-]+\.)+gov\.cn|news\.12371\.cn)/[^\s]+$")
COLLECTION_PATH = re.compile(r"^(collections/|rawdata/|CATALOG\.md$|registry/)")
CORRECTION_PATH = re.compile(r"^(history/核对记录/|errata/)")
CORRECTION_TITLE = re.compile(r"纠错|更正|勘误|核对记录|异文")
TOOLING_PATH = re.compile(r"^(scripts/|\.github/|AGENTS\.md$|\.agents/|CONTRIBUTING\.md$|docs/)")
TEMPLATE_PLACEHOLDERS = (
    "面向未看过前序对话的审查者，一句话说明本 PR 改了什么",
    "面向未看过前序对话的审查者，说明解决的问题、改动边界及验收标准",
    "（如 `[V001-...]`、`B101`、或 `Closes #123`",
    "（发布机关官网或国家法律法规数据库链接 + `YYYY-MM-DD`）",
)
TRACK_LINKS = {
    "官方原文": ".agents/skills/law-review/tracks/official.md",
    "书目与原件": ".agents/skills/law-review/tracks/collection.md",
    "纠错与核对": ".agents/skills/law-review/tracks/correction.md",
    "工具与治理": ".agents/skills/law-review/tracks/tooling.md",
}
STATUS_MAP = {"added": "A", "modified": "M", "removed": "D", "renamed": "R",
              "A": "A", "M": "M", "D": "D", "R": "R"}
MAX_BLOB_INSPECT = 500
READ_FAILURE_MARKER = "[prereview-read-failure]"
WRITE_FAILURE_MARKER = "[prereview-write-failure]"
BLOB_DEGRADE_MARKER = "[prereview-blob-degraded]"
CALL_NUMBER_RE = re.compile(r"/(?:pulls|issues)/(\d+)(?:[/?#]|$)")
WRITE_METHODS = ("POST", "PATCH", "PUT", "DELETE")

PERMISSION_HINT = ("成因同 PR #180 事故：GITHUB_TOKEN 权限不足时同一轮内每个 PR 都会重复 403。"
                   "请检查 .github/workflows/label.yml 的 permissions（pull-requests: read/write、"
                   "issues: write）与组织/仓库级 workflow token 设置后重跑。")


class PrereviewGhError(subprocess.SubprocessError):
    """A gh/git call failed; carries captured stderr so 403/500 detail survives.

    Subclasses SubprocessError (not RuntimeError, unlike label.LabelWriteError) so the
    existing deliberate fallbacks — repo_remote 的 remote 探测、fetch_pr_blobs 的降级、
    diagnose_automerge 的提交对象读取—— keep catching it unchanged; only main turns it
    into a visible job failure.
    """

    def __init__(self, number, call, status, detail, write=False):
        self.number, self.call = number, call
        self.status = status or "unknown"
        self.write = write
        self.detail = (detail or "")[:400]
        self.marker = WRITE_FAILURE_MARKER if write else READ_FAILURE_MARKER
        super().__init__(f"pr#{number} call={call} status={self.status} detail={self.detail}")


def _call_context(args):
    """Derive (number, call, write) from a gh/git argv for failure reports."""
    argv = [str(a) for a in args]
    joined = " ".join(argv)
    m = CALL_NUMBER_RE.search(joined)
    number = int(m.group(1)) if m else None
    method = "GET"
    if "-X" in argv and argv.index("-X") + 1 < len(argv):
        method = argv[argv.index("-X") + 1].upper()
    endpoint = next((a for a in argv if a.startswith("repos/")), "")
    call = f"{method} {endpoint}" if endpoint else " ".join(argv[:2])
    return number, call, method in WRITE_METHODS


def run(*args, input_text=None):
    """External call with captured stderr: non-zero exit raises PrereviewGhError.

    Never let gh's error output die in the job log's stderr soup — the status code and
    detail travel on the typed error so main can print greppable marker lines and exit
    non-zero.
    """
    proc = subprocess.run(args, input=input_text, text=True, capture_output=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or f"exit={proc.returncode}"
        number, call, write = _call_context(args)
        raise PrereviewGhError(number, call, label.http_status(detail), detail, write=write)
    return proc.stdout.strip()


def run_raw(*args):
    return subprocess.check_output(args, text=True)


def sanitize_inline(text):
    return text.replace("`", "'").replace("\n", " ").strip()


def fmt_paths(paths, limit=5):
    shown = [f"`{sanitize_inline(p)}`" for p in paths[:limit]]
    if len(paths) > limit:
        shown.append(f"等共 {len(paths)} 个")
    return "、".join(shown)


def open_pulls():
    raw = run("gh", "api", "--paginate", "--slurp",
              f"repos/{REPO}/pulls?state=open&per_page=100")
    pages = json.loads(raw) if raw else []
    return [pr for page in pages for pr in page]


def pull_file_entries(number):
    raw = run("gh", "api", "--paginate", "--slurp",
              f"repos/{REPO}/pulls/{number}/files?per_page=100")
    pages = json.loads(raw) if raw else []
    return {entry["filename"]: STATUS_MAP.get(entry.get("status", ""), entry.get("status", ""))
            for page in pages for entry in page if entry.get("filename")}


def find_child_prs(pr, all_open):
    """Return open PR numbers whose base branch is this PR's head branch in REPO."""
    head = pr.get("head") or {}
    head_ref = head.get("ref")
    head_repo = (head.get("repo") or {}).get("full_name")
    if not head_ref or head_repo != REPO:
        return []
    return sorted(
        other["number"]
        for other in all_open
        if other["number"] != pr["number"]
        and (other.get("base") or {}).get("ref") == head_ref
    )


def classify_tracks(title, files):
    """Route changed files to law-review tracks and high-impact flag."""
    tracks = []
    if any(label.OFFICIAL_PATHS.match(f) for f in files):
        tracks.append("官方原文")
    if any(COLLECTION_PATH.match(f) for f in files):
        tracks.append("书目与原件")
    has_non_gen_history = any(
        f.startswith("history/") and f not in ("history/README.md", "history/馆藏版本.tsv")
        for f in files
    )
    if any(CORRECTION_PATH.match(f) for f in files) or has_non_gen_history or CORRECTION_TITLE.search(title):
        tracks.append("纠错与核对")
    if any(TOOLING_PATH.match(f) for f in files) or label.TOOL_TITLE.match(title):
        tracks.append("工具与治理")
    if not tracks and files:
        tracks.append("工具与治理")
    high_impact = any(label.HIGH_IMPACT_PATHS.match(f) for f in files)
    return tracks, high_impact


def _check_readme_outside(old_text, new_text):
    if START not in old_text or END not in old_text or START not in new_text or END not in new_text:
        return False
    return (old_text.split(START)[0], old_text.split(END)[-1]) == (
        new_text.split(START)[0], new_text.split(END)[-1]
    )


def _check_book_only_fills_paths(old_text, new_text, version_set):
    old = json.loads(old_text)
    new = json.loads(new_text)
    a, b = old.pop("条目"), new.pop("条目")
    if old != new or len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x != y:
            if x.get("路径") or y.get("路径") not in version_set:
                return False
            if not all(x.get(k) == y.get(k) for k in ("名称", "定位", "版本")):
                return False
    return True


def _check_version_offline(text):
    if not text.startswith("---\n") or "\n---\n" not in text:
        raise ValueError("缺少版本头信息")
    header, body_raw = text.split("\n---\n", 1)
    meta = fields(header[4:])
    body = strip_banner(body_raw)
    if not (meta.get("获取方式") == "官方原文" and meta.get("校对状态") == "机器校验"
            and "待核" not in body):
        raise ValueError("仅自动合并无待核项的机器校验官方原文")
    url = meta.get("来源", "")
    if not OFFICIAL_URL.fullmatch(url):
        raise ValueError("官网域名未收录")
    title = automerge.compact(meta.get("名称", ""))
    parts = body.strip().split("\n", 1)
    content = automerge.compact(re.sub(r"^#{2,6} +", "", parts[1], flags=re.M)) if len(parts) > 1 else ""
    if not (content and title):
        raise ValueError("正文为空")


def diagnose_automerge(pr, file_statuses, before_blob=None, after_blob=None):
    """Pure-offline structural mirror of automerge.eligible() + replacement()."""
    norm = {p: STATUS_MAP.get(st, st) for p, st in file_statuses.items()}
    versions = sorted(p for p, st in norm.items()
                      if st in ("A", "M") and label.OFFICIAL_PATHS.match(p))
    if not versions:
        removed = sorted(p for p, st in norm.items()
                         if st in ("D", "R") and label.OFFICIAL_PATHS.match(p))
        if not removed:
            return None
        return {
            "version_count": 0,
            "blobs_checked": False,
            "truncated": False,
            "eligible_offline": False,
            "reasons": ["含删除或重命名文件：" + fmt_paths(removed)],
        }

    reasons = []
    if pr.get("draft"):
        reasons.append("PR 当前为草稿（转为 Ready 后才进入自动合并）")
    base_ref = (pr.get("base") or {}).get("ref", "")
    if base_ref != "main":
        reasons.append(f"目标分支为 `{sanitize_inline(base_ref)}` 而非 `main`（堆叠 PR 需前序合入并切回 `main`）")

    bad_status = sorted(p for p, st in norm.items() if st not in ("A", "M"))
    if bad_status:
        reasons.append("含删除或重命名文件：" + fmt_paths(bad_status))

    version_set = set(versions)
    allowed = {"corpus/INDEX.md", "DASHBOARD.md", "REGISTRY.md",
               "history/README.md", "history/馆藏版本.tsv"} | version_set
    for p in versions:
        allowed.update(str(Path(p).parents[1] / name) for name in ("README.md", "metadata.yaml"))

    outside_files = []
    book_blockers = []
    readme_blocked = False
    blobs_available = before_blob is not None and after_blob is not None

    for p in sorted(norm):
        st = norm[p]
        if st not in ("A", "M"):
            continue
        if p in allowed or INDEX_PAGE.fullmatch(p) or DIST_TOP.fullmatch(p) or p.startswith("dist/corpus/"):
            continue
        if p == "README.md":
            if blobs_available:
                try:
                    if not _check_readme_outside(before_blob(p), after_blob(p)):
                        readme_blocked = True
                except (ValueError, KeyError, OSError, subprocess.SubprocessError):
                    readme_blocked = True
        elif BOOK_PATH.fullmatch(p) and st == "M":
            if blobs_available:
                try:
                    if not _check_book_only_fills_paths(before_blob(p), after_blob(p), version_set):
                        book_blockers.append(p)
                except (ValueError, KeyError, OSError, subprocess.SubprocessError):
                    book_blockers.append(p)
        else:
            outside_files.append(p)

    if readme_blocked:
        reasons.append("`README.md` 改动超出了自动覆盖率统计区块")
    if outside_files:
        reasons.append("含自动合并白名单外文件：" + fmt_paths(outside_files))
    if book_blockers:
        reasons.append("书目映射超出纯补填未关联路径范围：" + fmt_paths(book_blockers))

    blobs_checked = False
    truncated = False
    if blobs_available:
        blobs_checked = True
        inspect_list = versions[:MAX_BLOB_INSPECT]
        truncated = len(versions) > MAX_BLOB_INSPECT
        buckets = defaultdict(list)
        for p in inspect_list:
            try:
                new_text = after_blob(p)
                if norm[p] == "M":
                    automerge.replacement(before_blob(p), new_text)
                _check_version_offline(new_text)
            except (ValueError, KeyError) as exc:
                buckets[str(exc)].append(p)
            except (OSError, subprocess.SubprocessError):
                buckets["无法读取提交对象"].append(p)
        for msg, paths in buckets.items():
            reasons.append(f"{msg}（{len(paths)} 份，如 {fmt_paths(paths, limit=3)}）")
        if truncated:
            reasons.append(f"版本数超过单次离线检查上限（已抽检前 {MAX_BLOB_INSPECT}/{len(versions)} 份）")

    return {
        "version_count": len(versions),
        "blobs_checked": blobs_checked,
        "truncated": truncated,
        "eligible_offline": not reasons and blobs_checked,
        "reasons": reasons,
    }


def mergeability(pr):
    """三态合并性：False/dirty 为「不可合」；mergeable 为 null 且未确认 dirty
    为「计算中」（GitHub 可能仍在算，宽容不阻断，但不得冒充已确认可合）。"""
    if pr.get("mergeable") is False or pr.get("mergeable_state") == "dirty":
        return "不可合"
    if pr.get("mergeable") is None:
        return "计算中"
    return "可合"


def summarize_pending(results):
    pending = sum(1 for r in results if r.get("可合性") == "计算中")
    if not pending:
        return None
    return (f"告警: 合并性计算中 {pending} 个"
            "（`mergeable` 为空，GitHub 可能仍在计算；本轮未阻断，勿视为已确认可合）")


def check_hygiene(pr, files, tracks, high_impact, child_prs):
    """Advisory PR form, conflict, and stacked-branch hints. Never blocks merge."""
    notes = []
    body = (pr.get("body") or "").strip()
    if len(re.sub(r"\s+", "", body)) < 15:
        notes.append("PR 说明为空或过于简短，建议补充范围、同版依据与校验结果")
    elif any(token in body for token in TEMPLATE_PLACEHOLDERS):
        notes.append("PR 说明中仍保留模板占位提示，建议替换为本批实际信息")

    if any(f.startswith("scripts/") for f in files) and not re.search(r"unittest|单测|测试", body, re.I):
        notes.append("改动涉及 `scripts/`，建议在说明中注明 `python3 -m unittest discover -s scripts` 回归结果")

    if high_impact and not re.search(r"在途|堆叠|影响|兼容|过渡", body):
        notes.append("改动命中「高影响基建」，建议补充对在途/堆叠 PR 的兼容性与影响评估")

    if pr.get("mergeable") is False or pr.get("mergeable_state") == "dirty":
        notes.append("当前与目标分支存在合并冲突（`dirty`），建议同步目标分支并解决冲突")
    elif pr.get("mergeable") is None:
        notes.append("合并性计算中（`mergeable` 为空，GitHub 可能尚未算完），"
                     "本轮按宽容放行并单独计数，勿视为已确认可合")

    base_ref = (pr.get("base") or {}).get("ref", "")
    if base_ref and base_ref != "main":
        notes.append(f"堆叠 PR：当前目标分支为 `{sanitize_inline(base_ref)}`，前序 PR 合入后请将 base 切回 `main`")

    if child_prs:
        refs = "、".join(f"#{n}" for n in child_prs)
        notes.append(f"存在以此分支为 base 的开放堆叠子 PR（{refs}）：合并前请先调整子 PR 的 base，切勿删除本分支")

    return notes


def should_comment(labels_list, high_impact, automerge_diag, hygiene_notes):
    """Stay silent on clean, offline-eligible pure official-text PRs."""
    if high_impact:
        return True
    if any(name in labels_list for name in ("需人工复核", "工具脚本", "治理")):
        return True
    if automerge_diag is not None and not automerge_diag["eligible_offline"]:
        return True
    if hygiene_notes:
        return True
    return False


def build_meta(pr, child_prs):
    body_digest = hashlib.sha256(
        ((pr.get("title") or "") + "\n" + (pr.get("body") or "")).encode("utf-8")
    ).hexdigest()[:12]
    base_digest = hashlib.sha256(
        ((pr.get("base") or {}).get("ref") or "").encode("utf-8")
    ).hexdigest()[:12]
    return {
        "sha": (pr.get("head") or {}).get("sha", ""),
        "base": base_digest,
        "draft": bool(pr.get("draft")),
        "mergeable": pr.get("mergeable"),
        "可合性": mergeability(pr),
        "children": child_prs,
        "body": body_digest,
    }


def render_comment(pr, labels_list, tracks, high_impact, automerge_diag, hygiene_notes, meta, *, clean_update=False):
    meta_line = f"{META_PREFIX}{json.dumps(meta, ensure_ascii=False, sort_keys=True)} -->"
    if clean_update:
        if automerge_diag is None:
            detail = "- **离线预检通过**：当前改动不涉及自动合并范围（无新增或补全的官方原文版本正文）。"
        else:
            detail = (f"- **离线预检通过**：共 {automerge_diag['version_count']} 份官方原文满足结构性自动合并条件，"
                      "静候 `official-merge.yml` 联网核验与自动合并。")
        return "\n".join([
            MARKER,
            meta_line,
            "### 自动预审摘要（提示性，不阻断合并）",
            "",
            detail,
        ]) + "\n"

    track_links = "、".join(
        f"[{name}](https://github.com/{REPO}/blob/main/{TRACK_LINKS[name]})"
        for name in tracks if name in TRACK_LINKS
    ) or "无"
    review_entry = f"https://github.com/{REPO}/blob/main/.agents/skills/law-review/SKILL.md"
    protocol_entry = f"https://github.com/{REPO}/blob/main/.agents/skills/law-review/protocol.md"
    lines = [
        MARKER,
        meta_line,
        "### 自动预审摘要（提示性，不阻断合并）",
        "",
        f"- **命中审查轨道**：{track_links}（[审查入口]({review_entry}) · [输出协议]({protocol_entry})）",
    ]
    if high_impact:
        lines.append("- **高影响基建**：已触发（改动涉及工作流、核心校验脚本、治理入口、Skill 或 `registry/`，请重点复核对在途与堆叠 PR 的兼容影响）")
    if labels_list:
        lines.append("- **判定标签**：" + "、".join(f"`{name}`" for name in labels_list))

    if automerge_diag is not None:
        count = automerge_diag["version_count"]
        if automerge_diag["eligible_offline"]:
            lines.append(f"- **自动合并离线预检**：通过（{count} 份官方原文满足离线结构条件，仍待 `official-merge.yml` 联网比对）")
        else:
            status = "不会自动合并" if automerge_diag["reasons"] else "仅完成路径级检查（未读取提交对象）"
            lines.append(f"- **自动合并离线预检**：{status}（涉及 {count} 份版本正文）")
            for reason in automerge_diag["reasons"]:
                lines.append(f"  - {reason}")

    if hygiene_notes:
        lines.append("- **表单与协作提示**：")
        for note in hygiene_notes:
            lines.append(f"  - {note}")

    lines.extend([
        "",
        "> 基于主干只读离线预检（不执行 PR 代码、不联网抓官网），仅作提示，不影响 `check` 门禁与自动合并判定。",
    ])
    return "\n".join(lines) + "\n"


def repo_remote():
    """Choose local remote pointing at REPO, falling back to public HTTPS URL."""
    for name in ("origin", "upstream"):
        try:
            url = run("git", "remote", "get-url", name)
        except (OSError, subprocess.SubprocessError):
            continue
        if REPO in url:
            return name
    return f"https://github.com/{REPO}.git"


def fetch_pr_blobs(pr):
    """Fetch base & head commits read-only without checkout; return (before_fn, after_fn) or (None, None).

    (None, None) stays a deliberate degrade — 路径级检查仍然有效 — but it must be visible:
    the failing git stderr is captured and printed as a greppable [prereview-blob-degraded]
    line instead of dying in DEVNULL.
    """
    number = pr["number"]
    base_sha = (pr.get("base") or {}).get("sha", "")
    head_sha = (pr.get("head") or {}).get("sha", "")
    if not (SHA_RE.fullmatch(base_sha) and SHA_RE.fullmatch(head_sha)):
        return None, None
    remote = repo_remote()
    merge_base = None
    reason = None
    try:
        proc = subprocess.run(
            ["git", "fetch", "--no-tags", remote, base_sha, f"refs/pull/{number}/head"],
            capture_output=True, text=True, timeout=60,
        )
        if proc.returncode != 0:
            reason = (proc.stderr or proc.stdout or "").strip() or f"exit={proc.returncode}"
        else:
            merge_base = run("git", "merge-base", base_sha, head_sha)
    except (OSError, subprocess.SubprocessError) as exc:
        reason = (getattr(exc, "stderr", None) or str(exc) or "").strip() or repr(exc)
    if reason is not None:
        print(f"{BLOB_DEGRADE_MARKER} #{number} 无法读取 PR 提交对象，本条降级为仅路径级检查："
              f"{reason[:300]}", file=sys.stderr)
        return None, None

    def make_reader(commit):
        cache = {}

        def reader(path):
            if path not in cache:
                cache[path] = run_raw("git", "show", f"{commit}:{path}")
            return cache[path]

        return reader

    return make_reader(merge_base), make_reader(head_sha)


def find_existing_comment(number):
    raw = run("gh", "api", "--paginate", "--slurp",
              f"repos/{REPO}/issues/{number}/comments?per_page=100")
    pages = json.loads(raw) if raw else []
    for page in pages:
        for comment in page:
            login = (comment.get("user") or {}).get("login")
            body = comment.get("body") or ""
            if login == BOT_LOGIN and MARKER in body:
                return comment
    return None


def parse_existing_meta(comment):
    if not comment:
        return None
    match = META_RE.search(comment.get("body") or "")
    if not match:
        return None
    try:
        return json.loads(match.group(1))
    except ValueError:
        return None


def sync_comment(number, body, existing, *, dry_run=False):
    if existing and (existing.get("body") or "").strip() == body.strip():
        print(f"#{number} 预审评论无变化")
        return "unchanged"
    if dry_run:
        action = "update" if existing else "create"
        print(f"[dry-run] #{number} 拟{('更新' if existing else '新建')}预审评论")
        return f"dry-run:{action}"
    payload = json.dumps({"body": body}, ensure_ascii=False)
    if existing:
        run("gh", "api", "-X", "PATCH",
            f"repos/{REPO}/issues/comments/{existing['id']}",
            "--input", "-", input_text=payload)
        print(f"#{number} 已更新预审评论")
        return "updated"
    run("gh", "api", "-X", "POST",
        f"repos/{REPO}/issues/{number}/comments",
        "--input", "-", input_text=payload)
    print(f"#{number} 已发布预审评论")
    return "created"


def inspect_pr(number, all_open, *, dry_run=False, allow_comment=True, skip_unchanged_blobs=False):
    pr = json.loads(run("gh", "api", f"repos/{REPO}/pulls/{number}"))
    child_prs = find_child_prs(pr, all_open)
    meta = build_meta(pr, child_prs)
    existing = find_existing_comment(number) if allow_comment else None

    if skip_unchanged_blobs and existing and parse_existing_meta(existing) == meta:
        print(f"#{number} 提交与状态未变，跳过重复预检")
        return {
            "number": number,
            "可合性": mergeability(pr),
            "tracks": [],
            "high_impact": False,
            "automerge": None,
            "hygiene": [],
            "comment_action": "skipped-unchanged",
        }

    file_statuses = pull_file_entries(number)
    files = sorted(file_statuses)
    labels_list = label.decide(pr.get("title", ""), files)
    tracks, high_impact = classify_tracks(pr.get("title", ""), files)

    before_blob, after_blob = (None, None)
    if any(label.OFFICIAL_PATHS.match(f) for f in files):
        before_blob, after_blob = fetch_pr_blobs(pr)
    automerge_diag = diagnose_automerge(pr, file_statuses, before_blob, after_blob)
    hygiene_notes = check_hygiene(pr, files, tracks, high_impact, child_prs)
    need_comment = should_comment(labels_list, high_impact, automerge_diag, hygiene_notes)

    comment_action = "silent"
    if allow_comment:
        if need_comment:
            body = render_comment(pr, labels_list, tracks, high_impact, automerge_diag, hygiene_notes, meta)
            comment_action = sync_comment(number, body, existing, dry_run=dry_run)
        elif existing:
            body = render_comment(pr, labels_list, tracks, high_impact, automerge_diag, hygiene_notes, meta,
                                  clean_update=True)
            comment_action = sync_comment(number, body, existing, dry_run=dry_run)
        else:
            print(f"#{number} 离线预检无告警，保持评论区静默")

    return {
        "number": number,
        "可合性": mergeability(pr),
        "tracks": tracks,
        "high_impact": high_impact,
        "automerge": automerge_diag,
        "hygiene": hygiene_notes,
        "comment_action": comment_action,
    }


def format_step_summary(results):
    lines = [
        "## PR 离线预审摘要",
        "",
        "| PR | 合并性 | 命中轨道 | 高影响基建 | 自动合并离线预检 | 协作/表单提示 | 评论动作 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in results:
        if item.get("error"):
            lines.append(f"| #{item['number']} | — | — | — | 异常：{sanitize_inline(item['error'])} | — | error |")
            continue
        tracks = "、".join(item["tracks"]) or "—"
        hi = "是" if item["high_impact"] else "—"
        am = item["automerge"]
        if am is None:
            am_text = "不适用"
        elif am["eligible_offline"]:
            am_text = f"通过（{am['version_count']} 份）"
        elif am["reasons"]:
            am_text = f"阻塞（{len(am['reasons'])} 项）"
        else:
            am_text = "未读正文"
        hygiene = f"{len(item['hygiene'])} 项" if item["hygiene"] else "—"
        lines.append(f"| #{item['number']} | {item.get('可合性') or '—'} | {tracks} | {hi} | {am_text} | {hygiene} | `{item['comment_action']}` |")
    pending_line = summarize_pending(results)
    if pending_line:
        lines.extend(["", f"> {pending_line}"])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("number", nargs="?", type=int, help="单个 PR 编号")
    group.add_argument("--sha", help="按 head SHA 匹配所有开放 PR（不限目标分支）")
    group.add_argument("--all-open", action="store_true", help="扫描全部开放 PR")
    parser.add_argument("--dry-run", action="store_true", help="仅打印并写摘要，不发评论")
    parser.add_argument("--no-comment", action="store_true", help="禁用 PR 评论，只输出诊断")
    parser.add_argument("--summary-file", type=Path, help="追加写入 Markdown 摘要文件路径")
    args = parser.parse_args()

    all_open = open_pulls()
    if args.number is not None:
        targets = [args.number]
        skip_unchanged = False
    elif args.sha is not None:
        if not SHA_RE.fullmatch(args.sha):
            parser.error("无效的 40 位提交 SHA")
        targets = [pr["number"] for pr in all_open if (pr.get("head") or {}).get("sha") == args.sha]
        skip_unchanged = False
    else:
        targets = [pr["number"] for pr in all_open]
        skip_unchanged = True

    results = []
    # gh/read 或评论写失败不得「跳过并退出 0」：逐条打印可检索 marker，汇总后非零退出，
    # 权限类 401/403 首个即中断整轮（同一 token 后续 PR 必然重复撞墙）。
    failures = []

    def flush_summary():
        if args.summary_file and results:
            with args.summary_file.open("a", encoding="utf-8") as stream:
                stream.write(format_step_summary(results))

    for number in targets:
        try:
            results.append(inspect_pr(
                number, all_open,
                dry_run=args.dry_run,
                allow_comment=not args.no_comment,
                skip_unchanged_blobs=skip_unchanged,
            ))
        except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
            gh_call = isinstance(exc, PrereviewGhError)
            detail = exc.detail if gh_call else (
                (getattr(exc, "stderr", None) or str(exc) or "").strip()[:400])
            status = exc.status if gh_call else (label.http_status(detail) or "unknown")
            call = exc.call if gh_call else "inspect"
            marker = exc.marker if gh_call else READ_FAILURE_MARKER
            failures.append(exc)
            print(f"#{number} 预审跳过：{exc}")
            print(f"{marker} pr#{number} call={call} status={status} detail={detail}",
                  file=sys.stderr)
            results.append({"number": number, "error": str(exc)})
            if status in ("401", "403"):
                flush_summary()
                print(f"{marker} #{number} 权限类调用失败（status={status}），中断整轮扫描。{PERMISSION_HINT}",
                      file=sys.stderr)
                raise SystemExit(3)

    flush_summary()
    pending_line = summarize_pending(results)
    if pending_line:
        print(pending_line)
    if failures:
        writes = sum(1 for exc in failures if getattr(exc, "write", False))
        marker = WRITE_FAILURE_MARKER if writes else READ_FAILURE_MARKER
        print(f"{marker} 汇总：{len(failures)}/{len(targets)} 个 PR 预审调用失败"
              f"（其中评论写失败 {writes} 个），prereview.py 以非零退出使 job 可见失败。",
              file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
