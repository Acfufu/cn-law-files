"""Offline triage of a lawtext/laws source archive. Never changes the corpus."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import re
import tarfile

from audit import compact
from history import FLK, flk_id
from opportunities import versions
from versions import is_official, read_version, require, title_key

REV = "3a1e178ea06a202cb6f50acc904fba85228dd7a6"
SNAPSHOT = "b137db85792ee8f974a22f3977d6515ab6b221f7c2edd6dd6b8f8290093a7123"
MEMBER = re.compile(r"[^/]+/content/(法律|行政法规|司法解释|监察法规|宪法)/([a-f0-9]{32})\.md")


def records(archive):
    seen = set()
    hashes = []
    with tarfile.open(archive, "r|gz") as files:
        for member in files:
            match = MEMBER.fullmatch(member.name)
            if not match:
                continue
            key = match[2]
            require(member.isfile() and member.size < 8 * 1024**2 and key not in seen, member.name)
            seen.add(key)
            text = files.extractfile(member).read().decode()
            header, body = text.split("\n---\n", 1)
            meta = dict(re.findall(r"^([a-z_]+): (.*)$", header, re.M))
            require(meta["id"] == key and FLK + key in header.split(), member.name)
            row = key, meta["title"], meta.get("publication_date", "").strip("'"), body
            hashes.append(sha256("\0".join(row).encode()).hexdigest())
            yield row
    fingerprint = sha256("".join(sorted(hashes)).encode()).hexdigest()
    require(len(seen) == 2527 and fingerprint == SNAPSHOT, f"请使用 lawtext/laws 快照 {REV}")


def normalized(text):
    text = re.sub(r"(?m)^[ \t]*(?:#{1,6} |[-*>] |---$)", "", text)
    text = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", text)
    return compact(text)


def compare(meta, local, title, day, remote):
    if title_key(meta["名称"]) != title_key(title) or (day and day != meta["版本"]):
        return "题名或日期待查"
    local = re.sub(r"\n<!-- 定位：[^\n]* -->\s*\Z", "", local)
    if any(token in local + remote for token in ("![", "<img", "|", "附件", "附图", "附表", "<table")):
        return "附件或排版待查"
    heading, _, body = local.strip().partition("\n")
    content = normalized(body)
    if heading != "# " + meta["名称"] or not content:
        return "文本待查"
    other = normalized(remote)
    name = compact(meta["名称"])
    if other in (content, name + content):
        return "文字一致"
    # An upstream title may also occur as the first paragraph of the transcription.
    def fold(value):
        return value.removeprefix(name).translate(str.maketrans("()", "（）"))

    if fold(content) and fold(content) == fold(other):
        return "仅题头或括号差异"
    return "文本待查"


VERIFIED = Path("history/lawtext一致凭据.tsv")
MATCHES = {"文字一致", "仅题头或括号差异"}


def comparable(meta, local, title, day, remote):
    """Only close a text comparison when a full dated version matches."""
    if not day or meta["版本"] != day or not meta.get("制定机关") or meta["制定机关"].startswith("待"):
        return False
    if compare(meta, local, title, day, remote) not in MATCHES:
        return False
    if re.search(r"待核|省略|节录|节选|附录|（略）|\(略\)|附：|另附|�|[\ue000-\uf8ff]", local + remote):
        return False
    text = normalized(re.sub(r"\n<!-- 定位：[^\n]* -->\s*\Z", "", local))
    return len(text) > len(compact(meta["名称"])) + 60 and text.endswith(("。", "）", ")"))


def scan(archive, *, verified=False):
    paths = defaultdict(set)
    for path, meta in versions():
        for field in ("来源", "官网链接", "数据库链接"):
            key = flk_id(meta.get(field))
            if key:
                paths[key].add(path)
    for key, title, day, body in records(archive):
        if len(paths[key]) != 1:
            if not verified:
                yield key, "编号待定位", "", title
            continue
        path, = paths[key]
        meta, local = read_version(path)
        state = "已有官方原文" if is_official(meta) else compare(meta, local, title, day, body)
        if verified:
            if state in MATCHES and comparable(meta, local, title, day, body):
                yield key, state, meta["版本编号"], sha256(path.read_bytes()).hexdigest()
        else:
            yield key, state, meta["版本编号"], str(path)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verified", action="store_true", help="生成同日同题全文一致凭据")
    mode.add_argument("--tasks", action="store_true", help="只输出任务池所需的三列数据")
    args = parser.parse_args()
    rows = sorted(scan(args.archive, verified=args.verified))
    with args.output.open("x") as out:
        if args.tasks:
            print("索引号", "结果", "版本编号", sep="\t", file=out)
            for key, state, vid, _ in rows:
                if state != "已有官方原文":
                    print(key, state, vid or "-", sep="\t", file=out)
        else:
            print("索引号", "结果", "版本编号", "馆藏文件摘要" if args.verified else "路径或未定位题名", sep="\t", file=out)
            for row in rows:
                print(*row, sep="\t", file=out)
    print(Counter(row[1] for row in rows))
