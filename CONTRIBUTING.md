# 贡献指南

每个 Issue 写明资料路径、版本、物理页码和任务类型。认领前检查重叠范围。每个 PR 聚焦同一资料的连续页码或一组相关纠错。

## 转录格式

在资料的 chapters 目录下按阅读顺序创建 `001-标题.md`。沿用已有编号，跨页章节在换页处插入标记。PDF 从第 1 个物理页开始计数，另有印刷页码时一并注明。无固定页码的文档用标题和段落定位。

```markdown
# 原文标题

<!-- 页码：PDF 3，印刷页 1 -->

原文段落
```

Word 可用 `<!-- 定位：第二章 第三段 -->`。表格优先用 Markdown，合并单元格可用 HTML 表格。保留脚注与正文的对应关系。

把资料 README 的“尚未转换”替换为进度表。逐项记录章节链接、页码、状态和疑点。未覆盖范围保持未转换。转换后由人工对照原件确认，再由另一位贡献者独立复核。

| 章节 | 范围 | 状态 | 疑点 |
| --- | --- | --- | --- |
| [标题](chapters/001-标题.md) | PDF 1–3 | 机器转换 | 第 2 页末字待核 |

状态依次为未转换、机器转换、人工校对、复核完成。修改已复核的文字后，重新标明受影响部分的校对状态。

## 新增原件

确认有权分享，核实来源、版本、授权范围和个人信息。公开发布前逐项确认原件和转录的分发许可。不要为整个资料库推定统一授权。

在 `books/系列/分组/书名/` 下创建 original.pdf 或保留其他原始扩展名，另建 README.md、metadata.yaml 和 chapters/.gitkeep。不同版本分目录存放。原件由 .gitattributes 配置 Git LFS。metadata.yaml 沿用现有样例，每行一个键，值用 JSON 双引号字符串，填写 title、source、version、rights、sha256。用 `sha256sum` 计算原件摘要。先暂存原件，再执行 `python3 scripts/check.py --index` 更新馆藏目录。

## 提交

使用 Python 3.10 或更新版本。运行 `python3 scripts/check.py` 校验元数据、Git 暂存区中的 LFS 指针、本地已下载原件和章节格式。文字准确性需要对照原件检查。

```bash
git add -- "$book/chapters" "$book/README.md"
git diff --cached --check
git diff --cached
git commit -m '转录公司法及司法解释全书增补文件第 1 页'
git push -u origin HEAD
gh pr create --web
```

上例沿用首页的 book 变量和工作分支。新增资料时另行暂存元数据、原件和 CATALOG.md。PR 中关联 Issue，注明转换工具、校对人、页码和存疑位置。

仓库附带 [GitHub Actions 校验配置示例](scripts/check.yml.example)。有工作流写入权限的维护者可将其移至 `.github/workflows/check.yml` 启用推送及 PR 校验。
