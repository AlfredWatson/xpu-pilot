# XPU-Pilot 系统修改记录总账 (System Modification Changelog)

本文件按**时间倒序（最新修改置顶）**记录每一次对 XPU-Pilot 系统的修改（包括功能新增、Bug 修复、代码重构、配置/数据库变更以及构建/文档工程调整）。

> **规范要求**：任何开发者或 AI Agent 对仓库完成修改后，必须使用 `uv run python scripts/doc_tracker.py new-change ...`（或参照 [change-template.md](../templates/change-template.md) 手动创建 `docs/changes/YYYY-MM-DD-NN-<slug>.md`）并在下表顶部追加记录。

<!-- CHANGELOG_TABLE_START -->
| Change ID | 日期 | 类型 | 关联 Plan | 修改摘要 | 详情记录 |
| --- | --- | --- | --- | --- | --- |
| `2026-12-08-06` | 2026-12-08 | `feat` | [`0003`](../plans/0003-multi-host-resource-monitor.md) | 新增多主机三级按需资源监控看板并重构主机列表与可固定详情卡片 | [2026-12-08-06-multi-host-resource-monitor.md](2026-12-08-06-multi-host-resource-monitor.md) |
| `2026-12-08-05` | 2026-12-08 | `fix` | - | 修复 WebSocket 长连接阻塞导致 Ctrl+C 退出卡死的问题 | [2026-12-08-05-ws-graceful-shutdown.md](2026-12-08-05-ws-graceful-shutdown.md) |
| `2026-12-08-04` | 2026-12-08 | `feat` | - | 新增 Qwen3.8-27B-FP8、Qwen3-Embedding-8B、Qwen3-Reranker-0.6B (CUDA vLLM) 模型配置 | [2026-12-08-04-qwen3-luchentech04-configs.md](2026-12-08-04-qwen3-luchentech04-configs.md) |
| `2026-12-08-03` | 2026-12-08 | `feat` | - | 新增 Qwen/Qwen-Image-2.1 (vLLM-Omni Ascend 910B) 模型配置并支持 org/model 嵌套权重扫描 | [2026-12-08-03-qwen-image-2-1-config-and-scanner.md](2026-12-08-03-qwen-image-2-1-config-and-scanner.md) |
| `2026-12-08-02` | 2026-12-08 | `docs` | [`0002`](../plans/0002-agent-and-documentation-system.md) | 建立多 Agent 开发宪章（`AGENTS.md`）与 Plan/Progress/Change 文档追踪系统及自动化校验护栏 | [2026-12-08-02-agent-and-documentation-system.md](2026-12-08-02-agent-and-documentation-system.md) |
| `2026-12-08-01` | 2026-12-08 | `feat` | [`0001`](../plans/0001-phase1-phase2-core-system.md) | 完成 XPU-Pilot 核心系统首批工程实现（后端、CLI、Web 控制台与测试套件） | [2026-12-08-01-initial-core-implementation.md](2026-12-08-01-initial-core-implementation.md) |
<!-- CHANGELOG_TABLE_END -->
