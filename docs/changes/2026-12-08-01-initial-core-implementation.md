# Change 2026-12-08-01: 完成 XPU-Pilot 核心系统首批工程实现（后端、CLI、Web 控制台与测试套件）

- **Change ID**: `2026-12-08-01`
- **Date**: `2026-12-08`
- **Type**: `feat`
- **Related Plan / Progress**: [Plan 0001](../plans/0001-phase1-phase2-core-system.md) / [Progress 0001](../progress/0001-phase1-phase2-core-system.md)

---

## 1. Summary & Motivation (修改摘要与原因)

依据需求规格文档 [docs/requirements.md](../requirements.md) 与 [Plan 0001](../plans/0001-phase1-phase2-core-system.md)，从初始化脚手架完整构建 XPU-Pilot Phase 1 + Phase 2 核心功能（对应 Git 提交 `eaf3b79` 与 `8eac798`），提供本地与 Agentless SSH 远端主机上的异构算力模型容器部署与服务管理能力。

## 2. Concrete Modifications (具体修改内容)

- **工程底座与安全存储**：配置 `hatchling` 包结构与 `xpu-pilot` CLI 脚本入口；实现工作区路径管理、`SecretBox` Fernet 密钥加密、脱敏滚动日志、全局 `settings.yaml` 管理与 SQLite 4 张异步状态表。
- **Agentless SSH 与统一执行层**：实现 `~/.ssh/config`（含 `Include` 与 `ProxyJump`）解析器，以及统一的 `LocalExecutor` / `SSHExecutor`（含 `.part` 断点续传与目录增量同步）。
- **多平台与异构算力/镜像探测**：实现 Linux、银河麒麟/中标麒麟、macOS、Windows 系统探测，插件化 NVIDIA GPU / 华为昇腾 Ascend NPU 探测，以及基础推理镜像自动归类与手工标记。
- **多 Profile YAML 配置与设备命令渲染**：基于 `ruamel.yaml` 实现注释保留的双向 YAML 读写，支持 NVIDIA `--gpus` 与昇腾双模式设备挂载渲染及 `xpu-pilot.*` Docker Labels 注入。
- **跨架构镜像回退与权重分发**：实现纯 Python OCI Registry v2 跨架构直拉归档器、远端镜像缺失回退传输/`docker load`/双端可配清理流水线，以及 ModelScope / HuggingFace 权重扫描、下载与跨机同步。
- **容器管控、基础服务层、FastAPI、CLI 与 Web UI**：实现启动前冲突预检、Label 对账、异常退出与删除前自动归档容器日志、`/health` 就绪探测、SSH 本地端口隧道、流式测速 Playground、FastAPI 接口、Typer CLI 以及 React 19 + Tailwind v4 Web 控制台（6 大视图）。

## 3. Affected Files (涉及文件清单)

- `pyproject.toml`, `uv.lock`, `.gitignore` — 工程依赖、构建配置与忽略规则（移除占位 `main.py`）
- `src/xpu_pilot/**` — 全部后端核心模块、FastAPI 路由与 CLI 实现
- `web/**` — React + TypeScript + Vite + Tailwind CSS 前端源码与 `bun.lock`
- `tests/test_*.py` — 5 个测试模块共 14 项自动化测试

## 4. Compatibility & Migration Notes (兼容性与迁移说明)

- 初始基线版本（`v0.1.0`），Python 最低兼容版本设定为 `>=3.11`。首次启动自动在工作区初始化 `configs/`、`resources/`、`data/`、`logs/` 目录及 SQLite 表结构。

## 5. Verification (验证记录)

- `uv run ruff check src tests`：通过（0 错误）
- `uv run pytest -v`：14/14 全部通过
- `bun run --cwd web build`：通过，静态产物输出至 `src/xpu_pilot/web_dist/`
