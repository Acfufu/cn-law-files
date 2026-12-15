# dist · 条级定位索引与 #1923 试点 drop

生成物，勿手改。重建 `python3 scripts/article_index.py`（或 `python3 scripts/check.py --index`），校验 `python3 scripts/article_index.py --check`。

| 文件 | 内容 |
| --- | --- |
| `article_index.jsonl` | 官方原文池 11101 版 / 378,460 个单元，每行一版；原文不随行存储，按 `source_file` + `line_start`–`line_end` 行号切取（1 起始、闭区间），`text_sha256` = `sha256("\n".join(lines[line_start-1:line_end]))` |
| `summary.json` | 池口径计数、分层与重复条号、主仓快照去重 |
| `manifest.fragment.json` | 试点条目片段（主仓 manifest 字段） |
| `id_map.json` | 试点 ASCII id ↔ 文献编号 |
| `integrity.json` | 源文件摘要、生成物摘要、主仓快照 SHA |
| `corpus/<slug>/第NNN条.md` | 试点逐条正文（`# 第一条` + 正文） |
| `main_manifest.snapshot.json` | 主仓 `corpus/manifest.json` 快照（commit `00617423680fa278882e2138b1cf29118e70a9a8`，2026-12-15 取） |

池门槛：`获取方式 == 官方原文` 且 `校对状态 ∈ 机器校验、人工校对、复核完成`。

分层：行首 `第X条`（含 `### 第X条`、`之X`）→ `enumerated`（行首 `一、`）→ `unnumbered`（整篇一个单元，自来源行之后起）。正文折行以 `第X条` 开头的伪标题会切成新单元，重复 label 计数见 `summary.json`。
