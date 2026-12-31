# 条级索引与 Release 资产（schema v3）

`python3 scripts/index_db.py` 构建 `.cache/law.sqlite`（不入库）。`--release-dir DIR` 在同一份库上写出发布资产，由 `.github/workflows/release-index.yml` 发布到 GitHub Releases。切条直接复用 `law.articles.slice_units`（与 `law` CLI 共用同一套规则），`scripts/article_index.py` 只保留试点 drop 辅助与 `unit_id`/`body_sha256` 计算，schema 定义见 `scripts/index_db.py`。

## 命令

| 命令 | 作用 |
| --- | --- |
| `python3 scripts/index_db.py` | 增量重建 `.cache/law.sqlite`（元数据覆盖全库版本；`units` 仅官方原文池） |
| `python3 scripts/index_db.py --release-dir out` | 额外写出 `law.sqlite.gz`、`version_lock.jsonl.gz`、`pilot_drop.tar.gz`、`integrity.json` |
| `python3 scripts/index_db.py --check` | 以现有库的 `mode`/`built_at` 从零重建并逐字节比对，不覆盖 |
| `python3 scripts/index_db.py --logical-digest` | 输出按主键排序的逻辑导出 SHA-256，供跨环境比对 |
| `python3 scripts/index_db.py --all` | 本机选项：全部版本（含非官方）切片入库，禁止产出发布资产 |

`law` CLI（`python3 -m scripts.law`）与 `scripts/locate.py` 都读取 `.cache/law.sqlite`；旧提交仍保留的 `dist/version_lock.jsonl` 仅作为回退读取路径。

## 表与主键

- `docs`（全库文献）、`versions`（全库版本元数据；`effective_date` 只取客观登记的施行日期，缺失为 NULL；`event_count` 为版本头 `立法事件` 条数，0 表示无）。`in_pool` 门槛为 `获取方式 == 官方原文` 且 `校对状态 == 机器校验`，与 law v0.2 定位器一致。
- `units`（条级单元，`body` 为 `line_start`–`line_end` 闭区间原文切片）：`unit_id = {version_id}#art:{number}[-{sub}]` / `#enum:{number}` / `#doc`，同一版本内重复条号或序号按出现顺序追加 `#2` 起的后缀，并记入 `occurrence`；`label` 在 `unnumbered` 层为 NULL；`text_sha256` 含标题行，`body_sha256` 为去掉条号/序号标题后的正文摘要。
- `units_fts`：FTS5 trigram 外部内容表（`title`、`label`、`body`），随 `units` 重建。
- `aliases`：历史名称、去「中华人民共和国」前缀与 `registry/aliases.jsonl` 登记简称（`alias_key` 经 `versions.title_key()` 归一）。
- `books`：`collections/*/book.json` 的书目反向映射；`edges` 目前为空表占位。
- `build_meta`：`schema_version`、`slicer_version`、`mode`、`source_commit`、`built_at`、`corpus_digest`、`logical_digest` 与计数。

`versions.structure`：`article` / `enumerated` / `unnumbered`（`law.articles.slice_units` 的三种切分层）/ `unindexed`（未切片的非官方版本）。

## 版权与发布边界

发布资产只包含《著作权法》第五条公有领域范围的官方原文正文与客观书目元数据。非官方版本在发布库中只有元数据（`has_body = 0`），不含正文；`--all` 仅限本机使用且拒绝产出发布资产。

## 确定性

- `built_at` 取 `SOURCE_DATE_EPOCH`，否则取 HEAD 提交时间；相同 checkout 在同一 SQLite 版本下两次重建 `law.sqlite` 逐字节一致，增量重建与从零重建逐字节一致。
- 所有 gzip 成员 `mtime=0`、级别 6；tar 成员固定属主与时间。
- SQLite 文件头含 SQLite 版本戳，跨环境比对以 `build_meta.logical_digest`（或 `--logical-digest`）为准；资产 SHA-256 记录在 `integrity.json`，只作完整性校验。

## 发布资产

| 文件 | 内容 |
| --- | --- |
| `law.sqlite.gz` | 发布库（全库元数据 + 官方池 `units`） |
| `version_lock.jsonl.gz` | 官方池逐版锁定行，字段与 law v0.2 定位器兼容：`version_id`、`doc_id`、`title`、`category`、`authority`、`version`、`document_number`、`source`、`method`、`verification`、`source_file`、`source_sha256`、`layer`、`bytes`、`lines`、`unit_count`、`tier`（`detail`/`lock`），有立法事件时附 `event_count` |
| `pilot_drop.tar.gz` | #1923 试点 drop：`corpus/admin_litigation_filing_period_interp/第XXX条.md`、`manifest.fragment.json`、`id_map.json` |
| `integrity.json` | `source_commit`、`built_at`、`snapshot`、`sqlite` 计数与 `logical_digest`、各资产字节数与 SHA-256 |
