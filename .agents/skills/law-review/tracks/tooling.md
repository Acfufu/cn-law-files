# 轨道 4：工具脚本与治理审查清单

适用范围：修改 `scripts/`、`.github/`、`AGENTS.md`、`CONTRIBUTING.md`、`.agents/` 或 `docs/` 的 PR。

## 必查项

1. **零外部依赖与确定性**
   - 脚本仅使用 Python 3.10+ 标准库与仓库既定命令行工具（`git`、`gh`），未引入第三方 pip 包；
   - 索引、校验、比对与单测逻辑在离线环境可确定性复现，不依赖未声明的本机状态或临时目录。
2. **GitHub Actions 与 Fork 信任边界**
   - 新增或改动的、拥有写权限（`contents: write`、`pull-requests: write`、`issues: write`）且由 `workflow_run`、`schedule`、`workflow_dispatch` 触发的工作流，必须检出可信 `ref: main` 且设 `persist-credentials: false`；既有 `official-merge.yml` 尚缺 `persist-credentials: false`，记为已知待补债（#92 已于 2026-12-22 合入 main，该债未随之消除，仍留待后续变更补齐），审查时单列该既有债，不阻断无关改动；
   - 待审 PR 的标题、正文、分支名与文件一律通过 `gh api` / `git show` 或 `$GITHUB_EVENT_PATH` 在 Python 中按纯数据解析，绝不检出执行 PR 分支代码，绝不将不可信字符串直接拼进 shell 命令；
   - 写评论或打标逻辑须幂等、增量（additive-only），避免重复刷屏或误删人工标签。
3. **回归测试与边界覆盖**
   - 运行 `python3 -m unittest discover -s scripts` 全部通过；
   - 新增或改动逻辑具备离线单元测试，覆盖正常路径、非法输入/异常形态与边界条件（如分页超过 100 文件、非 `main` 堆叠分支、损坏压缩包等）。
4. **仓内口径同步**
   - CLI 参数、JSON 输出字段、标签规则、PR 模板、`AGENTS.md`、`CONTRIBUTING.md` 与 `.agents/skills/` 之间无互相矛盾；
   - 改动 `AGENTS.md` 时保持 README 提示词入口稳定，避免重复堆砌已在 `CONTRIBUTING.md` 维护的细则。
5. **高影响基建必查**（命中 `.github/workflows/`、`scripts/check.py`、`scripts/automerge.py`、`scripts/versions.py`、`scripts/label.py`、`scripts/prereview.py`、`AGENTS.md`、`.agents/`、`registry/` 时必填）
   - 核查对开放与堆叠 PR 的兼容性：是否会导致在途合法 PR 批量变红、破坏 `official-merge.yml` 自动合并通道或引发大规模合并冲突；
   - 若涉及校验口径收紧，核实“先修存量数据还是先紧校验”的合并顺序，并在审查结论中写明过渡影响。
