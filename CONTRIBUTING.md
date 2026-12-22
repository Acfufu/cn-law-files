# 共建操作指南

## 环境和权限

[社区任务看板 #2](https://github.com/orgs/lean-cn-law/projects/2/views/3)、[总目录](REGISTRY.md)和[进度](DASHBOARD.md)均公开。社区成员可以直接从个人 Fork 提 PR。只有维护看板、向上游推送分支才需要相应写权限。

## 社区自助流程

收到 README 的通用请求时，Agent 自行完成以下步骤。用户无需加入组织、申请 `project` 授权或创建 Issue。社区自助只用个人 Fork，跳过 `board.py claim`、`stack.py` 和看板回填。指定了具体文献的用户可以直接按[从 Fork 贡献](#从-fork-贡献)办理。

### 自动选一项

先检查本人是否有符合用户要求、尚未完成的社区 PR，有则沿用原分支续做。没有时，在最新上游 `main` 的干净工作区运行 `python3 scripts/community.py`。用户指定方向时改用下表对应命令。首次克隆可用 `GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/lean-cn-law/cn-law-files.git`。脚本默认匿名读取公开看板、上游工作分支和开放 PR（含草稿），设置 `GITHUB_TOKEN` 可提高接口配额。默认从可领取且条目为空的待整理原件中随机选一本拆目。没有可拆目的原件时，先查历史缺口，再随机选择交叉核验、差异处理、已有书目的未关联条目或官方原文补全任务。官方原文按目标清单优先级选取，同级优先已有官网线索的版本，在同组随机选取。选中只代表当前可做，首次打开 PR 才记录认领。

| 方向 | 指定方向的可选命令 | 本批成果 |
| --- | --- | --- |
| B 只拆目 | `python3 scripts/community.py --kind catalog` | 首批按原件顺序记录目录和页码或定位。没有可拆目的原件时停止。 |
| V101 交叉核验 | `python3 scripts/community.py --kind verify` | 从已比对的记录选一项，核对同版及完整性并回填依据。 |
| D004–D006 目录缺口 | `python3 scripts/community.py --kind gap` | 按篇核对和补收，回填同版书目。 |
| D001–D003 差异处理 | `python3 scripts/community.py --kind diff` | 领取历史索引、上游文本或原件异文中的一条疑点。 |
| V001 等官方原文补全 | `python3 scripts/community.py --kind official` | 从已收录且获取方式不是“官方原文”的版本中选一份。按[补全流程](#补全官方原文)直接提取同版官网全文，保留版本编号和原出处。 |
| L 历史补收 | `python3 scripts/community.py --kind history` | 按优先级查公开 `registry/` 中缺失的全文、修正案或决议。用版本编号核对日期和正式名称，查同版官方全文，按[版本规范](corpus/README.md)新增独立文件。 |
| B 原件转换 | `python3 scripts/community.py --kind convert` | 只下载对应原件并核对 SHA-256。未拆目的书先整理目录及页码或定位，未匹配的路径填 `null`。已有目录则选一条缺口，先复用同版正文，再查官方全文。 |

新建文献前用 `python3 scripts/versions.py "正式题名"` 检索异写和历史名称，按[编号规则](corpus/README.md#编号)核对结果，避免重复建档。校验提示官网线索关联冲突或文号重复时，检查本批涉及的版本，在 PR 中说明保留或合并的依据。

### 交叉核验与差异处理

D004 查同名或疑似异写，D005 补收未命中同名或已辨明确实缺版的正文，D006 查日期不完整的条目。按题名和完整日期合并引用，日期不全时按原件定位分派。核对每处引用的机关、文号和版本后再关联，必要时保留原题名。更新对应 `book.json` 和目录即可，**不用另填核对记录**。合入后按实际缺口更新任务。整书被占用时暂停派发涉及该书的单篇任务，已有单篇 PR 时也跳过对应整书。看板显示总缺口，实际可领取数受在途任务影响。

同名但可以确认另有版本，尚无同版全文时，路径保留 `null`。可在书目条目增加 `缺版依据` 对象，填入与该条目一致的 `题名` 和 `日期`、可核对版本的政府官网 `来源` 和含文号或修改条款的 `说明`。同组各处引用均有依据且没有异写疑点时转入 D005。馆藏出现相同题名及日期后，未关联的条目返回 D004 核对。仅有修改通知时不能据此自行合成修订全文。

以下核对记录流程适用于 V101 和 D001–D003。

V101 是 [lawtext 比对结果](history/lawtext比对.tsv)中尚无有效凭据的一致项。D001 来自[历史索引疑点](history/README.md)，D002 来自 lawtext 未定位、日期、排版或文字差异，D003 来自[原件文字差异](history/原件比对例外.tsv)。任务按记录拆分，可能涉及同一个版本，各池数量不能相加当作文献缺口。可以指定任务池，如 `python3 scripts/community.py D001`。

1. 依照返回的路径、编号和[比对方法](history/交叉核对.md)定位同版资料。优先复用本地快照或原包。核对题名、制定机关、版本依据、首末条和附件，逐处查清异文。只有索引号时从来源清单查起。
2. 确认错误时修正正文或映射。确属来源异文的保留原文，说明各自出处。未查清的疑点不结项。交叉核验结果单独记录，不据此把获取方式改为官方原文。
3. 在脚本返回的「记录」路径新建 JSON。原样复制「任务号」和「核对对象」，另填「依据」（来源网址、固定提交或原件摘要）、「定位」（条款、档内路径等）和「结论」（核验范围、异文及处理结果）。五项均为非空字符串。提交记录后按下方流程发 PR，合入主干后该任务号退出候选。其他记录仍可领取。

更新上游比对清单时用 `python3 scripts/crosscheck.py --tasks laws.tar.gz 新表.tsv`，对照固定快照和旧表，确认差异后更新 `history/lawtext比对.tsv`。自动跳过已有官方原文的版本。用同一快照加 `--verified` 代替 `--tasks`，复算 [lawtext 一致凭据](history/lawtext一致凭据.tsv)。馆藏文件摘要改变时自动重新开放核对。

### 批量核对馆藏

先复用已有官方原文、缓存和[原件比对记录](history/原件核对.md)。再用本地上游快照交叉比对，跳过一致项。没有上游覆盖的记录不自动排入下载队列。优先查缺文、日期冲突和实质文字差异，按需抽查。对有疑点的 DOCX 先[比对官网文件信息](history/交叉核对.md)，证据不足且确需核实正文时才下载对应文件。核对馆藏与补全官方原文分开统计。

### 补全官方原文

1. 查看任务给出的路径和官网线索。核对正式名称、制定机关、文号、题注、通过或修订日期。L 和 B 任务同样优先找同版官方全文。共享同一网址的多个日期应分别查证。
2. 直接从官网网页、Word 或 PDF 提取。国家法律法规数据库标准详情链接可运行 `python3 scripts/official.py "正文路径"` 预览纯文本 DOCX，命令只输出候选段落。其他来源、复杂排版和附件按[原文补全与转录](.agents/skills/law-work/references/verification.md)处理。
3. 对照官方文件检查首末条、增补条款、表格和附件，清除导航。无需逐字对照旧整理稿。按[元数据规范](corpus/README.md#原文入口与待核验版本)在同一路径替换全文，保留编号和旧出处，PR 写明同版和完整性依据。实际修法另增版本。
4. 缺失附件、日期冲突、网页不可读或无法确定同版时保留原稿，不改为官方原文。可另选版本或指定其他方向，尊重用户限定范围。仅有链接、原件比对一致或改校对状态都不算补全。纠错随时可提，无需独立核验任务。

### 一个 PR 认领并交付

1. 用当前 GitHub 账号创建或复用个人 Fork，核对父仓库，禁止覆盖同名无关仓库。分支用 `community/<任务号>`，标题以 `[任务号]` 开头，均自动代入脚本返回的完整任务号。V、D 卡片按类别分组，完整任务号含版本或核对对象的摘要，同池不同记录可以并行。
2. 按[从 Fork 贡献](#从-fork-贡献)生成索引并校验。首次发布前，在干净的最新上游 `main` 工作区运行 `python3 scripts/community.py <任务号>` 复查，核对返回的版本编号，并查看其他开放 PR 的改动是否涉及同一文献或书目。不要在已补齐缺口的修改分支上复查。接口不可用时核对公开网页及 PR，不能确认空闲时说明原因。
3. 只推送自己的分支，向 `lean-cn-law/cn-law-files:main` 提一个正式 PR，写明任务号、版本、范围、依据、缺口和校验结果，将链接交给用户。需跨时段续做时，有实质改动后可先发 Draft，完成后在同一 PR 转为正式。无需回填看板。发布需要 GitHub 登录和个人 Fork 写权限，缺少时先完成可做的本地工作。

认领以开放 PR 为准。脚本按分支名或标题开头的任务号避开已占用任务。并发提交时优先保留先开的 PR。合并后以主干书目、版本和获取方式判断剩余缺口。维护者在主干运行 `python3 scripts/board.py sync`、`sync --laws` 和 `sync --official` 分别刷新 B、L 和 V 卡片。V 卡片展示该类待补官方原文数量，不独占整类。

### 从 Fork 贡献

纠错、补来源和新增版本均可以通过普通 PR 提交。先检查[已有 PR](https://github.com/lean-cn-law/cn-law-files/pulls)，再 [Fork 仓库](https://github.com/lean-cn-law/cn-law-files/fork)，从最新的上游 `main` 建立自己的分支。无需运行 `board.py claim` 或 `stack.py`。提交时将目标仓库设为 `lean-cn-law/cn-law-files`，目标分支设为 `main`，附上同版来源和校验结果。

本地校验使用 Python 3.10+、Git 和 Git LFS。以下示例适用于 Bash 或 Zsh，将 YOUR-LOGIN 换成自己的用户名。

```bash
git lfs install
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/YOUR-LOGIN/cn-law-files.git
cd cn-law-files
git remote add upstream https://github.com/lean-cn-law/cn-law-files.git
git fetch upstream main
git switch --no-track -c contribution/source-fix upstream/main
```

修改后运行 `python3 scripts/check.py --index`，检查生成的导航和目录，暂存相关文件后执行 `python3 scripts/check.py` 和 `git diff --cached --check`。提交并推送到自己的 Fork 后即可在 GitHub 上发起 PR。

### 分支与标题分类

PR 标题不只是描述：`community.py` 和 `board.py` 按分支名或标题开头的任务号判断任务占用，标题前缀应能让人和脚本一眼分清批次类型。脚本类 PR 统一用半角冒号。

| 类型 | 分支 | 标题 | 示例 |
| --- | --- | --- | --- |
| 看板任务（B、L） | `work/<任务号>/<两位批号>` | `[<任务号>] …` | `[B101] 拆分劳动法实用版增补 55 条目录…` |
| 看板任务（V、D 卡片） | `community/<完整任务号>` | `[<完整任务号>] …` | `[V0001-3f9a2b8c…] 补全××条例 2015-12-03 官方原文` |
| 数据批次（无看板认领） | `work/<主题>-<YYYYMMDD>-<序号>` | `补全 N 份…（<范围><日期>批）` | `补全 32 份国家法律法规数据库同版原文（20261215 广州市批）` |
| 工具与校验脚本 | 同上 | `<脚本名>: 一句话改动` | `automerge:加密与不支持的 zip 形态转为可读拒绝` |
| 纠错与来源核验 | 同上 | 直述改动，无固定前缀 | `更正××决定的制定机关及日期依据` |

完整任务号由版本编号或核对对象生成的摘要构成，见[一个 PR 认领并交付](#一个-pr-认领并交付)。Stacked PR 的批号按 01、02 顺延，见[分批提交 Stacked PR](#分批提交-stacked-pr)。

### 提交状态

每批工作完成且本地校验通过后，默认提交正式 PR（Ready for review）。使用 GitHub CLI 时直接运行 `gh pr create`，省略 `--draft`。此规则适用于 Fork、看板任务和 Stacked PR。即使整本书尚未整理完，或前序 PR 尚未合并，已完成的批次也可直接提交正式 PR。

仅在本批仍有工作未完成时使用 Draft，并在说明中列出剩余事项。完成并通过校验后，在原 PR 页面点击 **Ready for review**，或运行 `gh pr ready 123`（将 123 换成实际编号）。CI 通过后草稿仍需主动转为正式 PR。[自动合并条件](#官方原文自动合并)另行适用。

### PR 模板与独立审查

网页端新建 PR 默认加载 [.github/pull_request_template.md](.github/pull_request_template.md)。按任务场景可使用 `.github/PULL_REQUEST_TEMPLATE/` 下的专用子模板（命令行加 `--template <文件名>`，如 `gh pr create --template official.md`；网页链接后加 `?template=<文件名>`）；`community.py` 也会在返回 JSON 的 `推荐模板` 字段给出对应路径，传给 `--template` 时只取其中的文件名部分（gh 把该参数写作模板文件名，示例为 `--template "pull_request_template.md"`）：

| 子模板 | 适用场景 |
| --- | --- |
| `official.md` | 官方原文新增与补全（`V` / `L` / 批量官文） |
| `correction.md` | 纠错、差异核对、书目拆目与原件关联（`B` / `D` / `V101` / 勘误） |
| `tooling.md` | `scripts/`、`.github/`、治理规范与 Skill 改动 |

需人工复核的 PR 可由未参与撰写的维护者或只读 Agent 按 [law-review](.agents/skills/law-review/SKILL.md) 独立审查：仅打开本次 diff 命中的轨道清单，按 [输出协议](.agents/skills/law-review/protocol.md) 在 PR Review 中给出带 40 位 `HEAD SHA`、阻断/非阻断意见与 `VERDICT` 的结论。符合[官方原文自动合并](#官方原文自动合并)条件的纯官文 PR 不要求先经人工审查。

### 使用看板脚本

`board.py claim` 在上游创建分支并写入目标看板，`stack.py` 向上游推送分支并更新卡片。两者需要仓库和对应看板的写权限。请维护者分别授予访问权。GitHub CLI 的授权范围只决定工具能使用哪些已有权限，无法授予账号新的仓库或看板角色。

在上述本地工具之外安装 GitHub CLI。首次使用先运行 `gh auth login -h github.com`，已登录时用 `gh auth status` 确认账号和授权范围。使用 GitHub CLI 的 OAuth 登录时，按需补充权限。

| 用途 | 命令 |
| --- | --- |
| 认领任务和维护看板 | `gh auth refresh -h github.com -s project` |
| 同时管理看板和修改 Actions 工作流文件 | `gh auth refresh -h github.com -s project,workflow` |

只需执行适用的一行。已具备相应权限时跳过。提交法律资料和触发已有 CI 无需 `workflow`。已有 `project` 时可单独追加 `-s workflow`。详见 [GitHub CLI 授权说明](https://cli.github.com/manual/gh_auth_refresh)和 [Projects 访问管理](https://docs.github.com/en/issues/planning-and-tracking-with-projects/managing-your-project/managing-access-to-your-projects)。

看板脚本使用上游仓库作为 `origin`。已有克隆先用 `git remote -v` 确认，使用 Fork 的贡献者可另建工作目录。

```bash
git lfs install
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/lean-cn-law/cn-law-files.git
cd cn-law-files
python3 scripts/board.py mine
python3 scripts/board.py list --status 待领取
```

## 领取与续做

以下命令以 B001、B002 为例，按需替换。先核对当前登录账号。每本书使用独立分支，认领时创建远端首个分支防止并发抢占。同批任务逐本认领，失败后用 mine 查看已成功的部分。

```bash
python3 scripts/board.py claim B001 B002
git fetch origin
git switch --track origin/work/B001/01
raw=$(python3 -c 'import json; print(json.load(open("collections/B001/book.json"))["原件"])')
git lfs pull --include="$raw" --exclude=""
python3 scripts/check.py
```

已有本地分支直接切换。多书并行时使用独立 worktree。远端分支已存在而卡片仍未登记时，请维护者核对分支创建记录、提交和未关闭 PR 后修复卡片。不要覆盖已有分支。遇阻执行 `python3 scripts/board.py update B001 --status 有阻塞 --note "具体原因"`。

## 分批提交 Stacked PR

未拆目的书第一批只提交目录映射。已拆目书籍和法律文献任务可直接从正文开始。后续每批建议收录 5～10 份相关文献，长篇可单独提交。参照[格式说明](corpus/README.md)。发布脚本会推送当前分支。首批 PR 指向 main，前序 PR 仍开启时，后续 PR 指向前序分支。脚本会记录链接并更新进度。首次发布前，按 [.github/PULL_REQUEST_TEMPLATE/](.github/PULL_REQUEST_TEMPLATE/) 中对应场景子模板（L 任务参考 `official.md`，B 任务参考 `correction.md`，通用兜底见 `.github/pull_request_template.md`）在仓库外写好本批 PR 正文。

```bash
git add collections/B001/book.json
git diff --cached --check
git diff --cached
git commit -m 'B001 建立文献清单'
python3 scripts/stack.py '建立文献清单' /tmp/B001-01.md
git switch -c work/B001/02
```

第二批从第一批末尾分出，暂存本批正文及映射，提交后用新的标题和正文文件再次运行 stack.py。后续按 03、04 顺延。每批先核对前序 PR 的 head 与当前分支祖先关系。只修订已有 PR 时向原分支推送，再用 board.py update 刷新卡片。前序已合并时，stack.py 自动将新 PR 的目标设为 main。若 PR 已创建而更新失败，用 `--prs` 补录完整链接列表，不重复创建。

按栈底到栈顶合并。前序合并后执行 `git fetch origin`，核对下一层差异，将其 base 改为 main。若 squash 或 rebase 合并造成重复提交，使用前序合并前的准确 head SHA 作为分界，在下一层分支执行 `git rebase --onto origin/main <前序原始SHA>`，检查差异并获授权后使用 `git push --force-with-lease`。逐层处理剩余分支，确认新 base 后再删除旧分支。不要改写他人的提交。

看板只保留待领取、处理中、已完成和有阻塞。提交后保持处理中，全部目标合入 main 后即可标为已完成。无法取得缺失版本时标为有阻塞并注明原因。完成后仍可继续纠错。

## 官方原文自动合并

项目无需人工审批或独立复核。面向 main 的非草稿 PR 通过资料校验后，[GitHub Actions](.github/workflows/official-merge.yml) 自动比对来源并按核验的提交合并。直接在 GitHub 上提交也适用。已发布的 PR 在调整 base、更新提交或网络恢复后，可从最新 main 运行 `python3 scripts/automerge.py 123`，将 123 换成 PR 编号。**该命令拒绝由 PR 作者本人运行**：运行账号与 PR 作者相同时直接报错退出，请交由他人合并；确需本人合并时显式设 `CN_LAW_ALLOW_SELF_MERGE=1`，日志会留下放行记录。GitHub 尚未算出合并性时，该命令按 5 秒间隔最多重询 13 次，仍未确认即不合并——不把「计算中」当作「可合」。合并后用 board.py update 更新对应卡片。

自动合并支持新增官方原文及配套导航、元数据和书目映射。已有版本替换仅在原有官网线索指向国家法律法规数据库标准详情页、原出处已保留、身份和日期依据等字段不变、题注末日期等于版本日期、纯文本 DOCX 全文比对通过时进入自动合并。复杂排版、附件线索和其他替换由维护者处理。校对状态填“机器校验”，保留来源和获取日期。官网须能通过 HTTPS 读取。国家法律法规数据库的标准详情页按 DOCX 全文比对，其他受支持的网页检查标题和正文是否出现在网页中。网页匹配无法保证全文没有遗漏。草稿、未解决的疑点、来源不匹配、混合代码改动、OCR 和纠错 PR 不自动合并。修改 `registry/` 收集计划、上传 `rawdata/` 原件、仅复用已有版本、仍保留待核验状态的 PR 也不自动合并。维护者在 CI 通过后处理这些 PR。

### PR 自动打标与离线预审

[GitHub Actions](.github/workflows/label.yml) 在 `资料校验` 完成后自动运行，并每 6 小时对全部开放 PR 执行一次定时对账（同时支持手动 `workflow_dispatch` + `dry_run` 演练）。工作流始终检出可信 `main` 且不执行 PR 代码，覆盖面向 `main` 与堆叠分支的全部开放 PR。

**自动打标**（[scripts/label.py](scripts/label.py)）只增不删，不会移除人工补打的标签：

| 命中 | 标签 |
| --- | --- |
| 仅改动 `.github/`、`AGENTS.md`、`.agents/`、`CONTRIBUTING.md`、`README.md`、`DASHBOARD.md`、`docs/` | 治理 |
| 含 `corpus/**/versions/` 下的版本文件 | 官方原文 |
| 含 `scripts/` 或 `docs/` 改动，或标题为 `<脚本名>: …` | 工具脚本 |
| 含 `.github/workflows/`、`scripts/{check,automerge,versions,label,prereview}.py`、`AGENTS.md`、`.agents/`、`registry/` | 高影响基建 |
| 含上述白名单及 `check.py --index` 配套生成物之外的文件（如 `collections/` 映射、`registry/`、`rawdata/`、`history/` 非自动表、`scripts/`） | 需人工复核 |

`dist/` 始终不计入「需人工复核」；纯官方原文 PR 随 `check.py --index` 同步更新的目录、导航与馆藏清单（`corpus/INDEX.md`、`REGISTRY.md`、`CATALOG.md`、`history/README.md`、`history/馆藏版本.tsv` 及书目目录 `README.md`）以及书目元数据 `metadata.yaml` 也不再误触发「需人工复核」。「需人工复核」与「高影响基建」只作提示，不改变[官方原文自动合并](#官方原文自动合并)的判定口径。issue 标签由两个 issue 模板的 `labels` 字段直接指定，无需脚本。

**离线预审摘要**（[scripts/prereview.py](scripts/prereview.py)）100% 为提示性检查，绝不阻断合并、绝不联网抓取官网：

- 所有受检 PR 的命中轨道、离线自动合并结构预检结果与表单/冲突/堆叠提醒均写入 GitHub Actions Step Summary；
- 仅当命中人工复核/高影响基建、命中「工具脚本」或「治理」标签、存在离线可判定的自动合并阻断原因（如非 `main` base、白名单外文件、`日期依据` 等不可变字段变动、题注末日期与版本不符）、表单缺关键项、合并冲突或存在开放堆叠子 PR 时，才在 PR 上维护**一条幂等评论**；纯通过离线预检的官方原文 PR 保持评论区静默。

**只读队列巡检**（[scripts/queue_digest.py](scripts/queue_digest.py)）：维护者或审查者在本地运行 `python3 scripts/queue_digest.py --markdown`（支持 `--json` 与单次接口的 `--fast` 模式；`--fast` 不查逐 PR 文件清单，高敏仅统计已有标签、自动合并漏斗不检查），可集中查看开放 PR 的堆叠分支链拓扑、冲突 PR、合并性仍标为「计算中」的 PR、滞留 Draft、零标签、高敏、外部 Fork 与源仓库不可见 PR，以及官方原文自动合并的路径与状态级离线漏斗（仅覆盖成功拉取改动文件清单的 PR，`--fast` 或详情拉取失败时不完整）。`label.yml` 定时对账也会自动把巡检摘要写入 Actions Step Summary，不在旧 PR 评论区刷催办。

## 持续纠错

任何人都可从最新 main 创建分支，通过自己的 Fork 或有写权限的仓库提交纠错 PR，无需认领。写明版本编号、原文位置、改动前后文字和同版来源。只纠正收录偏差，保留原始文件中的表述。实际修法请新增版本。

## 新增书目和校验

1. 核实来源和分发范围。原件放入 rawdata，按来源保留子目录，检查 Git LFS 指针。
2. 使用未占用的新书号建立 collections/Bxxx/book.json，沿用已有字段。“来源路径”为 rawdata 下的相对路径，“摘要”为原件的 SHA-256。“类型”取待整理、待检查、附件或重复。相同摘要在“重复书号”填首份书号。书号分配后保持稳定。
3. 暂存原件，执行 `python3 scripts/check.py --index`，提交更新后的 CATALOG.md。合并后由看板同步服务补齐卡片。附件和重复项跳过。
4. 每批新增或更新版本时，按[版本规范](corpus/README.md)填写中文元数据，运行 `python3 scripts/check.py --index`，一并提交更改的索引、版本导航和书目。每批执行 `python3 scripts/check.py` 和 `git diff --cached --check`。推送和 PR 会触发 GitHub Actions。CI 校验 LFS 指针、书目映射、版本和正文格式，本地额外核对已下载原件。来源权威性、链接有效性、条文顺序与文字准确性可由社区持续核对。

### 历史清单与原件退出

`python3 scripts/check.py --index` 也更新 `history/馆藏版本.tsv` 和 `history/README.md`，提交时一并检查。外部基线由 `scripts/history.py` 中固定的上游快照生成。下载相应的 `new_list.json` 后用 `python3 scripts/history.py <文件路径>` 校验摘要并生成 `history/来源清单.tsv`。更新快照时同时核对提交号、摘要、字段和差异。

按[原件比对与退出规程](history/原件核对.md)复查书目。不要直接删除原件。对退出包保留原书号和历史链接，新增贡献不得依赖已退出路径。

### 索引来源

[来源清单](history/来源清单.tsv)按国家法律法规数据库详情编号去重。以 [china-laws 固定快照](https://github.com/whthomas/china-laws/blob/fc520b5a25098df3ca6e5982ae4dfd87229a6902/new_list.json)的 31,782 条记录为基础，与 2026-12-14 导出的《法规索引.zip》内 31,804 个唯一编号比对。原包 SHA-256 为 `8a85c2604e4e2020b9960b1fd1f4e620a2743380821c9c391d691ac18a7b6fa8`。共用 31,780 个编号，保留原公布日期、制定机关及分类。原清单独有的两条通辽市记录保留。

《法规索引》仅保存[新增 24 条](history/法规索引增补.tsv)。上面的重建命令会一并读取增补表。新索引只含题名、分类、编号和详情链接；24 条的公布日期和制定机关已按编号取自国家法律法规数据库详情接口（2026-12-14 核对）。官网线索按编号、原件摘要或唯一同名同日同机关匹配，仍需查证正文。链接形如 `https://flk.npc.gov.cn/detail?id=索引号`。

## 法律文献收集

[社区任务看板](https://github.com/orgs/lean-cn-law/projects/2/views/3)按文献组织任务，使用 L 编号。B 编号仍用于电子书。先从[总目录](REGISTRY.md)查缺失日期，再核对未合并 PR 和已认领任务。以下 L001 仅示范命令，认领前请替换为有缺口且可领取的任务号。没有可领取项时，可以参与[持续纠错](#持续纠错)。

```bash
python3 scripts/board.py mine --laws
python3 scripts/board.py list --laws --status 待领取
python3 scripts/board.py claim L001 --laws
git fetch origin
git switch --track origin/work/L001/01
```

任务号只用于协作。直接从官方来源收录的版本须与 registry 的文献编号和日期完全相符，可免建电子书映射。新增任务时在 registry/类别 下复制同类 JSON，分配未用的任务号，按实际沿革填写来源。修正案单列，缺失的全文不自行拼接。版本日期采用原文可核的公布、修正、修订或通过日期，记录相应依据。未能确认的只保留线索。

更新正文后运行 `python3 scripts/check.py --index`，一并提交 README.md、DASHBOARD.md、REGISTRY.md、corpus/INDEX.md、dist/ 和相关文献目录。CI 会按最新正文重算并检查结果。`dist/` 是官方原文池的条级索引和试点 drop，由 `scripts/article_index.py` 生成，见 [dist/README.md](dist/README.md)。执行 `python3 -m unittest discover -s scripts` 测试统计和版本校验。按前述 Stacked PR 流程提交，stack.py 自动识别 L 分支并回填看板。维护者在合并后运行 `python3 scripts/board.py sync --laws` 更新看板进度，缺口仍在时可继续补收。

文献覆盖率和版本覆盖率限定在已登记的收集计划，包含已收录的待核验版本。每个文献至少命中一份目标全文才计入覆盖。独立文件按其自身编号及日期精确匹配。官方来源率统计全库版本中“官方原文”的占比。计划外文献见 corpus/INDEX.md。

卡片直接列出版本、正文链接和缺口。运行 `python3 scripts/board.py sync --laws` 前，先推送生成清单的提交。同步优先使用与本地清单一致的 main，否则链接到已推送的提交。合并后在更新的 main 上再次同步即可切回主分支。手写备注请放在自动生成的清单区域外。

[lawtext/laws 固定快照](https://github.com/lawtext/laws/tree/3a1e178ea06a202cb6f50acc904fba85228dd7a6/content)另提供 2,527 条中文索引。仅取宪法、法律、行政法规、监察法规、司法解释目录的 Markdown 文件头，核对文件名、id 和数据库详情链接。按 id 与上述两份索引比对，2,492 条已有记录的题名、公布日期和机关一致。将其余 35 条的 id、title、publication_date、author 和目录名按 id 排序，保存为 [lawtext 增补表](history/lawtext增补.tsv)，随上述命令重建清单。

其中 33 条行政法规在原清单中有同名、同公布日、同机关的不同编号。保留两组索引线索，不覆盖已有链接。2 条司法解释已有馆藏，按题名、日期和原文核对关联。索引不导入上游效力标注，也不改变正文校对状态。


### 看板自动同步

社区领取统一使用 [Project #2](https://github.com/orgs/lean-cn-law/projects/2/views/3)。维护端在独立目录定时运行 `scripts/sync_projects.sh <专用状态目录>`，通过两条路径同步看板：

- **主干更新路径**：远端 `main` 出现新提交时，运行 `python3 scripts/board.py sync --all --pulls-state <状态文件>`，重算所有任务池及书目进度，并结合全量 PR 记录回填卡片。
- **轻量 PR 路径**：`main` 未变但开放或近期关闭的 PR 列表发生变动时，运行 `python3 scripts/board.py sync --pulls --if-changed <状态文件>`，仅读取 GitHub PR 接口与看板快照，不扫描正文目录。

PR 回填仅严格匹配分支名或标题中的任务号，不按改动文件反推：`B`/`L` 卡片在有开放 PR（含草稿）时自动填入「关联 PR」和「处理中」（Fork/社区 PR 写入临时认领人标记，合入后若仍有缺口或未合入关闭则自动释放；上游 `work/` 分支 PR 与人工认领保持长期归属，人工标记「有阻塞」不被覆盖）；`V`/`D` 池卡动态展示当前开放 PR 链接及 `· 在途 N 个` 计数。调试或验收时可加 `--dry-run` 只打印拟执行变更。

定时服务运行在维护机，离线后在下一次联网运行时补同步；仓库内未配置任何调用 `sync_projects.sh` 的工作流或计划任务，GitHub 侧此链路未启用。更新同步逻辑后需要重新部署可信的 scripts 目录。手工重算时在最新 main 上运行上述 board 命令。社区成员不需要看板写权限。
