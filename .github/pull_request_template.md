<!-- 按场景可使用专用子模板：official.md（官方原文）、correction.md（纠错/核对/书目）、tooling.md（脚本/CI/治理）。
     命令行示例：gh pr create --template official.md；网页端可在新建 PR 链接后加 ?template=official.md。 -->

## 摘要与范围

面向未看过前序对话的审查者，一句话说明本 PR 改了什么、为什么改。

- 任务号 / 关联 Issue：（如 `[V001-...]`、`B101`、或 `Closes #123`；阶段性进展勿写 `Closes`）
- 涉及版本 / 路径 / 堆叠关系：（版本编号、书号或目录路径；分批提交注明前序 PR 与剩余范围）
- 来源与依据：（同版官方链接与获取日期，或原件页码/定位）

## 校验与自查

- [ ] 已注明同版与完整性依据（题注日期、制定机关、首末条、表格与附件）
- [ ] 已运行 `python3 scripts/check.py --index`，并暂存受影响的映射、导航、目录和进度
- [ ] 已运行 `python3 scripts/check.py` 与 `git diff --cached --check`
- [ ] 涉及 `scripts/` 改动时已运行 `python3 -m unittest discover -s scripts`
- [ ] 新增资料已核实来源与公有领域/分发授权，或本次未新增资料
- [ ] 本批已完成并直接以 Ready 提交（未完成时保留 Draft 并写明剩余事项）

## 合并方式预期

<!-- 不适用可删本节。详情见 CONTRIBUTING.md#官方原文自动合并 -->

- 自动合并：面向 `main` 的非草稿纯官方原文新增或合规替换（来源白名单、身份与日期依据不变、题注日期唯一、纯文本 DOCX 比对通过）
- 人工合并：改动日期依据、新增字段、复杂排版/附件、书目映射、纠错、工具脚本或治理改动（简述原因）
