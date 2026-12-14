---
name: law-work
description: 在 cn-law-files 收录法律文献、拆分书目、补全同版官方原文、转录或纠错，以及认领和续做看板任务、分批提交 Stacked PR。
---

按当前步骤选读。下文的“指南”指仓库根目录 CONTRIBUTING.md，“规范”指 corpus/README.md。已加载的规则无需重复读取。

- 收到 README 提示词或未指定方向的社区贡献请求，先读[社区自助流程](../../../CONTRIBUTING.md#社区自助流程)。依指南选择任务，再按需读[原文补全与转录](references/verification.md)或[领取与整理](references/collection.md)中关于原件的整理规则。社区贡献的认领和提交以自助流程为准。
- 单独纠错直接读[原文补全与转录](references/verification.md)和指南「持续纠错」。通过 Fork 提交时读「从 Fork 贡献」，跳过看板、拆目和分支栈。
- 领取或继续 B 书目、L 文献任务读[领取与整理](references/collection.md)。仅新增原件查指南「新增书目和校验」。
- 收录或复核正文读[原文补全与转录](references/verification.md)。新增版本查规范「编号」「目录和字段」，涉及书目再查「书目引用」。
- 维护分支栈或合并读[分批提交](references/submission.md)。权限、认领冲突或回填异常查[排障](references/troubleshooting.md)。

大文件先按任务号、名称或日期筛选。用 `rg -n '^## ' CONTRIBUTING.md corpus/README.md` 定位章节，按行截取。批量处理只输出统计、异常和当前批次。
