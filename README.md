# 中文法学资料共建库

在[馆藏目录](CATALOG.md)中选择资料，把原件逐页转成可检索的 Markdown，或对照原件纠正已有转录。每份资料的 README 记录转换范围和复核进度。

首批收录《法律法规全书系列电子目录与增补》。部分文件只包含目录、增补或下载说明。请按实际内容转录，保留原始版本。资料的公开分发授权仍待核实。

## 如何让 Agent 工作

### 1. 选择任务

先在[已有 Issue](https://github.com/lean-cn-law/cn-law-files/issues)里搜索文件名，确认页码没有重叠，再[认领任务](https://github.com/lean-cn-law/cn-law-files/issues/new/choose)。私有仓库需要访问权限。提交 PR 还需要可推送的分支或获准使用的 fork。

### 2. 准备工作区

安装 Git 和 Git LFS，登录 GitHub 后执行以下命令。已有本地仓库可以直接从创建分支开始。

```bash
git lfs install
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/lean-cn-law/cn-law-files.git
cd cn-law-files
git switch -c transcribe/company-2025-p001
book='books/法律法规全书系列电子目录与增补/25年法律法规全书增值资料/中华人民共和国公司法及司法解释全书增补文件'
git lfs pull --include="$book/original.pdf" --exclude=""
```

### 3. 把任务交给 Agent

用 Codex 或其他可读写仓库的 Agent 打开项目。可以直接复制下面的任务，按需替换文件名、页码和 Issue 编号。

> 阅读 AGENTS.md 和 CONTRIBUTING.md。找到 25年法律法规全书增值资料中的《中华人民共和国公司法及司法解释全书增补文件》，只转录 PDF 第 1 页。先检查原件和已有进度，保留页码、标题、条号和表格。逐行对照原件，标出疑点，更新这份资料的 README，运行校验并给我查看差异和 PR 草稿。

纠错时可以这样写。

> 对照指定原件复核 chapters 中我选中的章节，只修复有原文依据的转录错误。列出每处修改的页码、修改前后文字和依据。原件自身的疑似错误另列说明。运行校验并准备 PR 草稿。

### 4. 检查并提交 PR

运行 `python3 scripts/check.py`，对照原件核实改动，特别注意日期、金额、否定词和条号。确认后可明确指示 Agent 将本次修改提交到工作分支、推送并创建 PR，附上 Issue、页码和待核实内容。详细步骤见[贡献指南](CONTRIBUTING.md)。

支持项目技能的 Codex 也可以调用 [law-transcribe](.agents/skills/law-transcribe/SKILL.md)。其他 Agent 直接遵循 [AGENTS.md](AGENTS.md)。
