"""Publish a checked branch to its predecessor and update the book card."""
import argparse
import re
import subprocess
from pathlib import Path

import board
from board import REPO, snapshot


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def base_for(key, part):
    if part < 1:
        raise ValueError("批次从 01 开始")
    return "main" if part == 1 else f"work/{key}/{part-1:02d}"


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
    if not args.body.read_text().strip() or run("gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner") != REPO:
        parser.error("请核对仓库与 PR 正文")
    if key.startswith("L"):
        board.PROJECT = board.LAW_PROJECT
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
    subprocess.run(["python3", "scripts/board.py", "update", key, "--status", "待合并" if key.startswith("L") else "待审核", "--prs", prs] + (["--laws"] if key.startswith("L") else []), check=True)


if __name__ == "__main__":
    main()
