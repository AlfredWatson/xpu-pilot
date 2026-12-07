# Change {{CHANGE_ID}}: {{TITLE}}

- **Change ID**: `{{CHANGE_ID}}`
- **Date**: `{{DATE}}`
- **Type**: `{{TYPE}}` <!-- feat | fix | refactor | docs | test | chore -->
- **Related Plan / Progress**: {{PLAN_LINK}}

---

## 1. Summary & Motivation (修改摘要与原因)

说明本次对系统进行了什么修改，以及为什么要做此修改。

## 2. Concrete Modifications (具体修改内容)

- **模块 / 功能点 1**：...
- **模块 / 功能点 2**：...

## 3. Affected Files (涉及文件清单)

- `path/to/file1` — 变更简述
- `path/to/file2` — 变更简述

## 4. Compatibility & Migration Notes (兼容性与迁移说明)

说明是否涉及配置文件格式、SQLite 表结构、API/CLI 参数或运行时目录变化（无破坏性变更请注明“完全向后兼容，无需迁移”）。

## 5. Verification (验证记录)

- `uv run ruff check src tests scripts`：...
- `uv run pytest -v`：...
- `uv run python scripts/doc_tracker.py check`：...
