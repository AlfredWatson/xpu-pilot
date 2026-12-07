# Plan 0001: XPU-Pilot 核心系统工程落地（Phase 1 + Phase 2）

- **Plan ID**: `0001`
- **Slug**: `phase1-phase2-core-system`
- **Status**: `Completed`
- **Created At**: `2026-12-08`
- **Updated At**: `2026-12-08`
- **Paired Progress**: [0001-phase1-phase2-core-system.md](../progress/0001-phase1-phase2-core-system.md)

---

## 1. Goal & Background (目标与背景)

基于已确认的需求规格文档 [requirements.md](../requirements.md) 与仓库 `uv` + `git` 初始化环境，将 `xpu-pilot` 从空白脚手架构建为生产可用的 **跨平台模型容器部署与基础服务管控客户端（本地 Web 控制台 + CLI 双模式）**。

本实施计划覆盖 **Phase 1 + Phase 2 全部核心能力**，按工程底层依赖拆分为 **5 个有序实施批次（Batches）**：
1. **Batch 1**：工程包结构改造、配置/加密/SQLite 存储核心、脱敏日志系统、`~/.ssh/config` 解析器与统一执行器（本地 & Agentless SSH/SFTP 断点续传）。
2. **Batch 2**：多平台（Linux / 银河麒麟·中标麒麟 / macOS / Windows）、异构算力（NVIDIA GPU & 华为昇腾 Ascend NPU）与基础推理镜像探测分类器 + YAML 多 Profile 启动配置引擎（支持注释保留双向编辑与显卡挂载参数自动展开）。
3. **Batch 3**：异步长任务引擎、纯 Python 跨架构 OCI Registry 直拉归档器（兼容本机 Docker `save` 回退）与远端镜像回退传输/`docker load`/可配清理流水线 + ModelScope/HuggingFace 权重拉取与增量断点同步流水线。
4. **Batch 4**：容器启动前置冲突预检、Docker Label 注入与双向状态对账、`stop/start/restart/delete` 生命周期管控、容器日志流与删除/异常前自动归档、`/health` 服务就绪轮询、一键 SSH 本地端口转发（Tunnel）、Playground 流式测速代理、FastAPI 接口层与完整 `xpu-pilot` CLI。
5. **Batch 5**：`React + TypeScript + Vite + Tailwind CSS` 可视化 Web 控制台（6 大功能视图、双模式 YAML 编辑器、实时任务进度中心与流式日志抽屉），构建产物内嵌至 FastAPI 静态托管及端到端验证。

---

## 2. Key Design Decisions & Constraints (关键设计决策与约束)

1. **Python 版本兼容下限**：将 `pyproject.toml` 的 `requires-python` 从 `>=3.14` 放宽为 `">=3.11"`（保留本机 `.python-version` 为 `3.14`），以便客户端未来可直接部署到企业 Linux 或银河麒麟服务器（常见 Python 3.11/3.12 环境）。
2. **跨架构镜像拉取“零外部二进制强依赖”设计**：内置基于 `httpx` 流式传输的 **纯 Python OCI Registry v2 跨架构直拉归档器**（直接按远端 `os/arch` 下载 Manifest 与 Layer Blobs 并封装为 `docker load` 标准 `.tar.gz`，支持字节级进度条、代理与私有 Harbor 认证），同时保留本地同架构 `docker save` 回退以兼容本地未推送的自建镜像。
3. **ModelScope / HuggingFace 下载器高版本 Python 兼容**：复用官方纯 Python `huggingface-hub`，并内置 **ModelScope Hub HTTP API 流式下载器**（支持断点续传、细粒度进度回调与任务中途取消），避免重型科学计算依赖树阻塞安装。
4. **前后端一体化单进程托管**：前端源码位于 `web/`，生产构建输出至 `src/xpu_pilot/web_dist/`，执行 `xpu-pilot serve` 时由单进程 FastAPI 同时托管 REST API、WebSocket 与 SPA 界面。

---

## 3. Proposed Changes by Component (分模块变更方案)

### 3.1 工程脚手架、存储加密与脱敏日志（Batch 1A）
- **[MODIFY]** `pyproject.toml`：切换为 `hatchling` 构建后端，暴露 `[project.scripts] xpu-pilot = "xpu_pilot.cli.app:main"`，声明核心异步与 Web/CLI 依赖。
- **[MODIFY]** `.gitignore`：忽略运行时目录（`resources/`、`data/`、`logs/`、`configs/settings.yaml`）与前端构建产物（`web/node_modules/`、`src/xpu_pilot/web_dist/`）。
- **[DELETE]** `main.py`：移除 `uv init` 占位脚本。
- **[NEW]** `src/xpu_pilot/core/paths.py`、`crypto.py`、`logging.py`：实现 `WorkspacePaths` 目录解析、`SecretBox`（`0600` Fernet 主密钥）以及 `SecretRedactor` 滚动脱敏日志。
- **[NEW]** `src/xpu_pilot/configs/global_settings.py`：管理 `./configs/settings.yaml`。
- **[NEW]** `src/xpu_pilot/db/models.py`、`session.py`：SQLite 异步 ORM（`HostRecord`、`ImageEngineTag`、`ManagedContainer`、`TaskRecord`）。

### 3.2 `~/.ssh/config` 解析器与统一执行层（Batch 1B）
- **[NEW]** `src/xpu_pilot/ssh/config_parser.py`：递归展开 `Include`、合并 `Host *` 默认项、提取 `ProxyJump` 与密钥配置。
- **[NEW]** `src/xpu_pilot/executors/base.py`、`local.py`、`ssh.py`：定义 `HostExecutor` 协议；`SSHExecutor` 基于 `asyncssh` 支持跳板机隧道、`sudo` 包装以及 `.part` 偏移续传与目录增量同步。

### 3.3 多平台、异构 XPU 与基础推理镜像探测引擎（Batch 2A）
- **[NEW]** `src/xpu_pilot/probe/schemas.py`、`system_prober.py`：识别通用 Linux、银河麒麟/中标麒麟（`/etc/.kyinfo`、`/etc/kylin-release`）、macOS、Windows 及 OCI 容器目标架构。
- **[NEW]** `src/xpu_pilot/probe/xpu/`（`base.py`、`nvidia.py`、`ascend.py`、`registry.py`）：插件化探测 NVIDIA GPU 与华为昇腾 Ascend NPU。
- **[NEW]** `src/xpu_pilot/probe/docker_prober.py`：探测 Docker 状态、存量容器占用及推理基础镜像优先级分类（`vllm-ascend` 优先于 `vllm`）+ 手工打标合并。

### 3.4 结构化 YAML 多 Profile 启动配置与命令渲染（Batch 2B）
- **[NEW]** `src/xpu_pilot/configs/model_schema.py`、`manager.py`、`renderer.py`：基于 Pydantic + `ruamel.yaml` 实现保留注释的双向 YAML 配置管理，并自动将逻辑卡号渲染为 NVIDIA `--gpus` 或昇腾 `--runtime=ascend` / `/dev/davinci*` + 驱动挂载及 `xpu-pilot.*` Labels。

### 3.5 跨架构 OCI 镜像回退、权重分发与异步任务引擎（Batch 3）
- **[NEW]** `src/xpu_pilot/tasks/engine.py`：后台异步任务调度、进度广播与优雅取消。
- **[NEW]** `src/xpu_pilot/oci/puller.py`、`src/xpu_pilot/pipelines/image_fallback.py`：纯 Python OCI v2 跨架构直拉归档器与「远端直拉 → 失败回退本机异构缓存拉取 → 磁盘预检 → SFTP 断点上传 → `docker load` → 双端独立清理」状态机。
- **[NEW]** `src/xpu_pilot/models_hub/scanner.py`、`downloader.py`、`pipeline.py`：权重目录扫描、ModelScope / HuggingFace 下载与跨机同步补齐。

### 3.6 容器生命周期、服务探测、API 与 CLI（Batch 4）
- **[NEW]** `src/xpu_pilot/services/`（`context.py`、`host_service.py`、`container_manager.py`、`readiness_poller.py`、`tunnel_manager.py`、`playground.py`）：冲突预检、Label 对账、删除/异常前自动日志归档、`/health` 轮询、SSH 本地端口转发与流式测速 Playground。
- **[NEW]** `src/xpu_pilot/api/`（`app.py` 及 6 个路由模块）与 `src/xpu_pilot/cli/app.py`。

### 3.7 React + TypeScript + Tailwind Web 控制台（Batch 5）
- **[NEW]** `web/`：Vite + React 19 + TypeScript + Tailwind CSS v4 单页控制台（6 大功能页与全局任务栏），构建输出至 `src/xpu_pilot/web_dist/`。

---

## 4. Implementation Batches / Steps (分步实施拆解)

1. **Step 1**：搭建工程脚手架、存储加密与脱敏日志核心（Batch 1A）
2. **Step 2**：实现 `~/.ssh/config` 解析与统一本地/SSH 执行器（Batch 1B）
3. **Step 3**：实现多平台（含麒麟）与异构 XPU/推理镜像探测引擎（Batch 2A）
4. **Step 4**：实现 YAML 多 Profile 配置管理与 Docker 命令渲染器（Batch 2B）
5. **Step 5**：实现跨架构 OCI 镜像回退流水线与模型权重分发流水线（Batch 3）
6. **Step 6**：实现容器生命周期、服务探测、SSH 隧道、FastAPI 与 CLI（Batch 4）
7. **Step 7**：构建 React Web 控制台并完成全量自动化测试与构建验证（Batch 5）

---

## 5. Verification Plan (验证方案)

### 5.1 Automated Tests
- `tests/test_ssh_and_crypto.py`：验证 `WorkspacePaths`、`SecretBox`、日志脱敏与 `~/.ssh/config`（含 `Include` / `ProxyJump`）解析。
- `tests/test_yaml_configs.py`：验证 `ruamel.yaml` 双向编辑保留注释，以及 NVIDIA / 昇腾双模式 `docker run` 渲染。
- `tests/test_probers.py`：基于 Mock 执行器测试银河麒麟 + 昇腾 910B、Linux + NVIDIA GPU 探测与推理镜像优先级分类。
- `tests/test_oci_and_fallback.py`：基于 `respx` 模拟多架构 OCI Registry 直拉、远端缺失回退上传 `load` 与清理策略、ModelScope 断点续传。
- `tests/test_container_lifecycle_and_api.py`：验证容器对账、删除前自动归档日志、FastAPI 路由与 CLI。

```bash
uv run ruff check src tests
uv run pytest -v
bun run --cwd web build
```

### 5.2 Manual / End-to-End Verification
- 执行 `uv run xpu-pilot host probe local`、`uv run xpu-pilot host scan-ssh` 与 `uv run xpu-pilot serve --port 7860` 验证本地探测与 Web 控制台联调。
