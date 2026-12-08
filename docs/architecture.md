# XPU-Pilot 系统技术架构与代码地图 (Architecture & Codebase Map)

本文档反映仓库**当前已实现的真实代码结构、核心抽象、接口清单与扩展点**，供后续开发者与 AI Agent 快速定位模块，避免盲目全仓扫描。产品需求背景请一并参考 [requirements.md](requirements.md)。

---

## 1. 仓库工程目录拓扑

```text
xpu-pilot/
├── AGENTS.md                          # 多 Agent 开发宪章与强制工作流规则
├── CLAUDE.md                          # Claude Code 入口（引用 @AGENTS.md）
├── pyproject.toml                     # Python 包配置（hatchling 构建, uv 管理, CLI 入口 xpu-pilot）
├── scripts/
│   └── doc_tracker.py                 # Plan / Progress / Change 文档脚手架与一致性检查工具
├── docs/                              # 文档系统中心（requirements / architecture / plans / progress / changes）
├── src/xpu_pilot/                     # Python 后端与 CLI 核心源码包
│   ├── core/                          # 工作区路径、Fernet 密钥箱、自动脱敏滚动日志
│   ├── configs/                       # 全局 settings.yaml 管理、模型多 Profile YAML 读写与 docker run 渲染
│   ├── db/                            # SQLAlchemy 2.0 Async + aiosqlite 状态持久化模型与会话
│   ├── ssh/                           # ~/.ssh/config 递归解析器（含 Include, Host *, ProxyJump）
│   ├── executors/                     # 统一执行协议 HostExecutor（LocalExecutor 与 Agentless SSHExecutor）
│   ├── probe/                         # OS/麒麟探测、Docker/推理镜像探测、插件化 XPU 探测（NVIDIA / Ascend）
│   ├── oci/                           # 纯 Python 跨架构 OCI Registry v2 直拉归档器（含本机 docker save 回退）
│   ├── pipelines/                     # 远端镜像缺失回退传输、磁盘预检、docker load 与双端可配清理流水线
│   ├── models_hub/                    # 宿主机权重扫描、ModelScope / HuggingFace 下载与跨机同步流水线
│   ├── tasks/                         # 后台异步长任务状态机、进度广播与优雅取消引擎
│   ├── services/                      # 业务编排容器（AppContext、主机、受管容器、健康探测、SSH 隧道、Playground）
│   ├── api/                           # FastAPI 应用工厂、REST 路由、WebSocket 事件/日志流与前端静态托管
│   ├── cli/                           # Typer + Rich 命令行入口（xpu-pilot ...）
│   └── web_dist/                      # 前端生产构建输出目录（gitignored，由 FastAPI 自动挂载）
├── web/                               # React 19 + TypeScript + Vite 6 + Tailwind CSS v4 前端工程（bun 管理）
│   └── src/
│       ├── api/client.ts              # 后端 REST & WebSocket 强类型客户端与 SSE 解析
│       ├── App.tsx                    # 顶层布局、导航与全局实时任务悬浮栏
│       └── pages/                     # 6 大功能页面（Hosts / Assets / Configs / Instances / Playground / SettingsTasks）
└── tests/                             # pytest 自动化测试套件（含文档系统完整性校验测试）
```

---

## 2. 运行时工作区目录（`WorkspacePaths`）

由 [src/xpu_pilot/core/paths.py](../src/xpu_pilot/core/paths.py) 统一解析（优先级：显式 `--workspace` 参数 > 环境变量 `XPU_PILOT_HOME` > 当前工作目录 `CWD`）：

| 相对路径 | 作用 | Git 追踪 |
| --- | --- | --- |
| `configs/settings.yaml` | 全局配置（资源路径、远端默认上传目录、本地/远端清理开关、代理、Registry/Hub 加密凭证、Web 访问 Token） | 忽略（含本地加密凭证） |
| `configs/models/*.yaml` | 模型三层启动配置（`model_id` → `platforms` → `profiles`），支持手写注释保留与 Web UI 双向同步 | 可纳入版本管理 |
| `resources/images/` | 跨平台镜像归档缓存（命名规范：`<repo>__<tag>__<os>_<arch>.tar.gz`） | 忽略 |
| `resources/models/` | 本机拉取或中转缓存的模型权重目录 | 忽略 |
| `data/xpu_pilot.db` | SQLite 异步状态库 | 忽略 |
| `data/.master.key` | 本地自动生成的 `0600` 权限 Fernet 主密钥 | 忽略 |
| `logs/app.log` | 滚动切分并自动脱敏的系统与操作审计日志 | 忽略 |
| `logs/tasks/<task_id>.log` | 镜像拉取/上传/`docker load`/权重分发流水线独立日志 | 忽略 |
| `logs/containers/*.log` | 容器异常退出或执行 `delete` 前自动归档的运行日志快照 | 忽略 |

---

## 3. 核心模块职责与关键类

### 3.1 基础设施与安全底座（`core/` & `db/` & `ssh/` & `executors/`）
- **`SecretBox`（[core/crypto.py](../src/xpu_pilot/core/crypto.py)）**：基于 `data/.master.key` 对密码、私钥口令、Harbor 密码、HF/ModelScope Token 及 Web Token 进行对称加解密。
- **`SecretRedactor`（[core/logging.py](../src/xpu_pilot/core/logging.py)）**：进程级线程安全脱敏器，结合正则匹配与显式注册敏感词（`get_redactor().register(...)`），过滤所有落盘日志。
- **SQLite ORM 表（[db/models.py](../src/xpu_pilot/db/models.py)）**：
  1. `hosts` (`HostRecord`)：本机（固定 `id="local"`）与 SSH 远程主机连接配置、单机策略覆盖（上传目录、清理开关、模型根目录、`offline_mode`）及最新探测快照 `probe_snapshot_json`。
  2. `image_engine_tags` (`ImageEngineTag`)：按 `(host_id, image_ref)` 持久化用户手工指定的推理引擎分类。
  3. `managed_containers` (`ManagedContainer`)：受管容器实例 UUID、Docker `container_id`、模型/平台/Profile、显卡 ID、端口映射、完整 `docker_run_cmd`、配置快照、`container_status`、`service_status`（`preparing|starting|loading|ready|stopped|error|removed`）及 `archived_log_path`。
  4. `tasks` (`TaskRecord`)：异步流水线任务状态机、百分比进度、速率 `speed_bps`、剩余时间 `eta_seconds` 与日志路径。
- **`HostExecutor`（[executors/base.py](../src/xpu_pilot/executors/base.py)）**：统一异步协议（`run`、`stream`、`disk_free_bytes`、`upload_file_resumable`、`sync_dir_resumable`），由 [LocalExecutor](../src/xpu_pilot/executors/local.py) 和基于 `asyncssh` 的 [SSHExecutor](../src/xpu_pilot/executors/ssh.py)（支持多级 `ProxyJump`、`sudo` 提权、SFTP `.part` 分块断点续传）分别实现。

### 3.2 平台、XPU 与基础镜像探测（`probe/`）
- **[probe/system_prober.py](../src/xpu_pilot/probe/system_prober.py)**：识别通用 Linux、**银河麒麟 / 中标麒麟**（解析 `/etc/os-release`、`/etc/.kyinfo`、`/etc/kylin-release`）、macOS（标注 Docker Linux VM 无 Metal GPU 直通限制）与 Windows（含 WSL 状态），输出标准化 OCI 平台标识（如 `linux/amd64`、`linux/arm64`）、CPU/内存及关键目录可用磁盘空间。
- **[probe/xpu/](../src/xpu_pilot/probe/xpu/)**：插件化算力探测：
  - `NvidiaDetector`（[nvidia.py](../src/xpu_pilot/probe/xpu/nvidia.py)）：解析 `nvidia-smi` 与 `nvidia` Docker Runtime。
  - `AscendDetector`（[ascend.py](../src/xpu_pilot/probe/xpu/ascend.py)）：解析 `npu-smi info`、`/dev/davinci*`、`/usr/local/Ascend/driver` 与 `ascend` Docker Runtime。
- **[probe/docker_prober.py](../src/xpu_pilot/probe/docker_prober.py)**：探测 Docker 守护进程、存量容器端口/显卡占用，以及按优先级规则（`vllm-ascend` 优先于 `vllm`，随后 `sglang`、`mindie`、`llama.cpp`、`xinference`）联合 `ImageEngineTag` 手工标记识别基础推理环境镜像。
- **[probe/telemetry.py](../src/xpu_pilot/probe/telemetry.py)**：三级实时遥测采集器（`collect_fast_telemetry` 采集 GPU/NPU 温度/功耗/利用率与占卡计算进程 PID/用户/显存/时长/命令及容器提示；`collect_medium_telemetry` 采集 CPU/Load/内存/Swap/网络吞吐与 SSH RTT/活跃会话；`collect_slow_telemetry` 区分本地盘与 NFS/BeeGFS 等网络存储并附带单挂载点 3s 超时防卡死隔离）。

### 3.3 多 Profile 配置与命令渲染（`configs/`）
- **[configs/model_schema.py](../src/xpu_pilot/configs/model_schema.py) & [manager.py](../src/xpu_pilot/configs/manager.py)**：使用 Pydantic 校验三层结构，并通过 `ruamel.yaml` 实现保留注释的双向 YAML 读写。
- **[configs/renderer.py](../src/xpu_pilot/configs/renderer.py)**：将目标 Profile + 主机探测快照 + 启动临时覆盖项（卡号/端口）渲染为完整 `docker run -d` 命令，自动展开 NVIDIA `--gpus` 或昇腾 `--runtime=ascend` / 原生 `/dev/davinci*` + 驱动挂载，并注入 `xpu-pilot.managed=true` 等专属 Docker Labels。

### 3.4 跨架构镜像回退、权重分发与任务引擎（`oci/` & `pipelines/` & `models_hub/` & `tasks/`）
- **`OCIPuller`（[oci/puller.py](../src/xpu_pilot/oci/puller.py)）**：零外部二进制强依赖的纯 Python OCI Registry v2 客户端，支持按**目标主机 `os/arch`** 拉取多架构 Manifest 与 Layer Blobs 组装为 `docker load` 标准 `.tar.gz`（支持 Mirror、Basic/Bearer 认证与代理），并在 Registry 不存在时兼容本机同架构 `docker save` 回退导出。
- **`ensure_remote_image`（[pipelines/image_fallback.py](../src/xpu_pilot/pipelines/image_fallback.py)）**：编排「远端已有检测 → 远端 `docker pull`（非 `offline_mode`）→ 失败回退本机 `./resources/images/` 缓存/拉取 → 远端上传目录磁盘空间预检 → SFTP 断点上传 → `docker load -i` → 按主机/全局配置独立清理远端与本机压缩包」。
- **`models_hub/`（[scanner.py](../src/xpu_pilot/models_hub/scanner.py)、[downloader.py](../src/xpu_pilot/models_hub/downloader.py)、[pipeline.py](../src/xpu_pilot/models_hub/pipeline.py)）**：扫描宿主机权重目录、从 ModelScope（内置流式 HTTP 断点下载）与 HuggingFace Hub 拉取权重，以及跨机增量断点同步与容器启动前缺失补齐。
- **`TaskEngine`（[tasks/engine.py](../src/xpu_pilot/tasks/engine.py)）**：协程任务调度、SQLite 状态更新、独立任务日志文件写入、WebSocket 事件广播与 `cancel_event` 优雅中断。

### 3.5 容器生命周期与基础模型服务层（`services/`）
- **`AppContext`（[services/context.py](../src/xpu_pilot/services/context.py)）**：FastAPI 与 CLI 共用的依赖装配中心。
- **`ContainerManager`（[services/container_manager.py](../src/xpu_pilot/services/container_manager.py)）**：启动前端口与显卡冲突预检、异步启动编排、基于 `label=xpu-pilot.managed=true` 的双向状态对账、异常退出与 `delete` 前自动归档容器日志至 `./logs/containers/`、`stop / start / restart / delete` 安全隔离管控与实时日志流。
- **`ReadinessPoller`（[services/readiness_poller.py](../src/xpu_pilot/services/readiness_poller.py)）**：后台轮询受管运行容器 `/health` 与 `/v1/models`，驱动 `starting → loading → ready` 状态流转。
- **`HostMonitorService`（[services/host_monitor.py](../src/xpu_pilot/services/host_monitor.py)）**：基于 WebSocket 订阅引用计数的按需三级主机监控调度器（仅在前端打开/固定详情卡片时运行对应主机的 `fast`/`medium`/`slow` 轮巡协程，退订即刻取消）。
- **`SSHTunnelManager`（[services/tunnel_manager.py](../src/xpu_pilot/services/tunnel_manager.py)）**：基于 `asyncssh.forward_local_port` 建立远端内网容器到本地 `127.0.0.1:<local_port>` 的端口映射。
- **`PlaygroundService`（[services/playground.py](../src/xpu_pilot/services/playground.py)）**：向就绪实例转发流式 Chat Completions 请求（自动复用或临时建立 SSH 通道），计算首字延迟 `TTFT` 与吞吐 `tokens/s`，并生成 `curl` / Python OpenAI SDK 示例代码。

---

## 4. 对外接口清单（API & CLI）

### 4.1 FastAPI 端点概览（`src/xpu_pilot/api/`）
- **健康检查**：`GET /api/health`
- **主机管理（`/api/hosts`）**：`GET ""`、`GET /ssh-config/scan`、`POST /ssh-config/import`、`POST ""`、`POST /{host_id}/probe`、`PATCH /{host_id}/policy`、`DELETE /{host_id}`、`GET /{host_id}/telemetry`、`WS /ws/monitor`
- **镜像与模型资产（`/api/assets`）**：`POST /images/tag`、`GET /images/cache`、`DELETE /images/cache/{filename}`、`GET /models/{host_id}`、`GET /models-cache/local`、`POST /models/download`、`POST /models/sync`
- **模型启动配置（`/api/configs`）**：`GET ""`、`GET /{model_id}`、`POST ""`、`PUT /{model_id}/raw`、`DELETE /{model_id}`、`POST /preview`、`POST /preflight`
- **容器与 SSH 隧道（`/api/containers`）**：`GET ""`、`POST /launch`、`POST /{instance_id}/stop`、`POST /{instance_id}/start`、`POST /{instance_id}/restart`、`DELETE /{instance_id}`、`GET /{instance_id}/logs/export`、`WS /ws/{instance_id}/logs`、`GET /tunnels/all`、`POST /{instance_id}/tunnel`、`DELETE /tunnels/{tunnel_id}`
- **测试台（`/api/playground`）**：`GET /{instance_id}/snippets`、`POST /chat`
- **任务与全局设置（`/api`）**：`GET /tasks`、`GET /tasks/{task_id}`、`GET /tasks/{task_id}/log`、`POST /tasks/{task_id}/cancel`、`WS /ws/events`、`GET /settings`、`PATCH /settings`

### 4.2 CLI 子命令概览（`src/xpu_pilot/cli/app.py`）
- `xpu-pilot serve [--host 127.0.0.1] [--port 7860] [--workspace <dir>]`
- `xpu-pilot host scan-ssh | list | add | probe [host_id]`
- `xpu-pilot image list [--host <id>] | tag-engine <image_ref> <engine> [--host <id>]`
- `xpu-pilot model list [--host <id>]`
- `xpu-pilot config list`
- `xpu-pilot up <model_id> -P <platform> -p <profile> [-H <host>] [--port <port>]`
- `xpu-pilot ps [-H <host>]`
- `xpu-pilot stop | start | restart | rm <instance_id>`
- `xpu-pilot logs <instance_id> [-f] [-n 200]`

---

## 5. 常见扩展指南与已知待演进项

### 5.1 如何扩展新的国产算力卡（Phase 3 方向）
1. 在 `src/xpu_pilot/probe/xpu/` 下新建探测器类（继承 `XPUDetector`），并在 `src/xpu_pilot/probe/xpu/registry.py` 中注册；
2. 在 `src/xpu_pilot/configs/renderer.py` 中补充对应引擎/厂商的容器设备节点、环境变量或 `--runtime` 渲染分支；
3. 在 `tests/test_probers.py` 与 `tests/test_yaml_configs.py` 中补充样本解析与命令渲染单测。

### 5.2 当前实现与需求文档的细微差异（供后续迭代参考）
- **CLI 子命令补齐空间**：后端与 Web UI 已完整支持权重在线下载/跨机同步（`/api/assets/models/download`、`/api/assets/models/sync`）、配置详情查看以及独立 SSH 隧道开启（`/api/containers/{id}/tunnel`），但 CLI 目前仅暴露了 `model list` 与 `config list`，尚未在 CLI 中直接封装 `model pull`、`model sync`、`config show` 与 `tunnel` 子命令。后续如需增强 CLI 自动化能力可按需新增 Plan 补齐。
