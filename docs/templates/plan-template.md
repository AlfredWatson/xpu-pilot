# Plan {{PLAN_ID}}: {{TITLE}}

- **Plan ID**: `{{PLAN_ID}}`
- **Slug**: `{{SLUG}}`
- **Status**: `Draft` <!-- Draft | Approved | In Progress | Completed | Superseded -->
- **Created At**: `{{DATE}}`
- **Updated At**: `{{DATE}}`
- **Paired Progress**: [{{PLAN_ID}}-{{SLUG}}.md](../progress/{{PLAN_ID}}-{{SLUG}}.md)

---

## 1. Goal & Background (目标与背景)

简要说明本次新增或修改功能要解决的问题、业务背景以及预期达成的效果。

## 2. Key Design Decisions & Constraints (关键设计决策与约束)

记录重要的架构选型、兼容性要求、安全/性能边界或需要用户确认的事项。

## 3. Proposed Changes by Component (分模块变更方案)

### 3.1 [Component / Module Name]
- **[NEW / MODIFY / DELETE]** `path/to/file.py`：具体改动设计与核心接口说明。

## 4. Implementation Batches / Steps (分步实施拆解)

1. **Step 1**：...
2. **Step 2**：...
3. **Step 3**：...

## 5. Verification Plan (验证方案)

### 5.1 Automated Tests
```bash
uv run ruff check src tests scripts
uv run pytest -v
uv run python scripts/doc_tracker.py check
```

### 5.2 Manual / End-to-End Verification
- 描述手工验证步骤或预期行为。
