<p><a href="https://github.com/lean-cn-law/lean-cn-law"><img src="https://raw.githubusercontent.com/lean-cn-law/lean-cn-law/main/site/assets/logo.svg" height="40" alt="LEAN-CHINA-LAW 谕示裁定枢机"></a></p>

# 中文法律文献整理与共建

[**进度仪表盘**](DASHBOARD.md) | [**文献总目录**](REGISTRY.md) | [**馆藏目录**](CATALOG.md) | [**任务看板**](https://github.com/orgs/lean-cn-law/projects/2/views/3) | [**文献索引**](corpus/INDEX.md) | [**贡献指南**](CONTRIBUTING.md) | [**Agent 工作规程**](AGENTS.md) | [**主项目**](https://github.com/lean-cn-law/lean-cn-law)

[![资料校验](https://github.com/lean-cn-law/cn-law-files/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/lean-cn-law/cn-law-files/actions/workflows/check.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-1854C0.svg)](CONTRIBUTING.md)
[![Git LFS](https://img.shields.io/badge/Git-LFS-181830.svg)](rawdata/)

**CN-LAW-FILES** 从法律法规汇编、电子目录和增补资料出发，把散落在不同书里的法律、行政法规、地方性法规和司法解释整理成可检索、可校对的 Markdown。每份正文都记录**版本、来源和校对状态**，方便读者回到原文逐条复核。

[LEAN-CHINA-LAW 主项目](https://github.com/lean-cn-law/lean-cn-law)研究如何用 Lean 4 对法律规则进行形式化建模与验证。本仓库关注这项工作的起点——找到版本准确、来源可查的法律文本。

## 一、复制这句话给 Agent

```text
请按 https://github.com/lean-cn-law/cn-law-files 的 AGENTS.md，从公开看板自动选一项历史版本补收、正文核验或原件转换任务，完成整理和校验，创建或复用我的 Fork，向上游 main 提交一个正式 PR 并给我链接。
```

[社区任务看板](https://github.com/orgs/lean-cn-law/projects/2/views/3)向所有人开放。Agent 会自动找材料、避开已认领的任务。只需允许 Agent 使用你的 GitHub 账号创建 Fork 和提 PR，无需加入组织、申请看板权限或创建 Issue。

| 任务 | 一次贡献 |
| --- | --- |
| 历史补收 L | 从[总目录](REGISTRY.md)找到缺失的历史版本，核对当时发布的全文并独立收录。 |
| 正文核验 V | 对照同版官网全文或原件，纠正转录差异、核实日期和来源。多人可以同时核验同一类别的不同版本。 |
| 原件转换 B | 整理一本书的目录，或将尚未关联的条目对应到正文。 |

一个 PR 同时记录认领和成果，无需手动回填看板。想指定方向时，在上面的话里加上“只做正文核验”等要求即可。详见[社区自助流程](CONTRIBUTING.md#社区自助流程)。

## 文献收集进度

<!-- coverage:start -->
全库共 **23058** 部文献、**32394** 份版本正文。前三项只统计已列入[目标目录](REGISTRY.md)的任务。覆盖数包含待核验版本，官方来源率只统计直接收录的官方原文。

| 收集指标 | 进度 |
| --- | --- |
| 目标文献至少一版 | `██████████` **100%** · 9/9 |
| 已知全文版本 | `█████████░` **98.1%** · 52/53 |
| 独立修正案及决议 | `██████████` **100%** · 19/19 |
| 全库官方来源 | `░░░░░░░░░░` **1.7%** · 559/32394 |

[查看进度与缺口](DASHBOARD.md) · [社区任务看板](https://github.com/orgs/lean-cn-law/projects/2/views/3) · [浏览已收录正文](corpus/INDEX.md)
<!-- coverage:end -->

## 二、一本汇编怎样变成可复用的法律文献？

以 [B003《中华人民共和国公司法及司法解释全书增补文件》](collections/B003/book.json)为例。打开这份 PDF 的第 3 页，可以看到 **2025 年版电子目录**。目录第一项是《中华人民共和国公司法》，条目下方标注的日期却是 **2023 年 12 月 29 日**。

这两个日期分别对应汇编和文献。查找《公司法》全文时，Agent 需要用条目中的日期核对具体版本。目录里的“（1）”指向纸书第 1 页，复核时还要保留该条目在 PDF 第 3 页的位置。

| 找到的材料 | 整理方式 |
| --- | --- |
| 仓库已有同一版本的正文 | 核对标题、发布机关和版本，让这本书的目录直接引用已有正文 |
| 官方发布页提供同一版本的完整文本 | 直接收录全文，记录网址和获取日期，跳过 PDF 转录 |
| 原件有正文，尚未找到匹配的官方全文 | 优先提取文本，扫描页使用 OCR，逐页核对并标出疑点 |
| 手头只有目录，或只能找到其他版本 | 保留书目和定位信息，正文留待补充 |

这样，另一本汇编收录同一版《公司法》时，读者可以从两本书找到同一份正文。校对者修正一处转录错误，两本书的读者都能看到。

---

## 三、从哪里查资料？

首批馆藏《法律法规全书系列电子目录与增补》共 **149 份原件**，其中 146 份 PDF、2 份 Word 文档和 1 个压缩包。扣除 4 份下载联系说明和 1 份重复副本，首批共建立 **144 项整理任务**。最新进度见[任务看板](https://github.com/orgs/lean-cn-law/projects/2/views/3)。

| 我想查什么 | 从这里开始 |
| --- | --- |
| 某本书有没有收录，原件在哪里 | [馆藏目录](CATALOG.md)按书号列出资料和原件链接 |
| 某条文献在原书的哪一页 | [书目映射](collections/)按书号记录条目、位置、版本和正文路径 |
| 某部法律有哪些版本，某地有哪些法规 | [文献库](corpus/INDEX.md)按类别、地区和版本组织整理后的正文，详见[分类与格式](corpus/README.md) |
| 转录内容和原件是否一致 | [原始资料](rawdata/)保留原始文件，可用 Git LFS 按需下载 |

### 法律决定与地方法规

[2026-12-14 收集的三个原包](rawdata/法律文献汇集/2026-12-14/)共 29,461 份文件，包括 B155 法律（原包名“无时效性”）217 份、B156 地方法规修改废止决定 2,102 份和 B157 分地区地方法规 27,142 份。建议从[分类文献索引](corpus/INDEX.md)浏览正文。完整书目见[馆藏目录](CATALOG.md)，较大的 JSON 文件可克隆后查看。

官网线索按标题和文件名日期匹配 [whthomas/china-laws 的国家法律法规数据库索引](https://github.com/whthomas/china-laws/blob/fc520b5a25098df3ca6e5982ae4dfd87229a6902/new_list.json)。文件名未给日期时，仅匹配同样缺少公布日期的唯一记录，并从正文题注或官网另查版本日期。提取文本标为待核验。图表、注释和旧版 Word 排版请对照原件，原包分类不代表效力判断。

### 四包原件与上游来源

[法律](collections/B151/book.json)、[行政法规](collections/B152/book.json)、[监察法规](collections/B153/book.json)、[司法解释](collections/B154/book.json) 共 2,276 份 Word 文件。[四个原包](rawdata/法律文献汇集/2026-12-13/)按原样保存。书目记录包内路径和文件摘要。尚未核实的文件名日期仅用于定位，原目录名不代表本项目对效力的判断。

版本导航和正文标题下的 **官方原文** 指向直接收录的官网页面。**官网线索** 供读者核对候选来源。**待核验** 表示正文、版本或来源仍需核实。覆盖率统计已收录版本，包含待核验文本。引用前请回到原件，尤其注意表格、插图和附件。

本批官网链接和历史版本补充来自 [zaenzhang/lexorder-law-data v2026.12.12](https://github.com/zaenzhang/lexorder-law-data/releases/tag/v2026.12.12) 的全国性法规包，限上述四类及宪法历史版本。感谢以下上游项目，详见[来源清单及固定版本](https://github.com/zaenzhang/lexorder-law-data/blob/56c21711bcd278c962d61d05d7080dd9368e7bde/docs/sources.md)。

- [whthomas/china-laws](https://github.com/whthomas/china-laws) 提供国家法律法规数据库链接和法规文本。
- [LawRefBook/Laws](https://github.com/LawRefBook/Laws) 补充宪法、刑法等历史文本。
- [13098806890/laws-data](https://github.com/13098806890/laws-data) 补充司法解释等材料。
- [zaenzhang/lexorder-law-data](https://github.com/zaenzhang/lexorder-law-data) 整理检索索引和公司法等历史版本。

此次从上游补充 514 份版本文本，另有 [18 条待核验线索](docs/sources/待核验.md) 暂未计入正文。来源项目的许可适用于其各自声明的范围，参见 [china-laws](docs/sources/china-laws-LICENSE.txt) 和 [laws-data](docs/sources/laws-data-LICENSE.txt)。LawRefBook 未声明统一许可，本库仅取法律文件文本，并保留来源链接。

## 四、如何参与整理和纠错？

- **看板协作**　有看板和上游写权限的协作者可按[领取与续做](CONTRIBUTING.md#领取与续做)管理书目，或按[法律文献收集](CONTRIBUTING.md#法律文献收集)补齐历史版本。
- **分批提交**　尚未拆目的书先提交目录清单。已有清单或按法律版本收集时，可直接提交正文。每批完成并通过本地校验后，默认提交[正式 PR](CONTRIBUTING.md#提交状态)。仅本批未完成时使用 Draft。前序 PR 未合并时，下一批以其分支为基础。具体操作见 [Stacked PR 指南](CONTRIBUTING.md#分批提交-stacked-pr)。
- **参与纠错**　任何人都可以随时对照同版本官方原文或原件，直接提交纠错 PR，附上改动前后文字、来源链接和条号或页码。无需认领整本书。尤其留意否定词、例外条件、金额和日期。
- **自动合并**　目标为 `main` 的非草稿 PR 新增[符合条件的官网原文](CONTRIBUTING.md#官方原文自动合并)时，来源比对和 [CI 校验](.github/workflows/check.yml)通过且无冲突即可自动合并。纠错、待核验文本和目录计划变更由维护者合并。

## 五、常见问题

**怎样比较同一部文献的历次修订？**

从[文献索引](corpus/INDEX.md)进入版本导航，按日期查看不同正文。文献编号沿用首次正式名称，版本编号追加日期。可[在本地比较任意两版正文](corpus/README.md#生成索引和比较版本)。仓库不判定法律效力。

**需要下载整个资料库吗？**

可以只下载书目和已有正文。按[贡献指南](CONTRIBUTING.md)跳过 Git LFS 批量下载，认领后再拉取目标原件。

**馆藏里有这本书，是否表示全文已经整理完成？**

馆藏记录说明原件已入库。打开对应的 `book.json` 查看“条目”。空数组表示尚未拆目，单条“路径”为 `null` 表示尚未关联正文。已有路径的版本也可能标有“待核验”。

**可以直接转载馆藏或把收录版本当作现行法使用吗？**

公开分发前，请逐项核实原件、出版社编排、注释和解读的授权范围。查阅具体规定时，请对照发布机关公布的文本并核实适用日期。本仓库用于资料整理、研究与交流，不构成个案法律意见。
