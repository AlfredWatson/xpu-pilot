# Change 2026-12-08-06: 新增多主机三级按需资源监控看板并重构主机列表与可固定详情卡片

- **Change ID**: `2026-12-08-06`
- **Date**: `2026-12-08`
- **Type**: `feat`
- **Related Plan / Progress**: [Plan 0003](../plans/0003-multi-host-resource-monitor.md) / [Progress 0003](../progress/0003-multi-host-resource-monitor.md)

---

## 1. Motivation & Context (修改原因)

1. 原「节点与算力」页面采用静态全展开卡片，主机数量增多后视图冗长，且缺乏实时 GPU/NPU 温度功耗、占卡计算进程明细（PID、用户名、显存、运行时长、启动命令）、主机 CPU/内存/网络速率、本地盘与 NFS/BeeGFS 等网络存储、以及 SSH 延迟与活跃会话监控。
2. 需要按不同资源的更新频率需求实施差异化轮巡（显卡/进程高频、主机/SSH 中频、磁盘/网络存储低频），并在未打开任何主机详情卡片时彻底停止后台轮巡，避免无谓的 SSH 通道与算力服务器开销。

## 2. Summary of Changes (具体变更内容)

- **后端探测与遥测采集 (`src/xpu_pilot/probe/`)**：
  - 扩展 `XPUDeviceInfo` 温度、功耗、显存利用率、风扇、健康度字段，并在 `schemas.py` 新增 `XPUProcessInfo`、`HostResourceTelemetry`、`StorageMountInfo`、`SSHSessionInfo`、`SSHConnectionTelemetry`、`HostTelemetrySnapshot` 等模型；
  - 增强 `NvidiaDetector` 与 `AscendDetector` 实时指标解析（温度、功耗、`AICore(%)`、健康度等）；
  - 新增 `src/xpu_pilot/probe/telemetry.py`，实现 `collect_fast_telemetry`、`collect_medium_telemetry`、`collect_slow_telemetry`，支持 Linux/麒麟与 macOS 本机采集、计算进程 `ps` 与容器短 ID 关联，以及基于 `/proc/mounts` + 单挂载点 3s 超时隔离的本地盘/NFS/BeeGFS 网络存储探测。
- **按需三级轮巡调度与配置 (`src/xpu_pilot/services/` & `configs/`)**：
  - `GlobalSettings` 新增 `monitor_fast_interval_sec`（默认 `3.0`）、`monitor_medium_interval_sec`（默认 `10.0`）、`monitor_slow_interval_sec`（默认 `90.0`）；
  - 新增 `HostMonitorService`（`src/xpu_pilot/services/host_monitor.py`），基于 WebSocket 订阅引用计数驱动各主机三级协程（单飞防重入，订阅归零即刻取消），并接入 `AppContext`。
- **FastAPI 接口 (`src/xpu_pilot/api/`)**：
  - `routes_hosts.py` 新增 `GET /api/hosts/{host_id}/telemetry` 与 `WS /api/hosts/ws/monitor`；
  - `routes_tasks_settings.py` 支持读写三级轮巡间隔配置。
- **Web 前端重构 (`web/src/`)**：
  - 新增 `web/src/components/HostDetailCard.tsx`，展示 GPU/NPU 实时监控与趋势线、可按卡过滤的加速卡计算进程表、主机资源监控、本地盘与网络存储（含独立刷新按钮与超时提示）、SSH RTT 与活跃会话/隧道；
  - 重构 `web/src/pages/HostsPage.tsx` 为「紧凑主机列表 + 点击展开详情 + 支持固定多张详情卡片 (`localStorage` 持久化)」，无卡片打开或页面隐藏时零轮巡；
  - `web/src/pages/SettingsTasksPage.tsx` 新增三级轮巡间隔设置项，并重新构建 `src/xpu_pilot/web_dist/`。

## 3. Affected Files (受影响文件)

- 新增：`src/xpu_pilot/probe/telemetry.py`、`src/xpu_pilot/services/host_monitor.py`、`web/src/components/HostDetailCard.tsx`、`tests/test_host_telemetry_and_monitor.py`
- 修改：`src/xpu_pilot/probe/schemas.py`、`src/xpu_pilot/probe/xpu/nvidia.py`、`src/xpu_pilot/probe/xpu/ascend.py`、`src/xpu_pilot/configs/global_settings.py`、`src/xpu_pilot/services/context.py`、`src/xpu_pilot/api/routes_hosts.py`、`src/xpu_pilot/api/routes_tasks_settings.py`、`web/src/api/client.ts`、`web/src/pages/HostsPage.tsx`、`web/src/pages/SettingsTasksPage.tsx`、`tests/test_docs_system.py`、`docs/architecture.md`、`docs/requirements.md`

## 4. Compatibility & Migration Notes (兼容性与迁移说明)

- 向后兼容现有 `HostProbeSnapshot`、`GlobalSettings` YAML（新增字段均有默认值）与 SQLite 数据库结构，无需手工迁移。

## 5. Verification (验证结果)

- `uv run ruff check src tests scripts`：全部通过
- `uv run pytest -v`：24/24 测试全部通过
- `uv run python scripts/doc_tracker.py check`：通过
- `bun run --cwd web build`：`tsc -b && vite build` 通过并输出至 `src/xpu_pilot/web_dist/`
