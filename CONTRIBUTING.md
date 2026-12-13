# 共建操作指南

## 环境和权限

使用 Python 3.10+、Git、Git LFS 和 GitHub CLI。组织成员需要仓库和[转换看板](https://github.com/orgs/lean-cn-law/projects/2/views/2)的写入权限。首次使用可执行以下命令，已克隆时跳过 clone。用 `gh auth status` 查看现有权限。看板操作需要 `project`，修改 Actions 工作流还需要 `workflow`。同时维护两者时可一次执行 `gh auth refresh -h github.com -s project,workflow`。普通资料贡献无需申请工作流写入权限。

```bash
git lfs install
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/lean-cn-law/cn-law-files.git
cd cn-law-files
gh auth status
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

第一批只提交目录映射，后续每批建议收录 5～10 份相关文献，长篇可单独提交。参照[格式说明](corpus/README.md)。发布脚本会推送当前分支、创建指向前序分支的 PR，记录链接并更新进度。首次发布前，按 .github/pull_request_template.md 在仓库外写好本批 PR 正文。

```bash
git add collections/B001/book.json
git diff --cached --check
git diff --cached
git commit -m 'B001 建立文献清单'
python3 scripts/stack.py '建立文献清单' /tmp/B001-01.md
git switch -c work/B001/02
```

第二批从第一批末尾分出，暂存本批正文及映射，提交后用新的标题和正文文件再次运行 stack.py。后续按 03、04 顺延。每批先核对前序 PR 的 head 与当前分支祖先关系。只修订已有 PR 时向原分支推送，再用 board.py update 刷新卡片。若 PR 已创建而更新失败，用 `--prs` 补录完整链接列表，不重复创建。

按栈底到栈顶合并。前序合并后执行 `git fetch origin`，核对下一层差异，将其 base 改为 main。若 squash 或 rebase 合并造成重复提交，使用前序合并前的准确 head SHA 作为分界，在下一层分支执行 `git rebase --onto origin/main <前序原始SHA>`，检查差异并获授权后使用 `git push --force-with-lease`。逐层处理剩余分支，确认新 base 后再删除旧分支。不要改写他人的提交。

看板只保留待领取、处理中、已完成和有阻塞。提交后保持处理中，全部目标合入 main 后即可标为已完成。无法取得缺失版本时标为有阻塞并注明原因。完成后仍可继续纠错。

## 官方原文自动合并

项目无需人工审批或独立复核。面向 main 的非草稿 PR 通过资料校验后，[GitHub Actions](.github/workflows/official-merge.yml) 自动比对来源并按核验的提交合并。直接在 GitHub 上提交也适用。已发布的 PR 在调整 base、更新提交或网络恢复后，可从最新 main 运行 `python3 scripts/automerge.py 123`，将 123 换成 PR 编号。合并后用 board.py update 更新对应卡片。

自动合并只处理新增的“官方原文”版本及配套导航、元数据和书目映射。校对状态填“机器校验”，保留来源和获取日期。官网须能通过 HTTPS 读取并匹配标题和正文。草稿、未解决的疑点、来源不匹配、混合代码改动、OCR 和纠错 PR 不自动合并。其他 PR 仍需通过 CI。

## 持续纠错

任何人都可从 main 直接提交纠错 PR，无需认领。写明版本编号、原文位置、改动前后文字和同版来源。只纠正收录偏差，保留原始文件中的表述。实际修法请新增版本。

## 新增书目和校验

1. 核实来源和分发范围。原件放入 rawdata，按来源保留子目录，检查 Git LFS 指针。
2. 使用未占用的新书号建立 collections/Bxxx/book.json，沿用已有字段。“来源路径”为 rawdata 下的相对路径，“摘要”为原件的 SHA-256。“类型”取待整理、待检查、附件或重复。相同摘要在“重复书号”填首份书号。书号分配后保持稳定。
3. 暂存原件，执行 `python3 scripts/check.py --index`，提交更新后的 CATALOG.md。合并后由维护者运行 `python3 scripts/board.py sync` 补齐卡片。附件和重复项跳过。
4. 每批新增或更新版本时，按[版本规范](corpus/README.md)填写中文元数据，运行 `python3 scripts/check.py --index`，一并提交更改的索引、版本导航和书目。每批执行 `python3 scripts/check.py` 和 `git diff --cached --check`。推送和 PR 会触发 GitHub Actions。CI 校验 LFS 指针、书目映射、版本和正文格式，本地额外核对已下载原件。来源权威性、链接有效性、条文顺序与文字准确性可由社区持续核对。

## 法律文献收集

[收集看板](https://github.com/orgs/lean-cn-law/projects/3/views/2)按文献组织任务，使用 L 编号。B 编号仍用于电子书。先从[总目录](REGISTRY.md)查缺失日期，再核对未合并 PR 和已认领任务。

```bash
python3 scripts/board.py mine --laws
python3 scripts/board.py list --laws --status 待领取
python3 scripts/board.py claim L001 --laws
git fetch origin
git switch --track origin/work/L001/01
```

任务号只用于协作。直接从官方来源收录的版本须与 registry 的文献编号和日期完全相符，可免建电子书映射。新增任务时在 registry/类别 下复制同类 JSON，分配未用的任务号，按实际沿革填写来源。修正案单列，缺失的全文不自行拼接。版本日期采用原文可核的公布、修正、修订或通过日期，记录相应依据。未能确认的只保留线索。

更新正文后运行 `python3 scripts/check.py --index`，一并提交 README.md、DASHBOARD.md、REGISTRY.md、corpus/INDEX.md 和相关文献目录。CI 会按最新正文重算并检查结果。执行 `python3 -m unittest discover -s scripts` 测试统计和版本校验。按前述 Stacked PR 流程提交，stack.py 自动识别 L 分支并回填看板。维护者在合并后运行 `python3 scripts/board.py sync --laws` 更新看板进度，缺口仍在时可继续补收。

文献覆盖率和版本覆盖率限定在已登记的收集计划。每个文献至少命中一份目标全文才计入覆盖。独立文件按其自身编号及日期精确匹配。官方来源率统计全库版本中“官方原文”的占比。计划外文献见 corpus/INDEX.md。

卡片直接列出版本、正文链接和缺口。运行 `python3 scripts/board.py sync --laws` 前，先推送生成清单的提交。同步优先使用与本地清单一致的 main，否则链接到已推送的提交。合并后在更新的 main 上再次同步即可切回主分支。手写备注请放在自动生成的清单区域外。
