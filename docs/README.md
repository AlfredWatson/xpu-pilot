# XPU-Pilot 文档系统中心 (Documentation Hub)

本文档目录是 **XPU-Pilot** 面向开发者与 AI Coding Agents 的持久化知识库与研发追踪中心。所有功能规划（Plan）、实现进度（Progress）以及每次对系统的修改（Changes）均在此目录闭环沉淀。

> **AI Agent 指引**：进行任何规划或代码修改前，请先阅读根目录 [AGENTS.md](../AGENTS.md) 并遵循其中的三步文档闭环规范。

---

## 1. 文档体系结构与职责

```mermaid
flowchart LR
    Req["需求与架构基线<br/>docs/requirements.md<br/>docs/architecture.md"] --> Plan["1. 实施计划归档<br/>docs/plans/NNNN-slug.md"]
    Plan --> Prog["2. 实现进度与验证<br/>docs/progress/NNNN-slug.md"]
    Prog --> Chg["3. 系统修改流水记录<br/>docs/changes/CHANGELOG.md<br/>docs/changes/YYYY-MM-DD-NN-slug.md"]
    DirectFix["小型修复 / 重构 / 配置调整<br/>(无需大型 Plan)"] --> Chg
    Chg -.->|"架构或接口演进时同步更新"| Req
```

| 目录 / 文件 | 用途说明 | 更新时机 |
| --- | --- | --- |
| [requirements.md](requirements.md) | 产品需求规格、业务流程与分期路线图基线 | 需求范围或业务规则变更时更新 |
| [architecture.md](architecture.md) | **真实代码架构地图**（模块职责、数据库表、API 路由、CLI 命令、扩展点与待演进项） | 新增/调整模块、接口、表结构或 CLI 时同步更新 |
| [plans/](plans/) | **功能实施计划归档**（`NNNN-<slug>.md`），记录每次新增/修改功能的设计方案、组件改动与验证方案 | 每次完成功能规划（Plan）后立即保存 |
| [progress/](progress/) | **计划实现进度与验收记录**（`NNNN-<slug>.md`，与 `plans/` 同编号一一对应），追踪批次进度、实现偏差、测试结果与遗留项 | 实现 Plan 过程中及交付验证后更新保存 |
| [changes/CHANGELOG.md](changes/CHANGELOG.md) & [changes/](changes/) | **系统修改总账与单次变更详情**（`YYYY-MM-DD-NN-<slug>.md`），按时间倒序记录每一次对系统的修改 | **每次对系统产生任何修改**（含功能落地、Bug 修复、重构、配置或文档系统调整）后必记 |
| [templates/](templates/) | 标准模板（[plan-template.md](templates/plan-template.md)、[progress-template.md](templates/progress-template.md)、[change-template.md](templates/change-template.md)） | 创建新文档或运行 `scripts/doc_tracker.py` 时自动引用 |

---

## 2. 计划与实现进度总表 (Plans & Progress Registry)

状态枚举：`Draft`（草拟中） | `Approved`（已确认待实施） | `In Progress`（实施中） | `Completed`（已完成验证） | `Superseded`（已替代）

<!-- PLANS_TABLE_START -->
| ID | 标题 | 状态 | 创建日期 | 实施计划 (Plan) | 实现进度 (Progress) |
| --- | --- | --- | --- | --- | --- |
| `0001` | XPU-Pilot 核心系统工程落地（Phase 1 + Phase 2） | `Completed` | 2026-12-08 | [0001-phase1-phase2-core-system.md](plans/0001-phase1-phase2-core-system.md) | [0001-phase1-phase2-core-system.md](progress/0001-phase1-phase2-core-system.md) |
| `0002` | 多 Agent 开发宪章与 Plan/Progress/Change 文档系统建设 | `Completed` | 2026-12-08 | [0002-agent-and-documentation-system.md](plans/0002-agent-and-documentation-system.md) | [0002-agent-and-documentation-system.md](progress/0002-agent-and-documentation-system.md) |
| `0003` | 多主机分级按需资源监控看板与主机列表交互重构 | `Completed` | 2026-12-08 | [0003-multi-host-resource-monitor.md](plans/0003-multi-host-resource-monitor.md) | [0003-multi-host-resource-monitor.md](progress/0003-multi-host-resource-monitor.md) |
<!-- PLANS_TABLE_END -->

---

## 3. 系统修改记录导航 (System Modification Logs)

- **全量倒序修改流水总账**：请查阅 [docs/changes/CHANGELOG.md](changes/CHANGELOG.md)
- **自动化脚手架与一致性校验**：
  ```bash
  # 查看所有 Plan / Progress 状态与最近修改记录
  uv run python scripts/doc_tracker.py status

  # 创建新 Plan 及其配对 Progress 文件并自动注册到上表
  uv run python scripts/doc_tracker.py new-plan <slug> --title "<计划标题>"

  # 记录一次新的系统修改并自动置顶写入 docs/changes/CHANGELOG.md
  uv run python scripts/doc_tracker.py new-change <slug> --type <feat|fix|refactor|docs|test|chore> --title "<修改摘要>" [--plan NNNN]

  # 校验文档索引、配对关系与链接完整性
  uv run python scripts/doc_tracker.py check
  ```
