# XPU-Pilot

**XPU-Pilot** 是一款面向多平台与异构算力（NVIDIA GPU / 华为昇腾 Ascend NPU / CPU）的 **Docker 模型容器部署与基础推理服务管控客户端**（本地 Web 控制台 + CLI 双模式）。

它支持在本机及多台 **Agentless 远程 SSH 服务器**（涵盖通用 Linux、银河麒麟/中标麒麟、macOS、Windows）上自动探测平台与算力环境、管理同一模型的多套 YAML 启动 Profile、执行跨架构镜像与模型权重离线回退分发，以及统一管控 `vLLM`、`vLLM-Ascend`、`SGLang`、`MindIE` 等推理容器的全生命周期。

---

## 核心特性

- **多平台与异构算力自动探测**：自动识别 Linux / 银河麒麟·中标麒麟（`/etc/.kyinfo`）/ macOS / Windows、CPU 架构（映射标准 OCI `linux/amd64` / `linux/arm64`）、NVIDIA GPU（`nvidia-smi`）与华为昇腾 Ascend NPU（`npu-smi`），以及基础推理镜像自动归类与手工标记。
- **零侵入 Agentless SSH 纳管**：递归解析 `~/.ssh/config`（含 `Include` 与 `ProxyJump` 跳板机）一键导入远程主机，也支持手动录入加密凭证。
- **结构化 YAML 多 Profile 启动配置**：`./configs/models/*.yaml` 支持文件与 Web UI 双向同步（基于 `ruamel.yaml` 保留手写注释），按「模型 → 平台 → 多套 Profile」组织并自动展开 NVIDIA / 昇腾容器设备挂载参数。
- **跨架构镜像与权重回退分发**：远端缺失镜像时支持「远端 `docker pull` → 失败后本机按远端目标架构纯 Python OCI 直拉缓存至 `./resources/images/` → 远端空间预检与 SFTP `.part` 断点上传 → `docker load` → 本地/远端压缩包独立可配清理」；支持 ModelScope / HuggingFace 权重拉取与同步。
- **受管容器生命周期与基础服务层**：启动前端口/显卡冲突预检、Docker Label 双向对账、`stop / start / restart / delete`（删除前与异常退出自动归档日志至 `./logs/containers/`）、`/health` 就绪轮询、一键 SSH 本地端口隧道与内置流式测速 Playground。

---

## 快速开始

### 环境要求
- Python `>= 3.11`（推荐使用 [`uv`](https://docs.astral.sh/uv/) 管理）
- 前端二次构建需安装 [`bun`](https://bun.sh/) 或 Node.js `>= 20`（仓库已支持将静态资源构建内嵌至 `src/xpu_pilot/web_dist/`）

### 安装与启动

```bash
# 1. 同步 Python 依赖
uv sync

# 2. （可选，修改前端源码后执行）构建 Web 控制台静态资源
bun install --cwd web && bun run --cwd web build

# 3. 启动本地 Web 控制台与后台服务（默认监听 http://127.0.0.1:7860）
uv run xpu-pilot serve --host 127.0.0.1 --port 7860
```

### 常用 CLI 命令

```bash
uv run xpu-pilot host probe local                          # 探测本机平台、XPU 与 Docker 镜像
uv run xpu-pilot host scan-ssh                             # 扫描 ~/.ssh/config 可导入主机
uv run xpu-pilot host list                                 # 查看已纳管主机状态
uv run xpu-pilot image list --host local                   # 查看主机基础推理镜像及分类
uv run xpu-pilot model list --host local                   # 扫描主机模型权重目录
uv run xpu-pilot config list                               # 查看模型 YAML 启动配置与 Profiles
uv run xpu-pilot up <model> -P <platform> -p <profile>     # 按指定平台与 Profile 启动模型容器
uv run xpu-pilot ps                                        # 查看受管容器与服务就绪状态
uv run xpu-pilot logs -f <instance_id>                     # 实时查看容器日志（或已归档日志）
uv run xpu-pilot stop / start / restart / rm <instance_id> # 容器生命周期操作（rm 前自动归档日志）
```

---

## 文档系统与 Agent 协作开发

本项目采用结构化的 **Plan → Progress → Change Log** 文档驱动协作机制，详见：

- **Agent 开发宪章**：[AGENTS.md](AGENTS.md)（所有 AI Agent 必读规范与架构约束）
- **文档系统总索引**：[docs/README.md](docs/README.md)
  - 需求规格基线：[docs/requirements.md](docs/requirements.md)
  - 系统技术架构与代码地图：[docs/architecture.md](docs/architecture.md)
  - 功能实施计划归档：[docs/plans/](docs/plans/)
  - 计划实现进度与验收报告：[docs/progress/](docs/progress/)
  - 全量系统修改记录总账：[docs/changes/CHANGELOG.md](docs/changes/CHANGELOG.md)

### 开发校验命令

```bash
uv run ruff check src tests scripts
uv run pytest -v
uv run python scripts/doc_tracker.py status
uv run python scripts/doc_tracker.py check
```
