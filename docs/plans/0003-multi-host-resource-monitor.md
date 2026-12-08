# Plan 0003: 多主机分级按需资源监控看板与主机列表交互重构

- **Plan ID**: `0003`
- **Slug**: `multi-host-resource-monitor`
- **Status**: `Completed` <!-- Draft | Approved | In Progress | Completed | Superseded -->
- **Created At**: `2026-12-08`
- **Updated At**: `2026-12-08`
- **Paired Progress**: [0003-multi-host-resource-monitor.md](../progress/0003-multi-host-resource-monitor.md)

---

## 1. Goal & Background (目标与背景)

为 **XPU-Pilot** 构建面向本机（`local`）与多台远程 Agentless SSH 服务器的**实时资源监控看板**，并将「节点与算力」页面从静态全展开卡片重构为**「紧凑主机列表 + 点击展开详情 + 支持固定多张详情卡片并排监控」**的交互模式：

1. **全维度资源监控看板（覆盖本机与远程 SSH 节点）**：
   - **GPU / NPU 实时监控**：每张 NVIDIA GPU / 华为昇腾 Ascend NPU 的算力利用率（GPU Util % / AICore %）、显存/HBM 占用、温度（°C）、功耗/功耗上限（W）、风扇/健康度与短期趋势曲线。
   - **加速卡计算进程查看**：实时展示占用 GPU / NPU 的进程明细，包含 **所属卡号、PID、用户名、显存占用（MB）、运行时长（Elapsed）与完整启动命令（Command）**，并自动标注所属 Docker 容器标识（若运行于容器内）。
   - **主机资源监控**：CPU 总使用率（%）、Load Average（`1m / 5m / 15m`）、物理内存（已用 / 可用 / 缓存 / 总量）、Swap 占用、实时网络总吞吐速率（Rx / Tx）与系统运行时长（Uptime）。
   - **磁盘与网络存储 & SSH 监控**：
     - 自动识别并分区展示 **本地磁盘（`ext4` / `xfs` / `apfs` 等）** 与 **网络并行存储（`NFS` / `BeeGFS` / `Lustre` / `CephFS` / `SMB` / `JuiceFS` 等）**，内置单挂载点超时隔离保护，防止 NFS / BeeGFS 异常卡死拖垮监控通道；
     - 展示 **SSH 连接状态、命令往返延迟（RTT ms）、跳板机链路、当前主机活跃 SSH 登录用户会话（`who`）以及活跃 XPU-Pilot 本地端口转发隧道**。
2. **三级按需差异化轮巡（Tiered On-Demand Polling）**：
   - **按需零空转机制**：基于前端打开/固定的详情卡片 WebSocket 订阅引用计数驱动；未点开且未固定任何详情卡片（或切出页面 / 关闭浏览器）时，后台轮巡数为 0。
   - **三级采集频率**：`fast` 默认 `3s`（GPU/NPU + 进程）、`medium` 默认 `10s`（CPU/内存/网络 + SSH）、`slow` 默认 `90s`（本地磁盘 + NFS/BeeGFS 等网络存储，支持手动即时刷新）。

## 2. Key Design Decisions & Constraints (关键设计决策与约束)

1. **Agentless 零侵入**：所有远端指标采集继续通过 `HostExecutor`（`SSHExecutor` / `LocalExecutor`）执行，同一轮巡层级合并为单次 Shell 命令，降低 `ProxyJump` 往返延迟。
2. **网络存储防卡死**：通过 `/proc/mounts` 识别网络文件系统后，对每个网络挂载点单独执行带 3s 超时保护的 `df -P -k`，超时仅标记 `status="timeout"`，绝不阻塞 SSH 连接或其它指标。
3. **按需订阅引用计数**：`HostMonitorService` 维护 `host_id -> set[Queue]`，仅当订阅数 `> 0` 时运行对应主机的三级轮巡协程（且单飞防重入），订阅归零即立刻取消。
4. **前端固定卡片持久化**：`pinnedHostIds` 持久化于浏览器 `localStorage`（默认 `[]`），仅在 `pinnedHostIds ∪ activeHostId` 非空且页面可见时建立 `WS /api/hosts/ws/monitor`。

## 3. Proposed Changes by Component (分模块变更方案)

### 3.1 探测与遥测采集层 (`src/xpu_pilot/probe/`)
- **[MODIFY]** `src/xpu_pilot/probe/schemas.py`：扩展 `XPUDeviceInfo`（温度、功耗、显存利用率、风扇、健康度），新增 `XPUProcessInfo`、`HostResourceTelemetry`、`StorageMountInfo`、`SSHSessionInfo`、`SSHConnectionTelemetry`、`HostTelemetrySnapshot` 等模型。
- **[MODIFY]** `src/xpu_pilot/probe/xpu/nvidia.py` & `src/xpu_pilot/probe/xpu/ascend.py`：提取温度、功耗、风扇/健康度、AICore% 等实时字段。
- **[NEW]** `src/xpu_pilot/probe/telemetry.py`：实现 `collect_fast_telemetry`、`collect_medium_telemetry`、`collect_slow_telemetry`，覆盖 Linux/麒麟、macOS 与 Windows 兜底，含 NFS/BeeGFS 超时隔离及占卡进程 `ps` / 容器关联。

### 3.2 后台按需轮巡服务与设置 (`src/xpu_pilot/services/` & `configs/`)
- **[MODIFY]** `src/xpu_pilot/configs/global_settings.py`：新增 `monitor_fast_interval_sec` (`3.0`)、`monitor_medium_interval_sec` (`10.0`)、`monitor_slow_interval_sec` (`90.0`)。
- **[NEW]** `src/xpu_pilot/services/host_monitor.py`：实现引用计数按需三级轮巡调度器 `HostMonitorService`。
- **[MODIFY]** `src/xpu_pilot/services/context.py`：在 `AppContext` 中装配 `host_monitor` 并在 `close()` 中优雅停止。

### 3.3 FastAPI 接口 (`src/xpu_pilot/api/`)
- **[MODIFY]** `src/xpu_pilot/api/routes_hosts.py`：新增 `GET /api/hosts/{host_id}/telemetry` 与 `WS /api/hosts/ws/monitor`。
- **[MODIFY]** `src/xpu_pilot/api/routes_tasks_settings.py`：支持读写三级轮巡间隔设置。

### 3.4 Web 前端 (`web/src/`)
- **[MODIFY]** `web/src/api/client.ts`：补充遥测强类型定义与 API 方法。
- **[NEW]** `web/src/components/HostDetailCard.tsx`：单机实时资源监控详情卡片（GPU/NPU 监控与趋势线、加速卡计算进程表、主机资源监控、本地磁盘与 NFS/BeeGFS 网络存储、SSH 状态与活跃会话）。
- **[MODIFY]** `web/src/pages/HostsPage.tsx`：重构为紧凑主机列表 + 可固定多机实时监控看板（`localStorage` 持久化、页面可见性暂停、单列/双列切换）。
- **[MODIFY]** `web/src/pages/SettingsTasksPage.tsx`：新增三级轮巡间隔配置项。

## 4. Implementation Batches / Steps (分步实施拆解)

1. **Step 1**：完成 `docs/plans/0003-...` 与 `docs/progress/0003-...` 建档。
2. **Step 2**：扩展 `probe/schemas.py`、`nvidia.py`、`ascend.py` 并实现 `probe/telemetry.py`。
3. **Step 3**：更新 `global_settings.py`，实现 `HostMonitorService` 并接入 `AppContext`。
4. **Step 4**：新增 FastAPI `GET /api/hosts/{host_id}/telemetry`、`WS /api/hosts/ws/monitor` 与设置路由字段。
5. **Step 5**：实现 `HostDetailCard.tsx`，重构 `HostsPage.tsx` 为列表+固定看板，更新 `SettingsTasksPage.tsx` 并执行 `bun run --cwd web build`。
6. **Step 6**：编写全面自动化测试、同步 `docs/architecture.md` / `docs/requirements.md` / 变更日志并跑通全部门禁检查。

## 5. Verification Plan (验证方案)

### 5.1 Automated Tests
```bash
uv run ruff check src tests scripts
uv run pytest -v
uv run python scripts/doc_tracker.py check
bun run --cwd web build
```

### 5.2 Manual / End-to-End Verification
- 启动 `uv run xpu-pilot serve`，验证「节点与算力」页初始仅显示紧凑列表且无后台轮巡；点击展开与固定多张卡片后验证 3s / 10s / 90s 三级实时刷新；关闭/切页后验证轮巡立即停止。
