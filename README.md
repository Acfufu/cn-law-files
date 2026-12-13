<p><a href="https://github.com/lean-cn-law/lean-cn-law"><img src="https://raw.githubusercontent.com/lean-cn-law/lean-cn-law/main/site/assets/logo.svg" height="40" alt="LEAN-CHINA-LAW 谕示裁定枢机"></a></p>

# 中文法律文献整理与共建

[**进度仪表盘**](DASHBOARD.md) | [**文献总目录**](REGISTRY.md) | [**馆藏目录**](CATALOG.md) | [**转换看板**](https://github.com/orgs/lean-cn-law/projects/2/views/2) | [**文献索引**](corpus/INDEX.md) | [**贡献指南**](CONTRIBUTING.md) | [**Agent 工作规程**](AGENTS.md) | [**主项目**](https://github.com/lean-cn-law/lean-cn-law)

[![资料校验](https://github.com/lean-cn-law/cn-law-files/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/lean-cn-law/cn-law-files/actions/workflows/check.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-1854C0.svg)](CONTRIBUTING.md)
[![Git LFS](https://img.shields.io/badge/Git-LFS-181830.svg)](rawdata/)

**CN-LAW-FILES** 从法律法规汇编、电子目录和增补资料出发，把散落在不同书里的法律、行政法规、地方性法规和司法解释整理成可检索、可校对的 Markdown。每份正文都记录**版本、来源和校对状态**，方便读者回到原文逐条复核。

[LEAN-CHINA-LAW 主项目](https://github.com/lean-cn-law/lean-cn-law)研究如何用 Lean 4 对法律规则进行形式化建模与验证。本仓库关注这项工作的起点——找到版本准确、来源可查的法律文本。

## 文献收集进度

<!-- coverage:start -->
全库共 **512** 部文献、**533** 份版本正文。前三项只统计已列入[目标目录](REGISTRY.md)的任务。

| 收集指标 | 进度 |
| --- | --- |
| 目标文献至少一版 | `██░░░░░░░░` **22.2%** · 2/9 |
| 已知全文版本 | `█░░░░░░░░░` **18.9%** · 10/53 |
| 独立修正案及决议 | `██████████` **100%** · 19/19 |
| 全库官方来源 | `██████████` **100%** · 533/533 |
| 全库独立复核 | `░░░░░░░░░░` **0.0%** · 0/533 |

[查看进度与缺口](DASHBOARD.md) · [认领法律文献](https://github.com/orgs/lean-cn-law/projects/3/views/2) · [浏览已收录正文](corpus/INDEX.md)
<!-- coverage:end -->

## 一、复制一句话，让 Agent 开始工作

从官方来源补齐法律历史版本时，复制这句话。

```text
请按 https://github.com/lean-cn-law/cn-law-files 的 AGENTS.md，从法律文献收集看板认领优先级最高且有缺口的可领取任务，核对官方全文，更新目录和进度并分批推送 Stacked PR。
```

整理电子书时，将下面这句话发给能访问仓库和 GitHub Projects 的 AI 助手。

```text
请读取 https://github.com/lean-cn-law/cn-law-files 的 AGENTS.md，按规程从转换看板领取一本待领取的书，优先收录版本一致的官方全文，完成整理和校验，分批推送 Stacked PR 并更新看板。
```

想自己选书？在[馆藏目录](CATALOG.md)查到书号，把“一本待领取的书”换成“B003”或“B001 和 B003”。下次接着做，只需说“请按 AGENTS.md 继续我在转换看板上已领取的任务”。

首次使用请先查看[环境和权限](CONTRIBUTING.md#环境和权限)。仓库可公开阅读，组织看板仍为私有。使用自动认领和提交流程需要仓库与看板的写入权限。

---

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

首批馆藏《法律法规全书系列电子目录与增补》共 **149 份原件**，其中 146 份 PDF、2 份 Word 文档和 1 个压缩包。扣除 4 份下载联系说明和 1 份重复副本，首批共建立 **144 项整理任务**。最新进度见[转换看板](https://github.com/orgs/lean-cn-law/projects/2/views/2)。

| 我想查什么 | 从这里开始 |
| --- | --- |
| 某本书有没有收录，原件在哪里 | [馆藏目录](CATALOG.md)按书号列出资料和原件链接 |
| 某条文献在原书的哪一页 | [书目映射](collections/)按书号记录条目、位置、版本和正文路径 |
| 某部法律有哪些版本，某地有哪些法规 | [文献库](corpus/INDEX.md)按类别、地区和版本组织整理后的正文，详见[分类与格式](corpus/README.md) |
| 转录内容和原件是否一致 | [原始资料](rawdata/)保留原始文件，可用 Git LFS 按需下载 |

## 四、如何参与整理和复核？

- **认领书目**　在[转换看板](https://github.com/orgs/lean-cn-law/projects/2/views/2)选择一本或多本书。每本书一张卡片，使用独立分支，无需创建 Issue。
- **分批提交**　第一份 PR 提交目录清单，后续 PR 按专题分批提交正文，每一批以先前一批的分支为基础。具体操作见 [Stacked PR 指南](CONTRIBUTING.md#分批提交-stacked-pr)。
- **参与纠错**　打开[待审 PR](https://github.com/lean-cn-law/cn-law-files/pulls)，对照同版本官方原文或原件，在对应行指出差异并附上链接、条号或页码。尤其留意否定词、例外条件、金额和日期。
- **独立复核**　[自动校验](.github/workflows/check.yml)检查书目映射、版本和文件格式。正文准确性由人工核对，再由另一位贡献者独立复核。

## 五、常见问题

**怎样比较同一部文献的历次修订？**

从[文献索引](corpus/INDEX.md)进入版本导航，按日期查看不同正文。文献编号沿用首次正式名称，版本编号追加日期。可[在本地比较任意两版正文](corpus/README.md#生成索引和比较版本)。仓库不判定法律效力。

**需要下载整个资料库吗？**

可以只下载书目和已有正文。按[贡献指南](CONTRIBUTING.md)跳过 Git LFS 批量下载，认领后再拉取目标原件。

**馆藏里有这本书，是否表示全文已经整理完成？**

馆藏记录说明原件已入库。打开对应书目的 `book.json`，可在 “条目” 中查看已整理的条目。“路径” 为空时，该版本仍待补充。

**可以直接转载馆藏或把收录版本当作现行法使用吗？**

公开分发前，请逐项核实原件、出版社编排、注释和解读的授权范围。查阅具体规定时，请对照发布机关公布的文本并核实适用日期。本仓库用于资料整理、研究与交流，不构成个案法律意见。
