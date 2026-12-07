# Change 2026-12-08-02: 建立多 Agent 开发宪章与 Plan/Progress/Change 文档追踪系统

- **Change ID**: `2026-12-08-02`
- **Date**: `2026-12-08`
- **Type**: `docs`
- **Related Plan / Progress**: [Plan 0002](../plans/0002-agent-and-documentation-system.md) / [Progress 0002](../progress/0002-agent-and-documentation-system.md)

---

## 1. Summary & Motivation (修改摘要与原因)

为方便后续不同 AI Agent（Antigravity、Claude Code、Codex、Cursor 等）持续协作开发 XPU-Pilot，新增根目录 `AGENTS.md` / `CLAUDE.md`、工作区技能 `.agents/skills/dev-doc-workflow/`、完整仓库级文档体系 `docs/`、文档脚手架工具 `scripts/doc_tracker.py` 以及 `pytest` 文档完整性自动化测试，确保每次功能规划（Plan）、实现进度（Progress）与每次系统修改（Changes）均规范落盘可追溯。

## 2. Concrete Modifications (具体修改内容)

- **多 Agent 规范入口**：新增 [AGENTS.md](../../AGENTS.md)（定义强制三步文档闭环、必读文档导航、工具链约定与 5 大架构不变量）、[CLAUDE.md](../../CLAUDE.md) 以及 [.agents/skills/dev-doc-workflow/SKILL.md](../../.agents/skills/dev-doc-workflow/SKILL.md)。
- **文档系统与真实代码地图**：完善根目录 [README.md](../../README.md)，新建 [docs/README.md](../README.md)（含 Plan/Progress 总表）、[docs/architecture.md](../architecture.md)（真实模块地图、API/CLI 清单与待演进项）及 `docs/templates/` 三套标准模板。
- **历史基线回填与变更总账**：回填前序对话的 `0001` 计划、实现进度与 `2026-12-08-01` 修改记录，归档本次 `0002` 计划、进度与 `2026-12-08-02` 修改记录，并建立倒序修改流水总账 [docs/changes/CHANGELOG.md](CHANGELOG.md)。
- **自动化脚手架与测试护栏**：新增 [scripts/doc_tracker.py](../../scripts/doc_tracker.py)（支持 `status`、`new-plan`、`new-change`、`check`）与 [tests/test_docs_system.py](../../tests/test_docs_system.py)。

## 3. Affected Files (涉及文件清单)

- `AGENTS.md`, `CLAUDE.md`, `.agents/skills/dev-doc-workflow/SKILL.md` — 多 Agent 自动加载规则与工作流技能
- `README.md`, `docs/README.md`, `docs/architecture.md`, `docs/templates/*.md` — 项目说明、文档总索引、架构地图与模板
- `docs/plans/0001-*.md`, `docs/plans/0002-*.md`, `docs/progress/0001-*.md`, `docs/progress/0002-*.md` — 历史与本次计划及进度归档
- `docs/changes/CHANGELOG.md`, `docs/changes/2026-12-08-01-*.md`, `docs/changes/2026-12-08-02-*.md` — 系统修改总账与详情记录
- `scripts/doc_tracker.py`, `tests/test_docs_system.py` — 文档脚手架脚本与自动化一致性校验单测

## 4. Compatibility & Migration Notes (兼容性与迁移说明)

- 完全向后兼容，不改变任何运行时业务逻辑、配置文件结构或数据库 Schema。

## 5. Verification (验证记录)

- `uv run python scripts/doc_tracker.py check`：通过
- `uv run ruff check src tests scripts`：通过（0 错误）
- `uv run pytest -v`：全部测试通过
