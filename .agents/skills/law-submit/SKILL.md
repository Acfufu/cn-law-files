---
name: law-submit
description: 为已认领的法律资料发布或维护 Stacked PR 并回填看板。
---

按 CONTRIBUTING.md 检查分支依赖、授权和差异。新批次运行 scripts/stack.py，已有批次更新原分支。前序合并后核对 base 和重复提交，对以 main 为目标的官网原文执行 python3 scripts/automerge.py <PR编号>。全部目标合入后将卡片标为已完成，无需等待人工审核。
