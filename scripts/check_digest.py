"""Compare selected local DOCX files with FLK object metadata, without fetching full files."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
from urllib.request import build_opener, HTTPRedirectHandler, Request
from zipfile import ZipFile

from history import flk_id
from versions import require


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def evidence(headers, size, digest):
    if headers.get("Content-Range") != f"bytes 0-0/{size}":
        return "待查"
    if headers.get("Md5sum"):
        if headers["Md5sum"] in (digest.hex(), base64.b64encode(digest).decode()):
            return "摘要一致"
    elif headers.get("ETag") == f'"{digest.hex()}"':
        return "ETag 与本地 MD5 相符"
    return "待查"


def verify(key, data):
    require(re.fullmatch("[a-f0-9]{32}", key), "无效编号")
    opener = build_opener(NoRedirect)
    opener.addheaders = [("User-Agent", "cn-law-files/1.0"), ("Referer", "https://flk.npc.gov.cn/")]
    api = "https://flk.npc.gov.cn/law-search/download/pc?format=docx&bbbs="
    with opener.open(api + key + "&fileId=", timeout=15) as result:
        url = json.loads(result.read(1024 * 1024))["data"]["url"]
    require(url.startswith("https://flkoss.obs-bj2.cucloud.cn/"), "下载域名异常")
    with opener.open(Request(url, headers={"Range": "bytes=0-0"}), timeout=15) as response:
        require(response.status == 206 and response.headers.get("Content-Length") == "1", "未返回单字节范围")
        digest = hashlib.md5(data, usedforsecurity=False).digest()
        headers = response.headers
        state = evidence(headers, len(data), digest) if response.read(1) == data[:1] else "待查"
        print(key, len(data), digest.hex(), headers.get("Md5sum") or headers.get("ETag"),
              headers.get("Content-Range"), state, sep="\t", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("book")
    parser.add_argument("ids", nargs="+")
    args = parser.parse_args()
    require(re.fullmatch(r"B\d+", args.book), "书号无效")
    book = json.loads(Path("collections", args.book, "book.json").read_text())
    selected = {key: [] for key in args.ids}
    for entry in book["条目"]:
        key = flk_id(entry.get("数据库链接") or entry.get("官网链接"))
        if key in selected:
            selected[key].append(entry)
    with ZipFile(book["原件"]) as archive:
        for key, entries in selected.items():
            require(len(entries) == 1 and entries[0]["定位"].lower().endswith(".docx"), "需唯一对应 DOCX")
            entry = entries[0]
            data = archive.read(entry["定位"])
            require(hashlib.sha256(data).hexdigest() == entry["摘要"], "原件摘要异常")
            verify(key, data)


if __name__ == "__main__":
    main()
