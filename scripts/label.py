"""Add path- and title-derived labels to PRs. Run from trusted main; read PR data as blobs only."""
import argparse
import json
import re
import subprocess

from board import REPO

GOVERNANCE_PATHS = re.compile(r"^(\.github/|CONTRIBUTING\.md$|README\.md$|DASHBOARD\.md$|docs/)")
OFFICIAL_PATHS = re.compile(r"^corpus/.+/versions/\d{4}-\d{2}-\d{2}\.md$")
TOOL_TITLE = re.compile(r"^[a-z][a-z0-9_.]*:")
# Generated artifacts kept in sync by check.py; never a review signal.
GENERATED_PATHS = re.compile(r"^dist/")


def run(*args, input_text=None):
    return subprocess.check_output(args, input=input_text, text=True).strip()


def decide(title, files):
    """Return labels for a PR title and file list. Additive only; never removes."""
    labels = []
    if files and all(GOVERNANCE_PATHS.match(f) for f in files):
        labels.append("治理")
    if any(OFFICIAL_PATHS.match(f) for f in files):
        labels.append("官方原文")
    if any(f.startswith(("scripts/", "docs/")) for f in files) or TOOL_TITLE.match(title):
        labels.append("工具脚本")
    outside = [f for f in files
               if not (OFFICIAL_PATHS.match(f) or GOVERNANCE_PATHS.match(f)
                       or GENERATED_PATHS.match(f))]
    if outside:
        labels.append("需人工复核")
    return labels


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("number", type=int)
    args = parser.parse_args()
    pr = json.loads(run("gh", "api", f"repos/{REPO}/pulls/{args.number}"))
    # gh pr view --json files stops at 100 entries; paginate the files endpoint.
    files = run("gh", "api", "--paginate", f"repos/{REPO}/pulls/{args.number}/files?per_page=100",
                "--jq", ".[].filename").splitlines()
    current = {l["name"] for l in pr["labels"]}
    labels = [l for l in decide(pr["title"], files) if l not in current]
    if not labels:
        print("无新增标签")
        return
    # REST issues/labels avoids gh pr edit's GraphQL projectCards lookup under GITHUB_TOKEN.
    run("gh", "api", "-X", "POST", f"repos/{REPO}/issues/{args.number}/labels",
        "--input", "-", input_text=json.dumps({"labels": labels}))
    for label in labels:
        print("已加标签", label)


if __name__ == "__main__":
    main()
