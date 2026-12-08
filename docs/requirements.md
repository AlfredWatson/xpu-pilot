# XPU-Pilot 需求规格与架构梳理文档

## 1. 项目定位与总体形态

### 1.1 项目目标
**XPU-Pilot** 是一款面向多平台、异构算力（NVIDIA GPU / 华为昇腾 Ascend NPU / CPU 等）的**模型容器化部署与基础推理服务管控客户端**。它旨在解决开发者与运维人员在**本机**及**多台远程 SSH 服务器（尤其是内网受限环境与国产化麒麟 + 昇腾环境）**上部署、管理 `vLLM`、`vLLM-Ascend`、`SGLang` 等大模型推理容器时的环境探测繁琐、跨架构镜像与权重分发困难、多套启动参数难以维护以及容器生命周期缺少统一管控的痛点。

### 1.2 产品形态与技术栈
- **产品形态**：**本地 Web 控制台 + CLI 命令行** 双模式。
  - 启动本地后台服务后可通过浏览器使用可视化控制台，同时提供完整的 CLI 子命令用于终端快速操作与脚本自动化。
  - 既可运行在个人电脑（macOS / Windows / Linux 桌面）统一纳管本机与远端集群，也可直接部署在无图形界面的 Linux / 麒麟服务器上运行。
- **核心技术栈**：
  - **后端与 CLI**：Python（`FastAPI` 提供本地 REST/WebSocket 服务，`Typer`/`Click` 构建 CLI，`AsyncSSH`/`Paramiko` 处理 SSH/SFTP/端口隧道，`SQLite` 持久化本地状态，`Pydantic` + `PyYAML` 管理配置文件）。
  - **跨架构镜像与模型拉取**：集成跨平台 OCI Registry 直拉组件（如封装 `crane`/`skopeo` 或 OCI Registry HTTP 客户端，支持无本地 Docker 守护进程拉取异构镜像归档）+ 官方 `modelscope` / `huggingface_hub` Python SDK。
  - **Web 前端**：React 或 Vue 单页应用（构建后静态资源由 FastAPI 统一托管分发）。
- **远端控制模式**：**Agentless（无代理零侵入）**。远端服务器无需预装任何守护进程，所有探测、文件传输、Docker 操作、日志流与端口映射均通过标准 SSH / SFTP 通道完成。

### 1.3 系统总体架构

```mermaid
flowchart TB
    subgraph Client["XPU-Pilot 客户端 (本机: macOS / Windows / Linux / 麒麟)"]
        UI["Web 控制台 (React/Vue)"]
        CLI["CLI 命令行 (xpu-pilot ...)"]
        API["FastAPI 核心服务 & 异步任务引擎"]
        ConfigMgr["YAML 启动配置管理器<br/>(模型 × 平台 × 多 Profile)"]
        StateDB[("本地状态库 (SQLite)")]
        ResDir[("项目资源目录 (./resources)<br/>异构镜像包缓存 & 模型权重缓存")]
        LogDir[("本地日志目录 (./logs)<br/>系统/任务审计 & 容器归档日志")]

        UI <-->|REST / WebSocket| API
        CLI <-->|本地调用 / API| API
        API <--> ConfigMgr
        API <--> StateDB
        API <--> ResDir
        API --> LogDir
    end

    subgraph External["外部仓库 (支持代理 / Mirror / 私有 Harbor)"]
        OCIReg["Docker / OCI 镜像仓库<br/>(Docker Hub / Quay / 私有 Harbor)"]
        ModelHub["模型权重仓库<br/>(ModelScope / HuggingFace)"]
    end

    subgraph Targets["受管运行节点"]
        LocalHost["本机执行环境<br/>Docker Engine + 本地 XPU/CPU"]
        RemoteSSH["远程 SSH 服务器 (Linux / 银河麒麟等)<br/>Agentless SSH/SFTP + Docker + GPU/昇腾 NPU"]
    end

    API <-->|跨架构直拉归档 / 权重下载| External
    API <-->|本地 Shell / Docker SDK| LocalHost
    API <-->|SSH 命令 / SFTP 断点续传 / 端口隧道| RemoteSSH
    RemoteSSH -.->|首选直拉, 失败回退本机中转| External
```

---

## 2. 项目目录与本地存储规划

客户端以当前项目目录（或用户指定的工作目录）作为配置、资源缓存与日志的组织中心：

```text
xpu-pilot/
├── configs/
│   ├── settings.yaml              # 全局设置（资源路径、上传与清理默认策略、代理/镜像源、私有仓库认证）
│   └── models/                    # 模型启动配置目录（支持文件手动编辑与 Web UI 双向同步）
│       ├── qwen2.5-32b.yaml
│       └── deepseek-r1-32b.yaml
├── resources/                     # 项目资源文件夹（用于跨机中转与多机复用缓存）
│   ├── images/                    # 跨平台下载的镜像归档包 (<repo>_<tag>_<os>_<arch>.tar.gz)
│   └── models/                    # 本机下载或中转缓存的模型权重文件夹
├── data/
│   └── xpu_pilot.db               # SQLite：主机列表与探测快照、受管容器记录、镜像手工分类标记、异步任务状态
└── logs/
    ├── app.log                    # 客户端自身运行与操作审计日志（滚动切分）
    ├── tasks/                     # 镜像拉取/上传/load、权重分发等耗时流水线任务独立日志
    └── containers/                # 容器启动失败、异常退出或删除前自动归档的容器日志快照
```

---

## 3. 核心功能需求详述

### 3.1 平台、算力硬件（XPU）与基础环境自动探测

#### 3.1.1 触发时机
- **本机自动探测**：客户端启动时自动执行本机平台、硬件与 Docker 环境探测。
- **远端自动探测**：添加 SSH 远程主机后立即自动触发探测；后续连接主机或用户在界面/CLI 点击“刷新探测”时更新主机画像。

#### 3.1.2 探测维度与各平台兼容矩阵
1. **操作系统与基础系统资源**：
   - **OS 发行版识别**：Linux 常见发行版（Ubuntu / Debian / CentOS / Rocky / openEuler 等）、**国产麒麟操作系统**（解析 `/etc/os-release`、`/etc/.kyinfo` 或 `nkvers` 识别银河麒麟 Kylin V10 / 中标麒麟及具体内核版本）、macOS、Windows（探测主机版本及 WSL2 状态）。
   - **CPU 与架构**：标准化映射为 OCI 镜像平台标识（如 `linux/amd64`、`linux/arm64`；注意在 macOS / Windows 上运行 Docker 容器时，探测其 Docker Engine 实际对应的 Linux 容器目标架构）。
   - **基础资源**：CPU 逻辑核数、内存总量与可用量、主要挂载分区（特别是 Docker 数据目录、模型目录、镜像上传目录所在分区）的可用磁盘空间。
2. **算力硬件（XPU）与容器运行时探测**（采用插件化 `XPUDetector` 接口设计）：
   - **NVIDIA GPU**：执行 `nvidia-smi` 获取显卡型号、卡数、各卡显存总量与当前已用显存、驱动版本与 CUDA 版本；检测 `nvidia-container-toolkit`（`docker info` 中的 `nvidia` runtime）是否可用（包含 Windows Docker Desktop + WSL2 NVIDIA GPU 支持检测）。
   - **华为昇腾 Ascend NPU**：执行 `npu-smi info`（及芯片拓扑查询）获取 NPU 型号（如 Ascend 910B / 310P）、NPU 卡数与设备节点（`/dev/davinci*`）、HBM/内存占用、驱动与固件版本；检测 `ascend-docker-runtime` 及 `/usr/local/Ascend/driver` 宿主机驱动路径状态。
   - **macOS / 纯 CPU 环境**：识别 Apple Silicon / x86 CPU 环境（在 UI 明确标注 macOS Docker 容器不支持宿主 Metal GPU 直通，仅支持启动 CPU 推理容器或作为远程服务器控制端）。
   - **扩展预留**：预留标准硬件探测与设备参数生成接口，便于后续扩展海光 DCU、寒武纪 MLU、沐曦等国产加速卡。
3. **Docker 环境与基础推理镜像探测**：
   - **Docker Engine 状态**：守护进程是否存活、Docker 版本、当前连接用户是否具备免 `sudo` 执行权限（或需 `sudo` 提权）。
   - **基础推理环境镜像识别**：
     - 扫描主机 `docker images`（记录 Repository、Tag、Image ID、架构、大小、创建时间）。
     - **内置规则自动归类**：通过可配置的关键词/正则规则自动识别主流推理框架镜像，如 `vllm`（`vllm/vllm-openai` 等）、`vllm-ascend`（`quay.io/ascend/vllm-ascend` 等）、`sglang`（`lmsysorg/sglang` 等）、`mindie`、`llama.cpp`、`xinference`。
     - **全部镜像浏览与手动标记**：针对企业内网私有 Harbor 仓库或二次构建重命名镜像（如 `harbor.corp.local/ai/infer-env:v1`），支持查看主机全部 Docker 镜像，并由用户手动将其标记为某类基础推理环境镜像（如标记为 `vllm-ascend`），标记关系持久化在本地库中供后续启动配置选用。

---

### 3.2 SSH 远程服务器管理

1. **基于 `~/.ssh/config` 自动发现与一键导入**：
   - 自动解析当前机器的 `~/.ssh/config`（完整支持 `Include` 子配置文件、`Host` 别名、`HostName`、`User`、`Port`、`IdentityFile` 密钥路径、`ProxyJump` 跳板机等配置）。
   - 在客户端列出解析出的 SSH Host 列表，用户可勾选目标服务器一键添加纳管。
2. **手动新增与补充配置**：
   - 支持在客户端手动添加尚未写入 `~/.ssh/config` 的远程服务器（填写主机别名、IP/域名、端口、用户名，支持私钥认证或密码认证；敏感凭证在本地加密存储）。
   - 支持配置远端非 `root` 用户的 `sudo` 执行策略（如 `sudo docker`）。
3. **主机级策略配置（可继承全局默认，也可单机覆盖）**：
   - `remote_image_upload_dir`：镜像压缩包上传到远端的临时/存放目录（如 `/data/tmp/xpu-pilot/images`）。
   - `remote_cleanup_image_archive`：远端执行 `docker load` 成功后，是否自动 `rm` 删除上传的镜像压缩包（默认 `true`）。
   - `model_root_dirs`：远端存放模型权重的根目录列表（如 `["/data/models", "/mnt/nas/models"]`）。
   - `offline_mode`：是否为纯内网无外网机器（默认 `false`；若设为 `true`，缺失镜像/权重时可跳过远端耗时直拉尝试，直接进入本机缓存/下载并上传流程）。

---

### 3.3 模型权重管理与跨机分发

1. **宿主机存量权重扫描**：
   - 扫描本机与远程主机配置的 `model_root_dirs`，识别有效模型目录（检测 `config.json`、`*.safetensors`、`*.bin`、`*.gguf` 等文件并统计总大小），形成各主机可用模型清单。
2. **在线拉取（ModelScope / HuggingFace）**：
   - 复用 `modelscope` 与 `huggingface_hub` 官方 SDK（支持配置 HF-Mirror 镜像地址、访问 Token 与 HTTP/HTTPS 代理）。
   - 支持直接通知有外网的远程服务器拉取到远端模型目录，或拉取到本机项目资源目录 `./resources/models/`。
3. **跨机断点续传与启动前联动**：
   - 支持在“模型权重管理”页手动将本机已有模型权重同步上传至指定远程服务器（支持按文件比对增量传输与分块断点续传）。
   - **与模型启动联动**：当在远程服务器启动某模型配置但检测到远端目标权重路径缺失时，支持按策略触发 **“远端尝试直拉 -> 若失败则回退到本机下载至 `./resources/models/` -> 断点续传上传至远端模型目录”**。

---

### 3.4 模型启动配置文件体系（同一模型多套启动参数）

#### 3.4.1 设计原则
- **文件与 UI 双向同步**：所有模型启动配置以高可读性的 **YAML** 文件保存在 `./configs/models/` 目录下，既可直接用编辑器修改并纳入 Git 版本管理，也可在 Web 控制台通过表单可视化新建、编辑与克隆 Profile。
- **三层解耦组织**：按 **模型（Model） -> 平台/硬件环境（Platform Target） -> 多个命名启动方案（Profiles）** 组织，天然满足“同一平台上同一模型拥有不同启动参数（如不同并行度、量化精度、上下文长度、甚至不同推理引擎镜像）”的需求。
- **结构化语法糖 + 原生参数兜底**：常用配置结构化声明，由客户端自动将逻辑卡号转换为 NVIDIA 或昇腾 Ascend 繁琐的容器设备与驱动挂载参数；同时提供 `extra_docker_args` 与 `extra_serve_args` / `command_override` 透传任意底层参数。

#### 3.4.2 配置文件结构示例

```yaml
# ./configs/models/qwen2.5-32b-instruct.yaml
model_id: qwen2.5-32b-instruct
display_name: Qwen2.5-32B-Instruct
source:
  modelscope_repo: Qwen/Qwen2.5-32B-Instruct
  huggingface_repo: Qwen/Qwen2.5-32B-Instruct
  default_dir_name: Qwen2.5-32B-Instruct   # 对应主机 model_root_dirs 下的目录名

platforms:
  # 平台环境 1：Linux + NVIDIA GPU
  linux-nvidia:
    defaults:
      engine: vllm
      image: vllm/vllm-openai:v0.7.3
      container_model_path: /models/Qwen2.5-32B-Instruct
      shm_size: 16g
      env:
        VLLM_LOGGING_LEVEL: INFO
    profiles:
      tp2-standard:
        description: 双卡 FP16 标准服务 (32K 上下文)
        device_ids: [0, 1]                 # 自动转换为 --gpus '"device=0,1"'
        host_port: 8000
        container_port: 8000
        serve_args:
          - --model=/models/Qwen2.5-32B-Instruct
          - --served-model-name=qwen2.5-32b
          - --tensor-parallel-size=2
          - --max-model-len=32768
          - --gpu-memory-utilization=0.90
        extra_docker_args:
          - --ipc=host

      tp4-longctx-sglang:
        description: 四卡 SGLang 高吞吐长上下文方案 (64K)
        engine: sglang
        image: lmsysorg/sglang:v0.4.3.post2-cu124
        device_ids: [0, 1, 2, 3]
        host_port: 8001
        container_port: 30000
        serve_args:
          - python3
          - -m
          - sglang.launch_server
          - --model-path=/models/Qwen2.5-32B-Instruct
          - --served-model-name=qwen2.5-32b
          - --tp=4
          - --context-length=65536
          - --host=0.0.0.0
          - --port=30000

  # 平台环境 2：银河麒麟 / Linux + 华为昇腾 Ascend NPU
  linux-ascend:
    defaults:
      engine: vllm-ascend
      image: quay.io/ascend/vllm-ascend:v0.7.3-openeuler
      container_model_path: /models/Qwen2.5-32B-Instruct
      shm_size: 32g
      # 客户端针对 ascend 引擎自动挂载 /dev/davinci_manager, /dev/devmm_svm,
      # /dev/hisi_hdc 及宿主机 /usr/local/Ascend/driver 等标准目录（也可在配置中显式覆盖）
      env:
        HCCL_BUFFSIZE: "256"
    profiles:
      ascend-910b-tp4:
        description: 昇腾 910B 四卡推理配置
        device_ids: [0, 1, 2, 3]           # 自动挂载 /dev/davinci0..3 或注入 ASCEND_VISIBLE_DEVICES
        host_port: 8000
        container_port: 8000
        serve_args:
          - vllm
          - serve
          - /models/Qwen2.5-32B-Instruct
          - --served-model-name=qwen2.5-32b
          - --tensor-parallel-size=4
          - --max-model-len=16384
        extra_docker_args:
          - --net=bridge
```

> **启动时临时微调**：用户在选择【目标主机 + 模型 + Profile】点击启动时，允许在弹窗或 CLI 参数中临时覆盖本次运行的**卡号（`device_ids`）**与**宿主机端口（`host_port`）**，无需每次为了改端口去新建配置文件；实际生效的完整配置快照将随容器记录一并保存。

---

### 3.5 容器启动编排与跨平台镜像回退流水线（核心流程）

当用户选择在一台 **SSH 远程服务器** 上启动某个模型 Profile 时，系统按以下流水线执行：

```mermaid
flowchart TD
    Start(["发起远端模型容器启动"]) --> PreCheck["前置冲突与资源预检<br/>(端口占用 / XPU 卡占用 / 权重路径)"]
    PreCheck --> CheckRemoteImg{"远端服务器是否已有<br/>配置指定的基础镜像?"}

    CheckRemoteImg -- "已有镜像" --> RunContainer["注入 xpu-pilot Labels<br/>执行 docker run 启动容器"]
    CheckRemoteImg -- "无此镜像" --> CheckOffline{"该主机是否开启<br/>纯离线跳过远端直拉?"}

    CheckOffline -- "否 (默认)" --> RemotePull["在远端执行 docker pull"]
    RemotePull --> RemotePullOK{"远端拉取成功?"}
    RemotePullOK -- "成功" --> RunContainer

    CheckOffline -- "是" --> ResolveArch["读取远端探测的目标平台架构<br/>(如 linux/arm64 或 linux/amd64)"]
    RemotePullOK -- "失败 (网络受限/超时)" --> ResolveArch

    ResolveArch --> CheckLocalCache{"本机 ./resources/images/ 是否已有<br/>同镜像+同Tag+同架构缓存包?"}
    CheckLocalCache -- "已有缓存包" --> DiskCheck["校验远端配置的上传目录<br/>所在分区剩余磁盘空间"]
    CheckLocalCache -- "无缓存包" --> LocalPull["本机按远端目标架构拉取镜像归档<br/>至 ./resources/images/<name>_<os>_<arch>.tar.gz<br/>(OCI Registry 直拉为主, 兼容本机 Docker 导出)"]

    LocalPull --> DiskCheck
    DiskCheck --> UploadImg["SFTP/SSH 断点续传上传镜像包<br/>至远端可配置上传目录"]
    UploadImg --> RemoteLoad["远端执行 docker load -i 加载镜像"]

    RemoteLoad --> CleanPolicy["按配置执行压缩包清理:<br/>1. 是否 rm 远端压缩包 (可配, 默认删除)<br/>2. 是否 rm 本机资源目录压缩包 (可配, 默认保留)"]
    CleanPolicy --> RunContainer

    RunContainer --> PersistState["保存容器信息与配置快照至本地库"]
    PersistState --> HealthPoll["轮询 /health & /v1/models<br/>更新服务就绪状态"]
```

#### 关键设计细节
1. **跨平台异构安全拉取**：
   - 例如控制端本机为 `macOS (Apple Silicon arm64)` 或 `Windows (amd64)`，而目标服务器为 `Linux (x86_64/amd64)` 或 `银河麒麟 (鲲鹏 arm64)`：
   - 本机拉取时**严格传入远端探测到的 `os/arch`（如 `linux/amd64` 或 `linux/arm64`）**，通过内置 OCI Registry 拉取能力直接流式写入 `./resources/images/<repo>_<tag>_<os>_<arch>.tar.gz`。
   - **优势**：无需本机安装或启动 Docker Desktop，不会污染或覆盖本机同名异构镜像，且单次磁盘写入即可生成可供 `docker load` 使用的标准压缩包。
   - **本地自建镜像兼容**：若配置使用的是本机自己 `docker build` 但未推送到远程 Registry 的镜像（且架构与远端一致），则自动兼容通过本机 `docker save` 导出到 `./resources/images/`。
2. **多服务器缓存复用与可配置清理**：
   - 缓存文件名显式包含 `<os>_<arch>`，给多台同架构内网服务器部署同一环境时可直接复用 `./resources/images/` 下的归档包，无需重复下载。
   - **上传目录可配置**：支持全局默认上传目录（如 `/tmp/xpu-pilot-images`）与单台服务器独立配置（如挂载在大容量数据盘 `/data/tmp/images`，防止大模型镜像撑爆远端根分区 `/`）。
   - **双向独立清理开关**：
     - `remote_cleanup_image_archive`：控制远端 `docker load` 完成后是否执行 `rm` 删除远端压缩包（默认开启）。
     - `local_cleanup_image_archive`：控制传输加载完成后是否删除本机 `./resources/images/` 中的压缩包（默认关闭以便复用，开启则自动清理释放本机空间）。

---

### 3.6 容器生命周期管控与状态对账

1. **保存完整的受管容器信息**：
   - 本地数据库持久化记录：容器 ID、容器名称、所属主机（本机或 SSH 主机 ID）、关联模型与启动 Profile 名称、启动时的完整参数快照与原始 `docker run` 命令、占用的 XPU 卡号、宿主机/容器映射端口、创建时间与最近状态。
2. **Docker Label 注入与双向状态对账**：
   - 启动容器时自动注入专属元数据标签（如 `--label xpu-pilot.managed=true --label xpu-pilot.model=... --label xpu-pilot.profile=...`）。
   - 客户端连接主机时，将本地记录与宿主机的 `docker ps -a` 实时比对更新（准确反映外部手动停止、服务器重启、OOMKilled 异常退出等真实状态；即便重装客户端或更换工作目录，也可通过专属 Label 自动扫描找回曾由 `xpu-pilot` 启动的容器）。
3. **资源冲突预检与安全边界**：
   - **只读感知非受管容器**：探测主机时同时读取主机上其他非 `xpu-pilot` 启动容器所占用的宿主机端口与显卡资源，在启动新模型前进行**端口冲突与显卡占用预警**。
   - **安全操作隔离**：客户端提供的 `stop`（停止）、`start`（启动）、`restart`（重启）、`delete`（删除容器 `docker rm -f`）操作仅作用于 `xpu-pilot` 受管容器，防止在共享算力服务器上误删他人容器。

---

### 3.7 基础模型服务层（就绪探测、SSH 端口映射与测试台）

1. **两阶段状态感知（区分“容器运行中”与“模型服务就绪”）**：
   - 大模型容器进程启动（`Running`）后往往还需数分钟加载权重与编译计算图。
   - 客户端在容器启动后自动轮询容器推理端口的健康检查与模型列表接口（如 `GET /health`、`GET /v1/models`），将实例状态细分为：`Pulling/Transferring`（环境准备中） -> `Starting`（容器启动中） -> `Loading`（模型加载中） -> `Ready`（服务已就绪） -> `Stopped` / `Error`。
2. **一键 SSH 本地端口转发（Tunnel）**：
   - 针对部署在远端内网或跳板机后的服务器（仅开放 SSH 22 端口，未对外暴露 8000 等业务端口），支持在客户端一键开启 `127.0.0.1:<local_port> -> remote:127.0.0.1:<host_port>` 的 SSH 隧道映射，使本机应用或浏览器可直接调用远端模型服务。
3. **内置轻量测试台（Playground）与调用指引**：
   - 实例就绪后，自动展示服务调用 Endpoint，并一键生成 `curl`、OpenAI Python SDK 调用示例代码。
   - Web 控制台内置轻量 **Playground 面板**，支持直接向已就绪的本地/远程模型实例发送流式对话（Chat Completions）或 Embedding 测试请求，实时验证推理结果并展示首字延迟（TTFT）与生成吞吐率（tokens/s）。

---

### 3.8 日志留存与归档机制

1. **客户端系统与流水线任务日志（全量落盘）**：
   - `./logs/app.log`：记录客户端启动、主机探测、SSH 连接、容器生命周期操作审计日志（包含每次启动生成的完整 `docker run` 命令，并对密码/Token 自动脱敏）。
   - `./logs/tasks/<task_id>.log`：记录每次镜像拉取、跨平台打包、SFTP 上传、`docker load`、模型权重下载/同步的完整过程日志，便于排障。
2. **模型容器运行日志（按需流式 + 关键节点自动归档）**：
   - **在线流式查看**：在 Web 控制台日志抽屉或通过 `xpu-pilot logs -f <instance>` 按需建立实时日志流，查看模型加载进度与推理引擎实时输出，避免后台常驻拉取消耗带宽与本机磁盘。
   - **关键节点自动快照落盘**：
     - 当容器**启动失败**或**运行期异常退出**（如显存不足 OOM、算子报错退出）时，自动拉取容器尾部日志落盘至 `./logs/containers/`；
     - 当用户在客户端对容器执行 **`delete`（删除）操作前**，自动将该容器的运行日志归档保存至 `./logs/containers/<host>_<container>_<timestamp>.log`，确保容器删除后仍有完整日志可追溯；
     - 支持用户在任意时刻手动点击“导出完整日志到本地”。

---

## 4. Web 控制台与 CLI 功能交互规划

### 4.1 Web 控制台核心视图
1. **节点与算力监控大盘（Hosts & XPU）**：顶部以紧凑列表展示本机与已添加的 SSH 远程服务器（OS/麒麟版本、CPU 架构、算力卡概览、Docker 状态），支持「从 `.ssh/config` 导入主机」、「手动新增主机」与「重新探测」。点击任意主机行可展开实时资源监控详情卡片，并支持将多台主机卡片「固定 (Pin)」到看板同屏监控（展示 GPU/NPU 利用率与显存/温度/功耗、占卡计算进程 PID/用户/显存/运行时长/命令、主机 CPU/内存/网络速率、本地磁盘与 NFS/BeeGFS 等网络存储容量，以及 SSH 延迟与活跃会话）；按需三级差异化轮巡（显卡/进程 3s、主机/SSH 10s、存储 90s），未打开/固定任何详情卡片时后台零轮巡。
2. **环境镜像与模型库（Images & Models）**：
   - **镜像页**：查看各主机已探测到的推理环境镜像、手动标记私有镜像分类、管理本机 `./resources/images/` 缓存归档包、配置私有仓库凭证与镜像加速源。
   - **模型权重页**：查看各主机已扫描到的模型目录、发起 ModelScope/HuggingFace 下载或将本机权重同步至远端服务器。
3. **模型启动配置（Launch Profiles）**：按模型浏览与管理各平台的多个启动 Profile，支持**可视化表单模式**与 **YAML 源码编辑器**切换，一键选择目标主机与 Profile 启动实例。
4. **运行实例与服务（Instances & Services）**：展示所有受管容器状态（含 `Loading` / `Ready` 服务健康度、卡号、端口）、一键 `Stop / Restart / Delete`、开启/关闭 SSH 本地端口转发、查看实时日志流与历史归档日志。
5. **轻量测试台（Playground）**：选择任一 `Ready` 实例进行流式对话验证与基础测速，复制 API 调用代码。
6. **任务中心与系统设置（Tasks & Settings）**：全局悬浮/侧边异步任务进度条（镜像下载/上传/load 实时进度与取消），以及全局配置（项目资源目录路径、远端默认上传路径、本地/远端压缩包清理开关、网络代理）。

### 4.2 CLI 命令行核心子命令
```bash
xpu-pilot serve [--host 127.0.0.1] [--port 7860]   # 启动本地 Web 控制台与后台服务
xpu-pilot host scan-ssh                            # 扫描 ~/.ssh/config 可导入的主机
xpu-pilot host add / list / probe <host>           # 添加主机 / 查看主机列表 / 探测平台与 XPU 信息
xpu-pilot image list [--host <host>] / tag-engine  # 查看推理基础镜像 / 手动标记镜像引擎类型
xpu-pilot model list / pull / sync                 # 扫描权重 / 下载权重 / 同步权重至远端
xpu-pilot config list / show <model>               # 查看模型及可用平台与启动 Profiles
xpu-pilot up <model> --profile <p> [--host <h>]    # 启动模型容器（自动触发镜像/权重缺失回退链路）
xpu-pilot ps [--host <host>]                       # 查看受管模型容器与服务就绪状态
xpu-pilot stop / start / restart / rm <instance>   # 容器生命周期操作（rm 前自动归档日志）
xpu-pilot logs [-f] <instance>                     # 查看实时容器日志或已归档日志
xpu-pilot tunnel <instance> [--local-port <port>]  # 为远程模型容器建立本地 SSH 端口转发
```

---

## 5. 非功能性需求与关键边界保障

1. **大文件传输鲁棒性**：
   - 推理镜像（常达 15GB~35GB）与大模型权重（数十至上百 GB）跨机上传必须支持**断点续传**、传输速率与剩余时间估算（ETA）以及文件大小/摘要一致性校验。
   - 上传前强制校验远端上传目标路径所在挂载点的剩余空间，空间不足时提前明确报错阻断，严防写满远端服务器系统盘。
2. **安全性设计**：
   - 本地 Web 服务默认绑定 `127.0.0.1`；当部署在无桌面 Linux/麒麟服务器上并配置 `--host 0.0.0.0` 允许局域网浏览器访问时，支持开启访问 Token / 密码鉴权。
   - 手动录入的 SSH 密码、私钥口令、私有 Harbor 仓库密码、ModelScope/HF Token 在本地加密存储，且在所有落盘日志与前端回显中脱敏。
3. **可观测与可中断异步任务**：
   - 镜像拉取、上传、`docker load`、权重下载均为长耗时异步任务，后端需维护统一任务状态机，通过 WebSocket/SSE 实时推送阶段与进度，并支持用户中途取消任务及清理半成品临时文件。

---

## 6. 建议研发分期路线（Roadmap）

- **Phase 1（核心闭环 MVP）**：
  - 本机与 `.ssh/config` 远程主机导入 + Agentless SSH 连接；
  - 平台（Linux/麒麟/macOS/Win）、CPU 架构、Docker、NVIDIA GPU 与昇腾 Ascend NPU 探测 + 基础镜像识别与手动标记；
  - 模型 YAML 多 Profile 启动配置管理 + 容器启动/停止/重启/删除 + Docker Label 状态同步 + 日志流与删除前自动归档；
  - 远端镜像缺失“先远端 pull -> 失败则本机按目标架构直拉至 `./resources/images/` -> 上传可配目录 -> `docker load` -> 可配清理”完整链路。
- **Phase 2（权重分发与服务体验完善）**：
  - 宿主机模型目录扫描 + ModelScope/HuggingFace 权重拉取 + 跨机断点续传与启动前联动；
  - 模型服务 `/health` 与 `/v1/models` 就绪状态探测、一键 SSH 本地端口转发（Tunnel）与内置轻量 Playground 对话测试台。
- **Phase 3（扩展生态）**：
  - 更多国产 XPU（海光 DCU、寒武纪 MLU 等）探测插件扩展；
  - 多实例监控指标细化（实时显存/算力利用率趋势）与批量部署模板。
