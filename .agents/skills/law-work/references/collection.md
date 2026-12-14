# 领取与整理

先核对账号和上游，查本人任务、现有分支和未合并 PR。续做时先确认前序 PR 是否合并，复用已有映射，跳过已完成范围。用 board.py 的 mine、list、claim，不创建 Issue。

## L 文献

读指南「法律文献收集」。所有 board.py 命令加 `--laws`。将 REGISTRY.md 的缺口与看板交叉核对，优先续做本人仍有缺口的任务，再按优先级选可领取且有缺口的任务。无候选时报告缺口，不重复认领。按 registry 逐个核对文献编号和目标日期，修正案单列。直接收录官方全文可跳过原件下载和书目映射。

## B 书目

读指南「领取与续做」。先运行 `python3 scripts/board.py mine`。新任务运行 `python3 scripts/board.py list --status 待领取`，认领指定书号或首个可用项。多书逐本处理，每书独立分支栈。

仅下载该书的 LFS 原件，核对 SHA-256 和版次。未拆目时按实际目录顺序记录独立文献、物理页码或文件定位、标题和版本，未关联的“路径”填 null。区分正文、编者说明和附录。仅有目录时可关联同版官方全文，注明原书仅有目录，不虚构页码或正文。首批只提交清单。

已有清单时按规范「书目引用」更新 book.json 中文条目。以下示例仅列前十个未关联项，替换书号后执行。

```bash
python3 - <<'PY'
import json
from itertools import islice
rows = json.load(open("collections/B154/book.json", encoding="utf-8"))["条目"]
for row in islice((r for r in rows if not r.get("路径")), 10):
    print(row["名称"], row.get("版本"), row.get("定位"))
PY
```
