# Progress 0003: 多主机分级按需资源监控看板与主机列表交互重构

- **Plan ID**: `0003`
- **Paired Plan**: [0003-multi-host-resource-monitor.md](../plans/0003-multi-host-resource-monitor.md)
- **Status**: `Completed` <!-- Draft | Approved | In Progress | Completed | Superseded -->
- **Started At**: `2026-12-08`
- **Updated At**: `2026-12-08`
- **Related Changes**: [2026-12-08-06-multi-host-resource-monitor.md](../changes/2026-12-08-06-multi-host-resource-monitor.md)

---

## 1. Execution Checklist (实施进度清单)

- [x] **Step 1**: 归档 `0003` 实施计划与进度追踪文档
- [x] **Step 2**: 扩展 `probe/schemas.py`、`nvidia.py`、`ascend.py` 并实现 `probe/telemetry.py`
- [x] **Step 3**: 更新 `global_settings.py`，实现 `HostMonitorService` 并接入 `AppContext`
- [x] **Step 4**: 新增 FastAPI `GET /api/hosts/{host_id}/telemetry`、`WS /api/hosts/ws/monitor` 与设置路由字段
- [x] **Step 5**: 实现 `HostDetailCard.tsx`，重构 `HostsPage.tsx` 与 `SettingsTasksPage.tsx` 并构建前端产物
- [x] **Step 6**: 补充自动化单元测试与集成测试、更新架构文档与变更日志并跑通全部门禁检查

## 2. Delivered Artifacts & Modified Files (实际交付文件)

- 新增文件：
  - `src/xpu_pilot/probe/telemetry.py`
  - `src/xpu_pilot/services/host_monitor.py`
  - `web/src/components/HostDetailCard.tsx`
  - `tests/test_host_telemetry_and_monitor.py`
  - `docs/plans/0003-multi-host-resource-monitor.md`
  - `docs/progress/0003-multi-host-resource-monitor.md`
  - `docs/changes/2026-12-08-06-multi-host-resource-monitor.md`
- 修改文件：
  - `src/xpu_pilot/probe/schemas.py`
  - `src/xpu_pilot/probe/xpu/nvidia.py`
  - `src/xpu_pilot/probe/xpu/ascend.py`
  - `src/xpu_pilot/configs/global_settings.py`
  - `src/xpu_pilot/services/context.py`
  - `src/xpu_pilot/api/routes_hosts.py`
  - `src/xpu_pilot/api/routes_tasks_settings.py`
  - `web/src/api/client.ts`
  - `web/src/pages/HostsPage.tsx`
  - `web/src/pages/SettingsTasksPage.tsx`
  - `tests/test_docs_system.py`
  - `docs/architecture.md`
  - `docs/requirements.md`
  - `docs/README.md`
  - `docs/changes/CHANGELOG.md`

## 3. Deviations & Implementation Notes (与原计划的偏差及实现说明)

- 同步优化了 `tests/test_docs_system.py` 中对下一 Plan ID 的断言方式（由硬编码 `0003` 改为根据现有 `docs/plans/` 动态推算 `next_id`），保证新增 Plan 后测试长期有效。

## 4. Verification Results (验证结果)

| 检查项 | 执行命令 | 结果 |
| --- | --- | --- |
| Python 静态检查 | `uv run ruff check src tests scripts` | 通过 (`All checks passed!`) |
| 自动化单元测试 | `uv run pytest -v` | 通过 (`24 passed`) |
| 文档一致性检查 | `uv run python scripts/doc_tracker.py check` | 通过 |
| 前端构建校验 | `bun run --cwd web build` | 通过 (`tsc -b && vite build`) |

## 5. Follow-ups & Known Limitations (后续待办与已知限制)

- 无
