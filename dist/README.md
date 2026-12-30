# dist · 条级定位索引与 #1923 试点 drop

生成物，勿手改。重建 `python3 scripts/article_index.py`（或 `python3 scripts/check.py --index`），校验 `python3 scripts/article_index.py --check`。

跨仓依赖见 [law 使用指南](../docs/law-v0.2.md)。`law.lock` 按 `version_id` 和正文相对行列定位，`law article` 可查询全部入池版本，返回可填入 `law.toml` 的 `range`。下表行号从整个 Markdown 文件首行计数。

| 文件 | 内容 |
| --- | --- |
| `article_index.jsonl` | 详表层 11357 版 / 432,914 个单元，每行一版；原文不随行存储，按 `source_file` + `line_start`–`line_end` 行号切取（1 起始、闭区间），`text_sha256` = `sha256("\n".join(lines[line_start-1:line_end]))` |
| `version_lock.jsonl` | 池内全部 21,285 版逐版一行（`source_sha256`/`bytes`/`lines`/`layer`/`unit_count`/`tier`），有立法事件时增加 `event_count`。不含条级地址 |
| `summary.json` | 池口径计数、分层与重复条号、类别分级、主仓快照去重 |
| `manifest.fragment.json` | 试点条目片段（主仓 manifest 字段） |
| `id_map.json` | 试点 ASCII id ↔ 文献编号 |
| `integrity.json` | 源文件摘要、生成物摘要、主仓快照 SHA |
| `corpus/<slug>/第NNN条.md` | 试点逐条正文（`# 第一条` + 正文） |
| `main_manifest.snapshot.json` | 主仓 `corpus/manifest.json` 快照（commit `00617423680fa278882e2138b1cf29118e70a9a8`，2026-12-15 取） |

池门槛：`获取方式 == 官方原文` 且 `校对状态 ∈ 机器校验`。
类别分级：仅 宪法、法律、行政法规、监察法规、司法解释、规范性文件、地方性法规 进 `article_index.jsonl` 详表，其余类别只进 `version_lock.jsonl`（`--tier full` 可对照全量体积，不落盘）。

分层：行首 `第X条`（含 `### 第X条`、`之X`）→ `enumerated`（行首 `一、`）→ `unnumbered`（整篇一个单元，自来源行之后起）。排除常见的跨行引文。重复条号保留所有候选，计数见 `summary.json`。
