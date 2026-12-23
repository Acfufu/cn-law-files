"""Read a pinned file from Git or the public repository. No checkout or LFS required."""
import csv
import io
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen

from .body import COMMIT, SHA, digest, require, unique

REPOSITORY = "lean-cn-law/cn-law-files"
INDEX = "dist/version_lock.jsonl"
CATALOG = "history/馆藏版本.tsv"
ERRATA = "errata/records.json"


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def valid_path(path):
    require(isinstance(path, str) and path.startswith("corpus/") and path.endswith(".md")
            and "/versions/" in path and "\\" not in path and "\0" not in path
            and not {"", ".", ".."}.intersection(path.split("/")), f"无效正文路径 {path}")
    return path


class Source:
    def __init__(self, repo=None, cache=None, offline=False):
        self.repo = Path(repo).resolve() if repo is not None else None
        root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        self.cache = Path(cache) if cache else root / "cn-law-files" / "v2"
        self.offline = offline

    def git(self, *args):
        env = dict(os.environ, GIT_NO_LAZY_FETCH="1") if self.offline else None
        result = subprocess.run(["git", "--no-replace-objects", "-C", str(self.repo), *args],
                                capture_output=True, check=False, env=env)
        if result.returncode:
            raise OSError(result.stderr.decode(errors="replace").strip())
        return result.stdout

    def remote(self, url):
        with urlopen(url, timeout=20) as response:
            return response.read()

    def read(self, commit, path):
        require(COMMIT.fullmatch(commit), "请指定完整的 40 位 Git 提交号")
        if self.repo:
            return self.git("cat-file", "blob", f"{commit}:{path}")
        require(not self.offline, f"离线且没有本地数据仓库，无法读取 {path}")
        return self.remote(f"https://raw.githubusercontent.com/{REPOSITORY}/{commit}/{quote(path)}")

    def resolve(self, commit, keys):
        require(COMMIT.fullmatch(commit), "请指定完整的 40 位 Git 提交号")
        if self.repo and not self.git("ls-tree", commit, "--", INDEX):
            return self.from_catalog(commit, keys)
        try:
            index = self.read(commit, INDEX)
        except HTTPError as exc:
            if exc.code != 404:
                raise
            return self.from_catalog(commit, keys)
        found = {}
        for line in index.splitlines():
            row = json.loads(line)
            key = row["version_id"]
            if key in keys:
                require(key not in found, f"索引中版本重复 {key}")
                found[key] = valid_path(row["source_file"]), row["source_sha256"]
        return found

    def from_catalog(self, commit, keys):
        """Commits before the locator index still have the same version IDs and Git blobs."""
        rows = csv.DictReader(io.StringIO(self.read(commit, CATALOG).decode()), delimiter="\t")
        found = {}
        for row in rows:
            key = row["文献编号"] + "@" + row["版本日期"]
            if key in keys:
                require(key not in found, f"馆藏清单中版本重复 {key}")
                path = valid_path(row["正文路径"])
                raw = self.read(commit, path)
                sha = digest(raw)
                atomic(self.cache / "blobs" / sha, raw)
                found[key] = path, sha
        return found

    def blob(self, commit, path, sha):
        valid_path(path)
        require(SHA.fullmatch(sha) and COMMIT.fullmatch(commit), "提交号或文件摘要错误")
        dest = self.cache / "blobs" / sha
        cached = dest.is_file()
        if not cached and self.offline and not self.repo:
            raise ValueError(f"离线缓存缺失 {path}，请先运行 law fetch")
        raw = dest.read_bytes() if cached else self.read(commit, path)
        require(digest(raw) == sha, f"文件摘要不符 {path}")
        if not cached:
            atomic(dest, raw)
        return raw

    def errata(self):
        """Cache only checked records. Never replace bad data with a stale success."""
        from .errata import validate
        name = digest(str(self.repo)) if self.repo else "github"
        path = self.cache / f"errata-{name}.json"
        failure = "离线"
        if not self.offline or (self.repo and not path.is_file()):
            try:
                if self.repo:
                    commit = self.git("rev-parse", "HEAD").decode().strip()
                else:
                    response = self.remote(f"https://api.github.com/repos/{REPOSITORY}/commits/main")
                    commit = json.loads(response)["sha"]
                records = json.loads(self.read(commit, ERRATA), object_pairs_hook=unique)
            except (OSError, HTTPException) as exc:
                failure = str(exc)
            else:
                valid = validate(records)
                saved = {"commit": commit, "checked": datetime.now(timezone.utc).isoformat(),
                         "records": records}
                atomic(path, json.dumps(saved, ensure_ascii=False).encode())
                return valid, {"来源": "本地提交" if self.repo else "远端", "提交": commit, "截至": saved["checked"]}
        if not path.is_file():
            return [], {"来源": "未检查", "原因": failure}
        record = json.loads(path.read_bytes(), object_pairs_hook=unique)
        require(COMMIT.fullmatch(record["commit"]) and datetime.fromisoformat(record["checked"]),
                "勘误缓存信息无效")
        return validate(record["records"]), {"来源": "缓存", "提交": record["commit"],
                                             "截至": record["checked"], "原因": failure}
