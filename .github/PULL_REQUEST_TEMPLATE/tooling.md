## 目标与背景

面向未看过前序对话的审查者，说明解决的问题、改动边界及验收标准（勿遗留私聊临时方案代号）。

- 关联 Issue / 讨论：（完整解决时写 `Closes #<编号>`；分阶段交付仅引用编号，不写 `Closes`）
- 改动范围：（涉及的 `scripts/`、`.github/`、`AGENTS.md`、`.agents/`、`CONTRIBUTING.md` 或 `registry/` 文件）

## 关键设计与安全核查

- 依赖与兼容：（确认仅使用 Python 3.10+ stdlib，未引入外部包依赖；说明对现有 CLI 参数与输出格式的兼容性）
- 安全边界：（涉及 GitHub Actions 时说明是否保持 `ref: main` 只读数据边界、绝不执行 Fork PR 代码、绝不将不可信标题/正文插值进 shell）
- **对在途与堆叠 PR 的影响评估**：（改动 `scripts/check.py`、`automerge.py`、`versions.py`、`.github/workflows/`、`AGENTS.md`、`.agents/` 或 `registry/` 时必填：说明是否会与当前开放/堆叠 PR 冲突及过渡安排）

## 校验与回归

```sh
python3 scripts/check.py
python3 -m unittest discover -s scripts
git diff --cached --check
```

- [ ] 上述命令全部通过，并附新增/修改单测的覆盖场景说明
- [ ] 相关文档与 Skill（`CONTRIBUTING.md`、`AGENTS.md`、`.agents/skills/`）已同步更新，无口径漂移
- [ ] 本类改动不走自动合并，已以 Ready 提交等待维护者审核
