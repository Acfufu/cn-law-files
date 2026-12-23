"""Publish a checked branch to its predecessor and update the book card."""
import argparse
import re
import subprocess
from pathlib import Path

import automerge
import board
from board import REPO, snapshot


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def base_for(key, part):
    if part < 1:
        raise ValueError("批次从 01 开始")
    return "main" if part == 1 else f"work/{key}/{part-1:02d}"


def template_for(key):
    if key.startswith("L"):
        return ".github/PULL_REQUEST_TEMPLATE/official.md"
    if key.startswith("B"):
        return ".github/PULL_REQUEST_TEMPLATE/correction.md"
    raise ValueError(f"template_for 仅支持 B/L 任务号：{key}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("title")
    parser.add_argument("body", type=Path)
    args = parser.parse_args()
    branch = run("git", "branch", "--show-current")
    match = re.fullmatch(r"work/([BL]\d{3,})/(\d{2,})", branch)
    if not match or run("git", "status", "--porcelain"):
        parser.error("请先在 work/Bxxx/01 等分支完成提交并保持工作区干净")
    key, part = match[1], int(match[2])
    if not args.body.is_file() or not args.body.read_text().strip():
        parser.error(f"请先准备非空 PR 正文文件（可参考 {template_for(key)}）")
    if run("gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner") != REPO:
        parser.error("请核对当前仓库是否为 " + REPO)
    user, _, _, items = snapshot()
    if items[key].get("认领人") != user:
        parser.error("请先认领")
    base = base_for(key, part)
    if part > 1:
        state = run("gh", "pr", "view", base, "--json", "state", "--jq", ".state")
        if state == "MERGED":
            base = "main"
        elif state != "OPEN":
            parser.error("前序 PR 未合并且已关闭")
    run("git", "fetch", "origin", base)
    if base != "main":
        run("git", "merge-base", "--is-ancestor", "FETCH_HEAD", "HEAD")
    run("git", "diff", "--check", "FETCH_HEAD...HEAD")
    subprocess.run(["python3", "scripts/check.py"], check=True)
    subprocess.run(["git", "push", "-u", "origin", branch], check=True)
    url = run("gh", "pr", "create", "--base", base, "--head", branch, "--title", f"[{key}/{part:02d}] {args.title}",
              "--body-file", str(args.body))
    print(url)
    prs = (items[key].get("关联 PR", "") + " " + url).strip()
    update = ["python3", "scripts/board.py", "update", key, "--prs", prs]
    if key.startswith("L"):
        update.append("--laws")
    subprocess.run(update + ["--status", "处理中"], check=True)
    if base == "main":
        try:
            merged = automerge.merge(int(url.rsplit("/", 1)[-1]))
        except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
            print(f"PR 已提交，未自动合并：{exc}")
            return
        if merged:
            print("官网原文已合并", url)
            progress = snapshot()[3][key].get("进度", "")
            status = "已完成" if board.complete(progress) else "处理中"
            subprocess.run(update + ["--status", status], check=True)


if __name__ == "__main__":
    main()
