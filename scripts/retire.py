"""Retire fully mapped and independently sourced originals from the current Git tree."""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from audit import digest, inspect
from versions import read_version, require

VERIFIED = {"机器校验", "人工校对", "复核完成"}


def eligible(book, docs):
    entries = book["条目"]
    return bool(entries) and book["类型"] == "待整理" and all(
        e["路径"] in docs and docs[e["路径"]]["版本编号"] == e["版本编号"]
        and docs[e["路径"]]["校对状态"] in VERIFIED
        and docs[e["路径"]]["获取方式"] == "官方原文"
        and docs[e["路径"]]["来源"].startswith(("https://", "http://"))
        for e in entries)


def manifest(book):
    records = sorted((e["定位"], e["版本编号"]) for e in book["条目"])
    return hashlib.sha256(json.dumps(records, ensure_ascii=False).encode()).hexdigest()


def validate(book, docs):
    record = book["退出记录"]
    require(eligible(book, docs), "退出原件存在未核验条目或仍依赖原件")
    require(re.fullmatch("[a-f0-9]{40}", record["退出前提交"]) and record["字节"] > 0
            and record["核对条数"] == len(book["条目"]) and record["清单摘要"] == manifest(book)
            and date.fromisoformat(record["日期"]).isoformat() == record["日期"], "退出记录不符")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def retire(key, apply, backup):
    require(re.fullmatch(r"B[0-9]{3,}", key), key)
    path = Path("collections", key, "book.json")
    book = json.loads(path.read_text())
    require(book["书号"] == key and "退出记录" not in book, key)
    raw = Path(book["原件"])
    require(raw.parts[0] == "rawdata" and ".." not in raw.parts and not raw.is_symlink()
            and raw.resolve().is_relative_to(Path("rawdata").resolve()), raw)
    require(not git("status", "--porcelain", "--", str(raw), str(path)), "先提交原件及书目")
    docs = {e["路径"]: read_version(Path(e["路径"]))[0] for e in book["条目"] if e["路径"]}
    require(eligible(book, docs), "存在未映射、未核验或依赖原件的正文")
    require(raw.suffix.lower() == ".zip", "非压缩包请先逐页核对，暂不自动退出")
    n = len(book["条目"])
    require(inspect(book) == {"文字一致": n}, "仍有未核对文件、复杂排版或差异")
    head = git("rev-parse", "HEAD")
    pointer = git("show", f"{head}:{raw}").splitlines()
    size = raw.stat().st_size
    require(f"oid sha256:{book['摘要']}" in pointer and f"size {size}" in pointer, "历史指针不符")
    book["退出记录"] = {"日期": date.today().isoformat(), "退出前提交": head, "字节": size,
                      "核对条数": n, "清单摘要": manifest(book)}
    validate(book, docs)
    if not apply:
        print(key, "可退出", n, "条", size, "字节")
        return
    require(backup and not backup.resolve().is_relative_to(Path.cwd().resolve()), "须指定仓库外备份目录")
    backup.mkdir(parents=True, exist_ok=True)
    target = backup / (book["摘要"] + raw.suffix)
    if not target.exists():
        with raw.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    require(digest(target) == book["摘要"], "备份摘要不符")
    git("rm", "--", str(raw))
    path.write_text(json.dumps(book, ensure_ascii=False, indent=2) + "\n")
    print(key, "已暂存移除，备份", target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keys", nargs="+")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    for key in args.keys:
        retire(key, args.apply, args.backup)
