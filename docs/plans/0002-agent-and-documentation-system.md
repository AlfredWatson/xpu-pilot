# Plan 0002: 多 Agent 开发宪章与 Plan/Progress/Change 文档系统建设

- **Plan ID**: `0002`
- **Slug**: `agent-and-documentation-system`
- **Status**: `Completed`
- **Created At**: `2026-12-08`
- **Updated At**: `2026-12-08`
- **Paired Progress**: [0002-agent-and-documentation-system.md](../progress/0002-agent-and-documentation-system.md)

---

## 1. Goal & Background (目标与背景)

在完成 XPU-Pilot 初始版本（Plan `0001`）开发后，前序对话的实施计划与验收报告仅保存在单个 AI IDE 的会话私有目录中，仓库内缺少供后续不同 AI Agent（Antigravity、Claude Code、Codex、Cursor 等）共享读取的开发规范与持久化研发追踪体系。

本次计划旨在建立一套**跨 Agent 自动生效的开发宪章（`AGENTS.md`）与仓库级文档系统（`docs/`）**，确保后续任何 Agent 对系统进行开发时：
1. **每次进行功能增加/修改的 Plan 后**，都会把 Plan 持久化保存到 `docs/plans/`；
2. **每次实现 Plan 过程中及完成后**，都会把实现进度与验收结果保存到 `docs/progress/`；
3. **每次对系统产生任何修改**，都会把修改记录留存到 `docs/changes/` 与 `docs/changes/CHANGELOG.md`。

---

## 2. Key Design Decisions & Constraints (关键设计决策与约束)

1. **多 Agent 零重复自动挂载**：
   - 根目录提供标准 [AGENTS.md](../../AGENTS.md)（Antigravity、Codex、Cursor、Windsurf、Copilot 等自动发现并常驻加载，体积控制在 `< 10KB`，远低于 24KB 单文件规则上限）；
   - 根目录提供 [CLAUDE.md](../../CLAUDE.md)（通过 `@AGENTS.md` 引用，兼容 Claude Code 且零内容重复）；
   - 提供 `.agents/skills/dev-doc-workflow/SKILL.md` 工作区技能，按需为支持渐进式技能加载的 Agent 提供详细执行步骤。
2. **三支柱（3-Pillar）结构化追踪目录**：
   - `docs/plans/NNNN-<slug>.md`（计划）与 `docs/progress/NNNN-<slug>.md`（进度）使用相同 4 位编号 `NNNN-<slug>` 一一配对，避免在原计划上直接覆盖导致“最初计划了什么 vs 实际实现了什么”混淆，同时在 `docs/README.md` 集中建立总表索引。
   - `docs/changes/CHANGELOG.md`（倒序修改总账）+ `docs/changes/YYYY-MM-DD-NN-<slug>.md`（单次修改详情）覆盖**所有修改**（包括未走大型 Plan 的小型 Bug 修复、重构、配置或工具变更）。
3. **工具化脚手架 + `pytest` 自动化护栏**：
   - 提供纯标准库脚本 `scripts/doc_tracker.py`（`status` / `new-plan` / `new-change` / `check`），自动分配编号、渲染模板并更新索引表；
   - 新增 `tests/test_docs_system.py` 纳入常规 `uv run pytest`，自动校验所有计划、进度、变更文件与索引表的一致性，从机制上防止后续 Agent 遗漏文档更新。

---

## 3. Proposed Changes by Component (分模块变更方案)

### 3.1 Agent 规则与技能层
- **[NEW]** `AGENTS.md`：定义强制三步文档闭环规范、必读文档导航、工具链约定、5 条核心架构不变量与交付前验证清单。
- **[NEW]** `CLAUDE.md`：通过 `@AGENTS.md` 桥接 Claude Code。
- **[NEW]** `.agents/skills/dev-doc-workflow/SKILL.md`：定义 Plan / Progress / Change 操作手册。

### 3.2 文档中心、架构地图与标准模板
- **[MODIFY]** `README.md`：补全项目功能介绍、快速启动、CLI 速查与文档系统入口。
- **[NEW]** `docs/README.md`：文档中心总索引及 `PLANS_TABLE` 计划/进度注册表。
- **[NEW]** `docs/architecture.md`：已实现代码的真实模块地图、SQLite 模型、API/CLI 清单与扩展指南。
- **[NEW]** `docs/templates/`：`plan-template.md`、`progress-template.md`、`change-template.md`。

### 3.3 历史基线回填与本次变更归档
- **[NEW]** `docs/plans/0001-phase1-phase2-core-system.md` & `docs/progress/0001-phase1-phase2-core-system.md`：完整回填前序对话的初始实施计划与实现进度。
- **[NEW]** `docs/plans/0002-agent-and-documentation-system.md` & `docs/progress/0002-agent-and-documentation-system.md`：记录本次文档系统建设的计划与进度。
- **[NEW]** `docs/changes/CHANGELOG.md`、`docs/changes/2026-12-08-01-initial-core-implementation.md`、`docs/changes/2026-12-08-02-agent-and-documentation-system.md`。

### 3.4 自动化追踪脚本与测试护栏
- **[NEW]** `scripts/doc_tracker.py`：实现 `status`、`new-plan`、`new-change`、`check` 四个子命令。
- **[NEW]** `tests/test_docs_system.py`：测试文档完整性检查与 `doc_tracker.py` 脚手架生成逻辑（在 `tmp_path` 沙盒中验证）。

---

## 4. Implementation Batches / Steps (分步实施拆解)

1. **Step 1**：创建 `AGENTS.md`、`CLAUDE.md` 与 `.agents/skills/dev-doc-workflow/SKILL.md`
2. **Step 2**：建立 `README.md`、`docs/README.md`、`docs/architecture.md` 与 `docs/templates/*.md`
3. **Step 3**：回填历史基线 `0001` 与本次 `0002` 的 Plan、Progress 及 `docs/changes/` 修改记录
4. **Step 4**：开发 `scripts/doc_tracker.py` 与 `tests/test_docs_system.py`，执行全量校验

---

## 5. Verification Plan (验证方案)

### 5.1 Automated Tests
```bash
uv run python scripts/doc_tracker.py status
uv run python scripts/doc_tracker.py check
uv run ruff check src tests scripts
uv run pytest -v
```
