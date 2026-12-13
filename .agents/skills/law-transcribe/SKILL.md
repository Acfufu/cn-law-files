---
name: law-transcribe
description: 在本仓库按页转录法学资料、校对 Markdown 或修复 OCR 错误时使用。
---

读取根目录 AGENTS.md 和 CONTRIBUTING.md。按用户指定的版本和页码匹配 CATALOG.md 中的资料，核对 metadata.yaml 和当前进度。

只获取所需原件。对照页面逐段转换或纠错，按规范写入 chapters，更新对应 README 的页码和状态。运行 python3 scripts/check.py，报告修改文件、定位依据、疑点和校验结果。需要提交时使用仓库 PR 模板。
