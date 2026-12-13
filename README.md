# 中文法律文献共建库

从法律汇编出发，按文献和版本整理可检索的 Markdown。多本书收录同一版本时，共用一份正文。

[转换看板](https://github.com/orgs/lean-cn-law/projects/2/views/2) · [馆藏目录](CATALOG.md) · [分类与格式](corpus/README.md) · [贡献指南](CONTRIBUTING.md)

## 复制一句话，让 Agent 开始工作

> 请按本仓库 AGENTS.md 工作，从转换看板领取一本待领取的书，优先收录版本一致的官方全文，完成整理和校验，分批推送 Stacked PR 并更新看板。

指定书目时，把“一本待领取的书”改成书号，例如“B001 和 B002”。继续上次任务时，把“领取一本待领取的书”改成“继续我已领取的书”。

首次使用需让 Agent 能访问本仓库和组织看板，具备写入权限，并安装 Git LFS、Python 3.10+ 和已登录的 GitHub CLI。[环境说明](CONTRIBUTING.md)

## 查阅资料

- [rawdata/](rawdata/) 保存原始 PDF、Word 和压缩包，通过 Git LFS 按需下载。
- [collections/](collections/) 按书号记录来源、原文位置、版本和正文路径。
- [corpus/](corpus/) 按法律、行政法规、地方性法规等类别保存独立文献。

馆藏包含目录、增补和参考资料。资料所载版本可能已被修订，公开分发前需逐项确认授权。
