# 分类和版本

路径为 `corpus/类别/可选子类或行政区/正式标题/版本.md`。法律按民法商法、刑法等细分，地方性法规及地方政府规章先按省级行政区，再按制定地区细分。使用公布或修正日期作为版本号，必要时附文号区分。同一文献不同版本并列保存。

| 分类 | 收录范围 |
| --- | --- |
| 宪法、法律、行政法规 | 分别建立同名目录 |
| 地方性法规、自治条例和单行条例 | 按发布地区归档 |
| 部门规章、地方政府规章 | 按机关或行政区归档 |
| 司法解释、规范性文件 | 按发布机关归档 |
| 指导性案例、典型案例 | 按发布机关与批次归档 |
| 法学文献 | 已获相应授权的其他资料 |

以下仅演示格式。YAML 头部每行一个键，值使用 JSON 双引号字符串，日期也加引号。正文标题与目录名相同。

```markdown
---
title: "示例标题"
type: "地方性法规"
authority: "示例发布机关"
version: "2025-01-01"
published: "2025-01-01"
effective: "2025-02-01"
source_url: "https://example.org/document"
source_type: "official"
retrieved: "2026-12-13"
verification: "pending"
---

# 示例标题

## 第一章 总则

### 第一条

正文
```

来源用 official、extracted、ocr 或 manual。官方文本写原始发布页 URL，其他来源写仓库相对路径 rawdata/…，正文中插入 `<!-- 页码：PDF 3 -->` 或 `<!-- 定位：第二节第 3 段 -->`。未知日期可省略，版本待确认时只建书目条目。疑点用 `<!-- 待核：原因 -->`。

质量状态依次为 pending、machine_checked、human_checked、verified。人工逐项核对后才能标记 human_checked，独立复核完成后由复核者标记 verified。

每本书在 collections/书号/book.json 的 entries 中按原书顺序追加以下对象。尚未收录时 path 用 null。可用 note 标明原书仅有目录或版本疑点。

```json
{"title":"示例标题","version":"2025-01-01","location":"PDF 3–8","path":"corpus/地方性法规/示例地区/示例标题/2025-01-01.md"}
```
