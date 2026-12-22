"""Rebuild the eleven pilot articles from the lock, optionally with a trusted Lean consumer."""
import argparse
import json
import os
import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

EXAMPLE = Path(__file__).resolve().parent
ROOT = EXAMPLE.parents[1]


def rebuild(result, work, source):
    # Only the old article checksums are reused. No pre-built article files are read.
    manifest = subprocess.check_output(["git", "--no-replace-objects", "-C", str(source), "cat-file",
                                        "blob", result["提交"] + ":dist/manifest.fragment.json"])
    template = json.loads(manifest)["corpora"][0]
    refs = result["引用"]
    if len(refs) != 11 or len({r["版本编号"] for r in refs}) != 1:
        raise ValueError("试点需要同一版本的全部 11 条")
    entry = dict(template, id=refs[0]["版本编号"], local_file="corpus/pilot")
    folder = work / entry["local_file"]
    folder.mkdir(parents=True)
    for n, ref in enumerate(refs, 1):
        label, text = re.fullmatch(r"(第[一二三四五六七八九十]+条)\s+(.+)", ref["原文"], re.DOTALL).groups()
        content = f"# {label}\n\n{text}\n".encode()
        name = f"第{n:03}条.md"
        if sha256(content).hexdigest() != entry["files_sha256"][name]:
            raise ValueError(f"{name} 与试点预期不符")
        (folder / name).write_bytes(content)
    return entry


def compile_with(consumer, work, entry):
    # The caller opts in to running their trusted local consumer's build scripts.
    sys.path.insert(0, str(consumer / "scripts"))
    import build_skeleton
    from corpus_checksums import read_verified_corpus
    from parsers import parse_china_law_dir

    read_verified_corpus(work, entry)
    articles = parse_china_law_dir(entry["id"], work / entry["local_file"], work)
    if [a.article_no for a in articles] != list(range(1, 12)):
        raise ValueError("主仓解析条号不连续")
    build_skeleton.MODULE_NAMES[entry["id"]] = "LawPilot"
    lean = build_skeleton.render_statute_module(entry, articles)
    path = work / "LawPilot.lean"
    path.write_text(lean + "\n", encoding="utf-8")
    env = dict(os.environ, LEAN_PATH=str(consumer / ".lake/build/lib/lean"),
               ELAN_TOOLCHAIN=(consumer / "lean-toolchain").read_text().strip())
    subprocess.run(["lean", path.name], check=True, cwd=work, env=env)
    print(f"主仓校验、解析、生成与 Lean 编译通过，{len(articles)} 条。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--consumer", type=Path, help="可信的本地主仓，需已编译 CnLaw.Kernel.Basic")
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        work = Path(folder)
        opts = ["--project", str(EXAMPLE), "--source", str(args.source.resolve()),
                "--cache", str(work / "cache")]
        tool = [sys.executable, "-m", "scripts.law"]
        subprocess.run([*tool, "fetch", *opts], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        result = json.loads(subprocess.check_output([*tool, "read", *opts, "--offline"], cwd=ROOT))
        entry = rebuild(result, work, args.source)
        print(f"锁定 {result['提交']}，离线重建 11 条，逐条摘要一致。勘误来源为{result['勘误检查']['来源']}。")
        if args.consumer:
            compile_with(args.consumer.resolve(), work, entry)


if __name__ == "__main__":
    main()
