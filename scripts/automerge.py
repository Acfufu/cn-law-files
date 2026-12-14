"""Run from trusted main. Read PR blobs as data, never execute the PR checkout."""
import argparse
from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import time
from urllib.request import build_opener, HTTPRedirectHandler, Request
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from board import REPO
from progress import START, END
from versions import fields, require, strip_banner

LIMIT = 16 * 1024 * 1024


def run(*args):
    return subprocess.check_output(args, text=True).strip()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(url):
    request = Request(url, headers={"Referer": "https://flk.npc.gov.cn/"} if
                      url.startswith("https://flk.npc.gov.cn/") else {})
    with build_opener(NoRedirect).open(request, timeout=30) as response:
        data = response.read(LIMIT + 1)
        require(len(data) <= LIMIT, "来源文件过大")
        return data


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = False

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def compact(text):
    return re.sub(r"\s+", "", text)


def verify(text):
    header, body = text.split("\n---\n", 1)
    meta = fields(header[4:])
    body = strip_banner(body)
    require(meta["获取方式"] == "官方原文" and meta["校对状态"] == "机器校验"
            and "待核" not in body, "仅自动合并无待核项的机器校验官方原文")
    url = meta["来源"]
    require(re.fullmatch(r"https://(?:(?:[a-z0-9-]+\.)+gov\.cn|news\.12371\.cn)/[^\s]+", url),
            "官网域名未收录")
    title = compact(meta["名称"])
    content = compact(re.sub(r"^#{2,6} +", "", body.strip().split("\n", 1)[1], flags=re.M))
    require(content and title, "正文为空")
    npc = re.fullmatch(r"https://flk\.npc\.gov\.cn/detail\?id=([a-fA-F0-9]+)", url)
    if npc:
        api = "https://flk.npc.gov.cn/law-search/download/pc?format=docx&bbbs="
        file = json.loads(download(api + npc[1] + "&fileId="))["data"]["url"]
        require(file.startswith("https://flkoss.obs-bj2.cucloud.cn/"), "下载地址异常")
        with ZipFile(BytesIO(download(file))) as z:
            require(z.getinfo("word/document.xml").file_size <= LIMIT, "正文过大")
            xml = ET.fromstring(z.read("word/document.xml"))
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        source = compact("".join(t.text or "" for t in xml.iter(ns + "t")))
        require(source == title + content, "国家法律法规数据库正文不匹配")
    else:
        page = Page()
        data = download(url)
        try:
            page.feed(data.decode("utf-8"))
        except UnicodeDecodeError:
            page.feed(data.decode("gb18030"))
        page.close()
        source = compact("".join(page.parts))
        require(title in source and content in source, "官网标题或正文不匹配")


def eligible(changes, before, after):
    versions = {p for p, status in changes.items() if status == "A" and
                re.fullmatch(r"corpus/(?:[^/]+/){2,}versions/\d{4}-\d\d-\d\d.md", p)}
    require(versions, "无新增版本")
    allowed = {"corpus/INDEX.md", "DASHBOARD.md", "REGISTRY.md",
               "history/README.md", "history/馆藏版本.tsv"} | versions
    for p in versions:
        allowed.update(str(Path(p).parents[1] / name) for name in ("README.md", "metadata.yaml"))
    for p, status in changes.items():
        require(status in ("A", "M"), p)
        if p in allowed or re.fullmatch(r"corpus/索引/[^/]+/[0-9]+/README.md", p):
            continue
        if p == "README.md":
            def outside(s):
                return s.split(START)[0], s.split(END)[-1]
            require(outside(before(p)) == outside(after(p)), p)
        elif re.fullmatch(r"collections/B\d+/book.json", p) and status == "M":
            old, new = json.loads(before(p)), json.loads(after(p))
            a, b = old.pop("条目"), new.pop("条目")
            require(old == new and len(a) == len(b), p)
            for x, y in zip(a, b):
                if x != y:
                    require(not x["路径"] and y["路径"] in versions and
                            all(x[k] == y[k] for k in ("名称", "定位", "版本")), p)
        else:
            raise ValueError(p)
    for p in sorted(versions):
        verify(after(p))


def merge(number, expected_sha=None):
    endpoint = f"repos/{REPO}/pulls/{number}"
    pr = json.loads(run("gh", "api", endpoint))
    if pr["draft"] or pr["state"] != "open" or pr["base"]["ref"] != "main":
        return False
    sha = pr["head"]["sha"]
    if expected_sha and sha != expected_sha:
        return False
    run("git", "fetch", "--no-tags", "origin", "main", f"refs/pull/{number}/head")
    base = run("git", "merge-base", pr["base"]["sha"], sha)
    diff = run("git", "diff", "--raw", "--no-renames", "-z", base, sha).rstrip("\0").split("\0")
    changes = {}
    for info, path in zip(diff[::2], diff[1::2]):
        require(info.split()[1] == "100644", path)
        changes[path] = info.split()[-1]
    require(len(changes) == pr["changed_files"], "PR 文件列表有变化")
    eligible(changes, lambda p: run("git", "show", base + ":" + p),
             lambda p: run("git", "show", sha + ":" + p))
    for _ in range(90):
        checks = json.loads(run("gh", "api", f"repos/{REPO}/commits/{sha}/check-runs"))
        jobs = [c for c in checks["check_runs"] if c["name"] == "check" and c["app"]["id"] == 15368]
        if jobs and all(c["status"] == "completed" for c in jobs):
            require(all(c["conclusion"] == "success" for c in jobs), "check 未通过")
            break
        time.sleep(10)
    else:
        raise ValueError("等待 check 超时")
    current = json.loads(run("gh", "api", endpoint))
    require(current["base"]["ref"] == "main" and not current["draft"] and
            current["head"]["sha"] == sha and current["mergeable_state"] == "clean", "PR 状态有变或尚不可合并")
    run("gh", "pr", "merge", str(number), "--repo", REPO, "--merge", "--match-head-commit", sha)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("number", type=int)
    parser.add_argument("--sha", help="仅处理触发本次校验的提交")
    args = parser.parse_args()
    try:
        print("已合并" if merge(args.number, args.sha) else "跳过草稿、已关闭、提交已变化或非 main 的 PR")
    except (ValueError, KeyError, OSError) as exc:
        raise SystemExit(f"未自动合并：{exc}")
