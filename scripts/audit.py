"""Read-only comparison of book members with Markdown. Run from repository root."""
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import re
from xml.etree import ElementTree
from zipfile import ZipFile

from versions import read_version, require

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def compact(text):
    return re.sub(r"[\s\u200b\ufeff]+", "", text)


def plain_word(data):
    with ZipFile(io.BytesIO(data)) as archive:
        info = archive.getinfo("word/document.xml")
        require(info.file_size <= 32 * 1024 * 1024, "XML 超限")
        document = ElementTree.fromstring(archive.read(info))
    if any(n.tag in SPECIAL for n in document.iter()):
        return None
    return "".join(node.text or "" for node in document.iter(WORD + "t"))


SPECIAL = {WORD + tag for tag in ("tbl", "drawing", "pict", "object", "footnoteReference", "endnoteReference", "del", "altChunk")}


def compare(data, entry):
    name = entry["定位"]
    if entry.get("摘要") and hashlib.sha256(data).hexdigest() != entry["摘要"]:
        return "摘要不符"
    if not entry["路径"]:
        return "未关联"
    if name.lower().endswith(".txt"):
        source = data.decode("utf-8-sig")
    elif name.lower().endswith(".docx") and data.startswith(b"PK"):
        source = plain_word(data)
        if source is None:
            return "复杂排版"
    else:
        return "其他格式"
    m, body = read_version(Path(entry["路径"]))
    require(m["版本编号"] == entry["版本编号"], name)
    text = body.strip().split("\n", 1)[1]
    text = re.sub(r"\n<!-- 定位：[^\n]* -->\s*\Z", "", text)
    text = re.sub(r"^#{2,6} +", "", text, flags=re.M)
    actual, title, expected = map(compact, (text, m["名称"], source))
    if actual and expected in (actual, title + actual):
        return "文字一致"
    return "文字差异"


def inspect(book, backup=None, report=None):
    path = Path(book["原件"])
    if "退出记录" in book:
        require(backup is not None, "已退出原件需指定备份目录")
        path = backup / (book["摘要"] + path.suffix)
    require(digest(path) == book["摘要"], f"{path} 需下载完整 LFS 原件并核对摘要")
    with ZipFile(path) as archive:
        members = [n for n in archive.namelist() if not n.endswith("/")]
        counts = Counter()
        locations = [e["定位"] for e in book["条目"]]
        for entry in book["条目"]:
            result = compare(archive.read(entry["定位"]), entry)
            counts[result] += 1
            if report and result != "文字一致":
                print(book["书号"], result, entry["定位"], entry.get("版本编号", ""), sep="\t", file=report)
        if book["书号"] == "B150" and "index.json" in members:
            members.remove("index.json")
        require(Counter(members) == Counter(locations), f"{path} 目录与包内文件不符")
    return dict(counts)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keys", nargs="*")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--exceptions", type=argparse.FileType("x", encoding="utf-8"))
    args = parser.parse_args()
    if args.exceptions:
        print("书号\t结果\t定位\t版本编号", file=args.exceptions)
    for p in sorted(Path("collections").glob("B*/book.json")):
        b = json.loads(p.read_text())
        if args.keys and b["书号"] not in args.keys:
            continue
        if not b["条目"] or not b["原件"].endswith(".zip"):
            continue
        if b.get("退出记录") and not args.backup and not args.keys:
            continue
        print(b["书号"], json.dumps(inspect(b, args.backup, args.exceptions), ensure_ascii=False), flush=True)
