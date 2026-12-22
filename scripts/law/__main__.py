"""Run as 'law' after installation or 'python3 -m scripts.law' in the source tree."""
import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .body import require
from .dependencies import BASE, changes, inspect, load, load_pair, lock_refs, write
from .source import Source


def arguments(argv):
    parser = argparse.ArgumentParser(prog="law", description="按固定的法律版本和正文位置引用、校验与查询")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project", type=Path, default=Path("."), help="law.toml 和 law.lock 所在目录")
    common.add_argument("--source", type=Path, help="从本地 Git 仓库读取，默认使用 GitHub 官方仓库")
    common.add_argument("--cache", type=Path, help="原文和勘误缓存目录")
    common.add_argument("--offline", action="store_true", help="禁止访问网络，使用已缓存的勘误")
    init = sub.add_parser("init", parents=[common], help="创建一份依赖声明")
    init.add_argument("version_id")
    init.add_argument("--range", action="append", dest="ranges", help="可多次传入，省略则引用整部正文")
    for action, help_text in [("lock", "首次生成锁文件"), ("diff", "预览目标提交对引用的影响"),
                              ("update", "在新目录中生成待审查的声明和锁文件")]:
        cmd = sub.add_parser(action, parents=[common], help=help_text)
        cmd.add_argument("--commit", required=True, help="指定源仓的完整提交号")
        if action == "update":
            cmd.add_argument("--output", required=True, type=Path, help="候选目录，须为新目录")
    for action, help_text in [("fetch", "按锁取回并校验依赖"), ("check", "检查依赖、缓存和勘误"),
                              ("read", "校验通过后以 JSON 输出选中的原文")]:
        sub.add_parser(action, parents=[common], help=help_text)
    for action, help_text in [("article", "按条号或列举项定位原文和可引用的行列"),
                              ("versions", "列出官方版和待核验版及日期依据")]:
        lookup = sub.add_parser(action, help=help_text)
        lookup.add_argument("name", help="题名、文号、文献编号或版本编号")
        lookup.add_argument("--source", type=Path, default=Path("."), help="本地文献库根目录")
        lookup.add_argument("--doc", help="同名时指定文献编号")
        if action == "article":
            lookup.add_argument("number", nargs="?", help="条号或列举项，例如 3、第三条之一、一、。省略则列目录")
            lookup.add_argument("--version", help="版本日期 YYYY-MM-DD，默认取日期最晚的官方机器校验版")
    query = sub.add_parser("query", help="在本地文献库查询版本、日期与立法事件")
    query.add_argument("name", nargs="?", help="题名、文献编号、版本编号或版本编号#事件序号")
    query.add_argument("--source", type=Path, default=Path("."), help="本地文献库根目录")
    query.add_argument("--at", help="按 YYYY-MM-DD 比较记录日期")
    selection = query.add_mutually_exclusive_group()
    selection.add_argument("--range", dest="position", help="在指定版本中查询涉及该范围的记录")
    selection.add_argument("--article", help="在一个版本中按条号取证，或在修正、修订事件中对照前后同号条文")
    selection.add_argument("--lines", action="store_true", help="列出指定版本的正文及相对行号")
    query.add_argument("--all", action="store_true", help="导出全库 JSONL")
    query.add_argument("--stats", action="store_true", help="统计日期和事件的记录情况")
    query.add_argument("--category", help="限定文献类别")
    return parser.parse_args(argv)


def emit(data, stream=None):
    print(json.dumps(data, ensure_ascii=False), file=stream or sys.stdout)


def run(args):
    if args.command in ("article", "versions"):
        from .locator import Locator
        catalog = Locator.open(args.source)
        if args.command == "article":
            result = catalog.article(args.name, args.number, args.doc, args.version)
        else:
            result = catalog.versions(args.name, args.doc)
        emit(result)
        return {"ok": 0, "not_found": 1, "ambiguous": 2}[result["status"]]
    if args.command == "query":
        from .query import query
        for row in query(args):
            emit(row)
        return 0
    spec_path, lock_path = args.project / "law.toml", args.project / "law.lock"
    source = Source(args.source, args.cache, args.offline)
    if args.command == "init":
        require(not spec_path.exists() and not lock_path.exists(), "请保留已有依赖文件")
        ref = {"version_id": args.version_id}
        if args.ranges:
            ref["ranges"] = args.ranges
        write(spec_path, dict(BASE, errata="error", references=[ref]))
        print(spec_path)
    elif args.command == "lock":
        require(not lock_path.exists(), "已有锁文件，请使用 law update 生成候选")
        write(lock_path, lock_refs(source, load(args.project), args.commit))
        print(lock_path)
    elif args.command in ("diff", "update"):
        spec, old = load(args.project), load(args.project, True)
        report, candidate = changes(source, spec, old, args.commit)
        emit({"原提交": old["commit"], "目标提交": args.commit, "变更": report})
        if args.command == "update":
            require(candidate is not None, "存在无法重定位的引用，未生成候选")
            lock = lock_refs(source, candidate, args.commit)
            args.output.mkdir(parents=True, exist_ok=False)
            write(args.output / "law.toml", candidate)
            write(args.output / "law.lock", lock)
    else:
        spec, lock = load_pair(args.project)
        result = inspect(source, spec, lock, include_text=args.command == "read")
        if result["结果"] == "阻断":
            for ref in result["引用"]:
                ref.pop("原文", None)
            emit(result, sys.stderr)
            return 1
        emit(result)
    return 0


def main(argv=None):
    try:
        return run(arguments(argv))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(f"law: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
