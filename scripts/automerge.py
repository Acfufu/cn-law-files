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


# flk 的 download 接口对约 35% 的候选会忽略 format=docx，直接回源文件 .doc（OLE2 复合文档，
# 魔数 D0CF11E0）。下面用纯标准库做保守的 Word97 正文提取：只认 piece table 的纯文本，
# 见表格标记或嵌入对象一律拒，宁缺勿错。
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# 零宽与软连字符：官方原文页常见隐形字符，会把题名劈成两段、卡住 flk_batch 的精确匹配，一并剔除。
ZERO_WIDTH = re.compile("[\\u200b\\u200c\\u200d\\ufeff\\u00ad]")
# 目录项固定 128 字节：名字（UTF-16LE，长度含终止符）在 0x40，类型 0x42，起始扇区 0x74，大小 0x78（低）/0x7C（高）。
DIR_ENTRY = 128
END_OF_CHAIN = 0xFFFFFFFE


def _chain(fat, start, name):
    """沿 FAT（或 miniFAT）串扇区链。越界、成环、遇保留扇区一律抛错，绝不吐半截内容。"""
    out, seen = [], set()
    sect = start
    while sect != END_OF_CHAIN:
        require(sect < len(fat), f"旧版 Word {name} 扇区越界（文件截断）")
        require(sect not in seen, f"旧版 Word {name} 扇区成环")
        require(sect < 0xFFFFFA00, f"旧版 Word {name} 链上有保留扇区")
        seen.add(sect)
        out.append(sect)
        sect = fat[sect]
    return out


def ole2_streams(data):
    """解析 OLE2 复合文档，返回 {流名: 字节}。截断、乱链、数量不符必抛，绝不返回部分结果。"""
    require(data[:8] == OLE2_MAGIC, "旧版 Word 魔数不符")
    require(len(data) >= 512, "旧版 Word 头部不完整")

    def u16(offset):
        return int.from_bytes(data[offset:offset + 2], "little")

    def u32(offset):
        return int.from_bytes(data[offset:offset + 4], "little")

    sector_shift = u16(0x1E)
    require(7 <= sector_shift <= 16, "旧版 Word 扇区尺寸非法")
    sector = 1 << sector_shift
    mini = 1 << u16(0x20) if u16(0x20) else 64
    mini_cutoff = u32(0x38)
    require(mini_cutoff > 0, "旧版 Word mini 阈值非法")

    def sect(n):  # 第 n 个扇区内容：扇区 0 从头 512 字节之后算起；文件末尾允许不足整扇区
        lo = 512 + n * sector
        require(lo < len(data), "旧版 Word 扇区越界（文件截断）")
        return data[lo:lo + sector]

    # FAT 位置：头部 DIFAT 表 109 项，超出部分按 numDifat 沿 DIFAT 扇区链补齐。
    fat_sects = []
    for i in range(109):
        v = u32(0x4C + 4 * i)
        if v >= 0xFFFFFA00:  # FREESECT/ENDOFCHAIN 等保留值即表尾
            break
        fat_sects.append(v)
    difat = u32(0x44)
    for _ in range(u32(0x48)):
        block = sect(difat)
        for k in range((sector - 8) // 4):  # 末尾 8 字节是 [DIFSECT 计数][下一扇区]
            v = int.from_bytes(block[4 * k:4 * k + 4], "little")
            if v < 0xFFFFFA00:
                fat_sects.append(v)
        difat = int.from_bytes(block[sector - 4:sector], "little")
    require(u32(0x2C) == len(fat_sects), "旧版 Word FAT 扇区数不符")
    fat = []
    for s in fat_sects:
        block = sect(s)
        fat.extend(int.from_bytes(block[4 * k:4 * k + 4], "little") for k in range(sector // 4))

    # 目录：按链顺序平铺读所有 128 字节项，不依赖红黑树指针。
    dir_bytes = b"".join(sect(s) for s in _chain(fat, u32(0x30), "目录"))
    entries, root = {}, None
    for i in range(len(dir_bytes) // DIR_ENTRY):
        e = dir_bytes[i * DIR_ENTRY:(i + 1) * DIR_ENTRY]
        nlen = int.from_bytes(e[0x40:0x42], "little")
        if not 4 <= nlen <= 64 or nlen % 2:  # 名字为 UTF-16LE，长度含终止符，至少两字符宽
            continue
        try:
            name = e[:nlen - 2].decode("utf-16-le")
        except UnicodeDecodeError:
            continue
        size = int.from_bytes(e[0x78:0x7C], "little") | int.from_bytes(e[0x7C:0x80], "little") << 32
        start = int.from_bytes(e[0x74:0x78], "little")
        if e[0x42] in (1, 5):  # 根存储规范值是 5，1 为旧值保留位，两种都认
            root = (start, size)
        elif e[0x42] == 2:
            entries[name] = (start, size)
    require(root or any(n in entries for n in ("WordDocument", "0Table", "1Table")),
            "旧版 Word 目录无有效条目")

    out = {}
    for name, (start, size) in entries.items():
        if not size:  # 空流（占位条目常见 NOSTREAM 起点）直接给空字节
            out[name] = b""
        elif size >= mini_cutoff:
            out[name] = b"".join(sect(s) for s in _chain(fat, start, name))[:size]
    if not any(0 < size < mini_cutoff for _, size in entries.values()):
        return out
    # 小于阈值的流走 mini 容器 + miniFAT；容器本身按 FAT 链从根条目起始扇区读出。
    require(root, "旧版 Word 缺根目录项")
    # WPS 等生成器可能把根条目大小写成 0 而 mini 容器链照旧承载数据，按整链读，不按声明大小裁剪。
    mini_container = b"".join(sect(s) for s in _chain(fat, root[0], "mini 容器"))
    first_mini = u32(0x3C)
    require(first_mini < 0xFFFFFA00, "旧版 Word 缺 miniFAT")
    minifat = []
    for s in _chain(fat, first_mini, "miniFAT"):
        block = sect(s)
        minifat.extend(int.from_bytes(block[4 * k:4 * k + 4], "little") for k in range(sector // 4))
    for name, (start, size) in entries.items():
        if size >= mini_cutoff or not size:
            continue
        buf = bytearray()
        for unit in _chain(minifat, start, f"mini 流 {name}"):
            require(unit * mini < len(mini_container), "旧版 Word mini 流越界（文件截断）")
            buf += mini_container[unit * mini:(unit + 1) * mini]
        require(len(buf) >= size, "旧版 Word mini 流不完整")
        out[name] = bytes(buf[:size])
    return out


def ole2_text(data):
    """保守的 Word97 .doc 正文提取，按 \r 与软换行 \x0b 切分，返回行级段落列表；复杂排版一律拒。

    闸门与 docx 路径对应：docx 用 complex_tags 标签集判表格、图、嵌入对象等，
    Word97 没有等价标签，改用 piece table 文本里的 0x07 单元格/行标记（≥4 个即表格）
    与 0x05 域结束符；docx 的正文过大闸在纯文本上没有等价物，由 download 的 LIMIT 兜底。
    """
    streams = ole2_streams(data)
    doc = streams.get("WordDocument")
    require(doc, "旧版 Word 缺 WordDocument 流")
    require(len(doc) >= 0x1AA, "旧版 Word FIB 不完整")
    table = streams.get("1Table" if int.from_bytes(doc[0x0A:0x0C], "little") & 0x0200 else "0Table")
    require(table, "旧版 Word 缺 Table 流")

    fc_clx = int.from_bytes(doc[0x1A2:0x1A6], "little")
    lcb_clx = int.from_bytes(doc[0x1A6:0x1AA], "little")
    require(0 < lcb_clx <= len(table) - fc_clx, "旧版 Word Clx 越界")
    clx = table[fc_clx:fc_clx + lcb_clx]
    i = 0
    while i < len(clx) and clx[i] == 1:  # Prc 预置块：0x01 + u16 cb + cb 字节，逐个跳过
        require(i + 3 <= len(clx), "旧版 Word Prc 头越界")
        i += 3 + int.from_bytes(clx[i + 1:i + 3], "little")
    require(i + 5 <= len(clx) and clx[i] == 2, "旧版 Word 无 PlcPcd 片表")
    lcb = int.from_bytes(clx[i + 1:i + 5], "little")
    require(i + 5 + lcb <= len(clx) and lcb >= 16 and (lcb - 4) % 12 == 0, "旧版 Word PlcPcd 长度非法")
    plc = clx[i + 5:i + 5 + lcb]
    n = (lcb - 4) // 12
    cps = [int.from_bytes(plc[4 * k:4 * k + 4], "little") for k in range(n + 1)]
    require(cps[0] == 0 and all(b > a for a, b in zip(cps, cps[1:])), "旧版 Word 片表 CP 非递增")

    pieces = []
    for k in range(n):
        pcd = plc[4 * (n + 1) + 8 * k:4 * (n + 1) + 8 * k + 8]
        fc = int.from_bytes(pcd[2:6], "little")
        count = cps[k + 1] - cps[k]
        offset = fc & 0x3FFFFFFF
        if fc & 0x40000000:  # fCompressed：cp1252 单字节，偏移即 fc 低 30 位
            require(offset + count <= len(doc), "旧版 Word 压缩片越界（文件截断）")
            pieces.append(doc[offset:offset + count].decode("cp1252"))
        else:  # UTF-16LE，偏移即 fc 低 30 位（已在真实回源文件上核验）
            require(offset + count * 2 <= len(doc), "旧版 Word 非压缩片越界（文件截断）")
            pieces.append(doc[offset:offset + count * 2].decode("utf-16-le"))
    raw = "".join(pieces)
    require(raw, "旧版 Word 片表没有文本")
    require(raw.count("\x07") < 4 and "\x05" not in raw, "旧版 Word 含表格或嵌入对象，复杂排版需另行处理")
    out = []
    for para in raw.split("\r"):
        # \x0b 是 Word 软换行：与 docx 路径的 w:br 同理，必须换行，否则行首条号会塌段。
        for chunk in para.replace("\x0b", "\n").split("\n"):
            chunk = ZERO_WIDTH.sub("", "".join(c for c in chunk if c == "\t" or ord(c) >= 0x20)).strip()
            if chunk:
                out.append(chunk)
    require(out, "旧版 Word 没有可读段落")
    return out


def npc_text(identifier):
    """Extract plain paragraphs only. Leave complex documents to a separate PR.
    flk 回 .doc（OLE2）而非 docx 时走 ole2_text 的 Word97 保守提取，其余 zip 异常照旧拒绝。"""
    require(re.fullmatch(r"[a-fA-F0-9]+", identifier), "详情编号无效")
    api = "https://flk.npc.gov.cn/law-search/download/pc?format=docx&bbbs="
    file = json.loads(download(api + identifier + "&fileId="))["data"]["url"]
    require(file.startswith("https://flkoss.obs-bj2.cucloud.cn/"), "下载地址异常")
    blob = download(file)
    from_ole2 = False
    try:
        with ZipFile(BytesIO(blob)) as z:
            require(z.getinfo("word/document.xml").file_size <= LIMIT, "正文过大")
            xml = ET.fromstring(z.read("word/document.xml"))
    except (BadZipFile, zlib.error) as exc:
        if not blob.startswith(OLE2_MAGIC):
            raise ValueError(f"来源文件不是可解压的完整 zip（疑似旧版 .doc 伪装 .docx 或条目损坏），"
                             f"需另行处理：{exc}") from exc
        paragraphs = ole2_text(blob)  # 服务器忽略了 format=docx，原样回了 Word97
        from_ole2 = True
    except ET.ParseError as exc:
        raise ValueError(f"word/document.xml 不是合法 XML，需另行处理：{exc}") from exc
    except RuntimeError as exc:
        raise ValueError(f"来源文件的 zip 形态无法读取（加密条目、AES／强加密或不支持的版本号），"
                         f"需另行处理：{exc}") from exc
    if not from_ole2:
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
    lines = [s for s in (ZERO_WIDTH.sub("", chunk).strip()
                         for para in paragraphs for chunk in para.split("\n")) if s]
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
