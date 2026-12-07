# Progress {{PLAN_ID}}: {{TITLE}}

- **Plan ID**: `{{PLAN_ID}}`
- **Paired Plan**: [{{PLAN_ID}}-{{SLUG}}.md](../plans/{{PLAN_ID}}-{{SLUG}}.md)
- **Status**: `Draft` <!-- Draft | Approved | In Progress | Completed | Superseded -->
- **Started At**: `{{DATE}}`
- **Updated At**: `{{DATE}}`
- **Related Changes**: <!-- e.g. [YYYY-MM-DD-NN-slug.md](../changes/YYYY-MM-DD-NN-slug.md) -->

---

## 1. Execution Checklist (实施进度清单)

- [ ] **Step 1**: 待填写具体实施步骤与完成状态
- [ ] **Step 2**: ...
- [ ] **Step 3**: 自动化测试、文档同步与变更日志记录

## 2. Delivered Artifacts & Modified Files (实际交付文件)

- 新增文件：
  - ...
- 修改文件：
  - ...

## 3. Deviations & Implementation Notes (与原计划的偏差及实现说明)

记录编码过程中相对于原 Plan 的细节调整、技术折中或新发现的边界条件（若无偏差请注明“严格按原计划执行，无架构偏差”）。

## 4. Verification Results (验证结果)

| 检查项 | 执行命令 | 结果 |
| --- | --- | --- |
| Python 静态检查 | `uv run ruff check src tests scripts` | 待执行 |
| 自动化单元测试 | `uv run pytest -v` | 待执行 |
| 文档一致性检查 | `uv run python scripts/doc_tracker.py check` | 待执行 |
| 前端构建校验（如涉及） | `bun run --cwd web build` | 待执行 / 不涉及 |

## 5. Follow-ups & Known Limitations (后续待办与已知限制)

- 列出本次范围外留待后续迭代的事项（若无则写“无”）。
