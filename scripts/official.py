"""Preview plain official DOCX paragraphs for a local version. Never overwrite the corpus."""
import argparse
from pathlib import Path
import re
import sys
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError

from automerge import compact, npc_text
from versions import is_official, read_version, require


def preview(meta):
    require(not is_official(meta), "已收录官方原文")
    url = meta.get("官网链接") or ""
    match = re.fullmatch(r"https://flk\.npc\.gov\.cn/detail\?id=([a-fA-F0-9]+)", url)
    require(match, "缺少标准国家法律法规数据库线索，请另查同版官方全文")
    text = npc_text(match[1])
    require(compact(text).startswith(compact(meta["名称"])), "标题不匹配")
    return text


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    try:
        meta, _ = read_version(parser.parse_args().path)
        text = preview(meta)
        print(meta["版本编号"], meta["官网链接"], "候选全文，须确认同版和完整性", file=sys.stderr)
        print(text)
    except (OSError, ValueError, TypeError, KeyError, BadZipFile, ParseError) as error:
        raise SystemExit(f"无法提取候选全文，保留原稿。{error}")
