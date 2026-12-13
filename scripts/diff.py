"""Compare two collected texts without generating tracked diff files."""
import argparse
import difflib
from pathlib import Path
import sys
from versions import ROOT, fields, read_version


def compare(key, before, after):
    matches = [p.parent for p in ROOT.rglob("metadata.yaml") if fields(p.read_text())["文献编号"] == key]
    if len(matches) != 1:
        raise ValueError(f"未找到唯一文献 {key}")
    texts = []
    for day in (before, after):
        folder = matches[0] / "versions"
        paths = {p.stem: p for p in folder.glob("*.md")}
        if day not in paths:
            raise ValueError("可选版本 " + "、".join(sorted(paths)))
        meta, body = read_version(paths[day])
        if meta["文献编号"] != key:
            raise ValueError("版本归属错误")
        texts.append(body.strip().splitlines(keepends=False))
    return difflib.unified_diff(*texts, fromfile=f"{key}@{before}", tofile=f"{key}@{after}", lineterm="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="按文献编号比较两版正文，不比较元数据")
    parser.add_argument("编号")
    parser.add_argument("旧版")
    parser.add_argument("新版")
    args = parser.parse_args()
    try:
        for line in compare(args.编号, args.旧版, args.新版):
            print(line)
    except ValueError as exc:
        sys.exit(str(exc))
