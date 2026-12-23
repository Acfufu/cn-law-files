"""Run from trusted main. Read PR blobs as data, never execute the PR checkout."""
import argparse
from html.parser import HTMLParser
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.request import build_opener, HTTPRedirectHandler, Request
import xml.etree.ElementTree as ET
import zlib
from zipfile import BadZipFile, ZipFile

from board import REPO
from progress import START, END
from versions import fields, require, strip_banner

LIMIT = 16 * 1024 * 1024
# 禁止自开自合：本地运行者若就是 PR 作者，拒绝由其本人合并；确需本人合并要显式放行并留痕。
# Actions 里执行身份是 workflow 凭据而非作者本人，不比身份，避免官方原文自动合并被误伤停摆。
ALLOW_SELF_MERGE = "CN_LAW_ALLOW_SELF_MERGE"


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


def npc_text(identifier):
    """Extract plain paragraphs only. Leave complex documents to a separate PR."""
    require(re.fullmatch(r"[a-fA-F0-9]+", identifier), "详情编号无效")
    api = "https://flk.npc.gov.cn/law-search/download/pc?format=docx&bbbs="
    file = json.loads(download(api + identifier + "&fileId="))["data"]["url"]
    require(file.startswith("https://flkoss.obs-bj2.cucloud.cn/"), "下载地址异常")
    try:
        with ZipFile(BytesIO(download(file))) as z:
            require(z.getinfo("word/document.xml").file_size <= LIMIT, "正文过大")
            xml = ET.fromstring(z.read("word/document.xml"))
    except (BadZipFile, zlib.error) as exc:
        raise ValueError(f"来源文件不是可解压的完整 zip（疑似旧版 .doc 伪装 .docx 或条目损坏），"
                         f"需另行处理：{exc}") from exc
    except ET.ParseError as exc:
        raise ValueError(f"word/document.xml 不是合法 XML，需另行处理：{exc}") from exc
    except RuntimeError as exc:
        raise ValueError(f"来源文件的 zip 形态无法读取（加密条目、AES／强加密或不支持的版本号），"
                         f"需另行处理：{exc}") from exc
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    complex_tags = {"tbl", "drawing", "object", "pict", "footnoteReference", "endnoteReference",
                    "altChunk", "numPr", "del", "ins", "sym", "fldSimple", "instrText", "oMath"}
    require(not any(el.tag.split("}")[-1] in complex_tags for el in xml.iter()), "复杂排版需另行处理")
    paragraphs = []
    for p in xml.iter(ns + "p"):
        buf = []
        for el in p.iter():
            tag = el.tag.split("}")[-1]
            if tag == "t":
                buf.append(el.text or "")
            elif tag in ("br", "cr"):
                buf.append("\n")
        paragraphs.append("".join(buf))
    lines = [chunk.strip() for para in paragraphs for chunk in para.split("\n") if chunk.strip()]
    text = "\n\n".join(lines)
    require(text and "附件" not in text, "空文档或含附件线索")
    return text


def replacement(old, new):
    require(old.startswith("---\n") and new.startswith("---\n"), "缺少版本信息")
    a, b = [fields(text[4:].split("\n---\n", 1)[0]) for text in (old, new)]
    require(a["获取方式"] != "官方原文" and b["获取方式"] == "官方原文", "仅补全非官方稿")
    require(b["来源"] == a.get("官网链接") and
            re.fullmatch(r"https://flk\.npc\.gov\.cn/detail\?id=[a-fA-F0-9]+", b["来源"]),
            "替换仅自动接受原有国家法律法规数据库线索")
    require(b.get("原来源") == a["来源"] and b.get("获取日期"), "缺少原来源或获取日期")
    mutable = {"获取方式", "获取日期", "来源", "校对状态", "原来源"}
    require({k:v for k,v in a.items() if k not in mutable} ==
            {k:v for k,v in b.items() if k not in mutable}, "版本依据或其他信息变化需另行处理")
    day = b["版本"].split("-")
    date = f"{day[0]}年{int(day[1])}月{int(day[2])}日"
    body = strip_banner(new.split("\n---\n", 1)[1])
    heading = compact(body.strip().split("\n", 1)[-1]).split("第一条", 1)[0][:1500]
    dates = re.findall(r"\d{4}年\d{1,2}月\d{1,2}日", heading)
    # 题注日期按时间序排列：修订版的版本日期是题注末日期；首日期=版本的决定类无正文锚，维持拒绝。
    require(dates and dates[-1] == date, "题注末日期不等于版本日期")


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
        source = compact(npc_text(npc[1]))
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


def version_files(changes):
    """改动里的正文文件；自动合并只对它们生效。"""
    return {p for p, status in changes.items() if status in ("A", "M") and
            re.fullmatch(r"corpus/(?:[^/]+/){2,}versions/\d{4}-\d\d-\d\d.md", p)}


def eligible(changes, before, after):
    versions = version_files(changes)
    require(versions, "无新增或补全版本")
    allowed = {"corpus/INDEX.md", "DASHBOARD.md", "REGISTRY.md",
               "history/README.md", "history/馆藏版本.tsv"} | versions
    for p in versions:
        allowed.update(str(Path(p).parents[1] / name) for name in ("README.md", "metadata.yaml"))
    for p, status in changes.items():
        require(status in ("A", "M"), p)
        if p in allowed or re.fullmatch(r"corpus/索引/[^/]+/[0-9]+/README.md", p):
            continue
        if re.fullmatch(r"dist/[^/]+", p) or p.startswith("dist/corpus/"):
            # 条级索引由 check.py 每轮按语料重新生成并强制同步，形态固定，无需复核。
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
        text = after(p)
        if changes[p] == "M":
            replacement(before(p), text)
        verify(text)


def actor_login():
    """当前 gh 凭据的账号名，用于判定运行者是否就是作者本人。"""
    return json.loads(run("gh", "api", "user"))["login"]


def guard_self_merge(number, pr):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return
    who = actor_login()
    author = pr["user"]["login"]
    if who.lower() != author.lower():
        return
    require(os.environ.get(ALLOW_SELF_MERGE) == "1",
           f"拒绝自开自合：#{number} 的作者 {author} 正在以本人身份运行合并；"
           f"确需本人合并请显式设 {ALLOW_SELF_MERGE}=1，并请优先交由他人合并")
    print(f"警告：{ALLOW_SELF_MERGE}=1 放行作者本人合并 #{number}（作者 {author}）", flush=True)


# 最终闸对「合并性计算中」的有界重询参数（与 prereview.mergeability 的三态口径对齐；
# automerge 是被 prereview 依赖的底层模块，为避免循环导入，此处独立实现且不放宽放行条件）。
MERGEABILITY_RETRIES = 13
MERGEABILITY_POLL_SECONDS = 5


def merge_gate(pr):
    """写路径专用的三态合并性判定。仅「clean」允许合并——与旧闸放行口径一致，不放宽。

    - clean  ：mergeable_state 已确认 clean，可合并；
    - 不可合 ：mergeable 为 False 或确认 dirty（真实冲突，应 rebase 后重跑）；
    - 计算中 ：GitHub 尚未给出结论（mergeable 为 null / state 为 unknown、pending 或缺失），
              只能有界重询，不得冒充「已确认可合」；
    - 未就绪 ：已给出结论但非 clean（如 blocked、behind），本来就不该合并。
    """
    state = pr.get("mergeable_state")
    if state == "clean":
        return "clean"
    if pr.get("mergeable") is False or state == "dirty":
        return "不可合"
    if pr.get("mergeable") is None or state in (None, "unknown", "pending"):
        return "计算中"
    return "未就绪"


def merge(number, expected_sha=None):
    endpoint = f"repos/{REPO}/pulls/{number}"
    pr = json.loads(run("gh", "api", endpoint))
    if pr["draft"] or pr["state"] != "open" or pr["base"]["ref"] != "main":
        return False
    sha = pr["head"]["sha"]
    if expected_sha and sha != expected_sha:
        return False
    guard_self_merge(number, pr)
    run("git", "fetch", "--no-tags", "origin", "main", f"refs/pull/{number}/head")
    base = run("git", "merge-base", pr["base"]["sha"], sha)
    diff = run("git", "diff", "--raw", "--no-renames", "-z", base, sha).rstrip("\0").split("\0")
    changes = {}
    for info, path in zip(diff[::2], diff[1::2]):
        require(info.split()[1] == "100644", path)
        changes[path] = info.split()[-1]
    if not version_files(changes):
        return False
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
    for attempt in range(MERGEABILITY_RETRIES):
        current = json.loads(run("gh", "api", endpoint))
        require(current["base"]["ref"] == "main" and not current["draft"] and
                current["head"]["sha"] == sha, "PR 状态有变（base/draft/head 已变），放弃合并")
        gate = merge_gate(current)
        if gate == "clean":
            break
        if gate == "不可合":
            raise ValueError("PR 存在合并冲突，无法自动合并（请先 rebase 解决冲突后重跑）")
        if gate == "未就绪":
            raise ValueError(f"PR 尚不可合并（mergeable_state={current.get('mergeable_state')!r}）")
        if attempt < MERGEABILITY_RETRIES - 1:
            time.sleep(MERGEABILITY_POLL_SECONDS)
    else:
        raise ValueError("合并性计算中超时：GitHub 持续未给出 mergeable，"
                         "PR 未合并，可稍后重跑 automerge")
    run("gh", "pr", "merge", str(number), "--repo", REPO, "--merge", "--match-head-commit", sha)
    return True


def pull_requests(sha):
    """触发提交的 PR：仅保留开启中、目标 main、头部未变的。

    commits/<sha>/pulls 对 Fork 提交返回空，改列开启 PR 再按 head.sha 过滤。
    """
    listed = [json.loads(line) for line in run(
        "gh", "api", "--paginate", "--jq", ".[]",
        f"repos/{REPO}/pulls?state=open&base=main&per_page=100").splitlines()]
    return sorted(pr["number"] for pr in listed
                  if pr["state"] == "open" and pr["base"]["ref"] == "main" and
                  pr["head"]["sha"] == sha)


def batch(sha):
    """逐份记账：单份被拒不中断整批，处理完全部 PR 后才反映结果。"""
    numbers = pull_requests(sha)
    print(f"提交 {sha[:7]} 关联 {len(numbers)} 个 PR：{' '.join(map(str, numbers)) or '无'}")
    rejected = []
    for number in numbers:
        try:
            print(f"#{number} " + ("已合并" if merge(number, sha) else "跳过"), flush=True)
        except Exception as exc:  # noqa: BLE001 - CalledProcessError 不是 OSError，逐份记账须兜住全部失败
            rejected.append(number)
            print(f"#{number} 拒：{type(exc).__name__}: {exc}", flush=True)
    return rejected


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("number", type=int, nargs="?")
    parser.add_argument("--sha", help="仅处理触发本次校验的提交")
    parser.add_argument("--batch", metavar="SHA", help="处理该提交上的全部 PR，单份被拒不中断整批")
    args = parser.parse_args(argv)
    if (args.number is not None) == bool(args.batch):
        parser.error("number 与 --batch 给且只给一个")
    if args.batch:
        try:
            rejected = batch(args.batch)
        except Exception as exc:  # noqa: BLE001 - 列不出 PR 时给出单行错误而非回溯
            raise SystemExit(f"未自动合并：列不出提交 {args.batch[:7]} 关联的 PR，"
                             f"{type(exc).__name__}: {exc}")
        if rejected:
            raise SystemExit(f"未自动合并：{len(rejected)} 份被拒 {' '.join(map(str, rejected))}")
        print("批量处理完毕")
    else:
        try:
            print("已合并" if merge(args.number, args.sha)
                  else "跳过草稿、已关闭、提交已变化、无正文版本或非 main 的 PR")
        except (ValueError, KeyError, OSError) as exc:
            raise SystemExit(f"未自动合并：{exc}")


if __name__ == "__main__":
    main()
