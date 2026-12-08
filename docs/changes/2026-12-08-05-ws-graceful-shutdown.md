# Change 2026-12-08-05: 修复 WebSocket 长连接阻塞导致 Ctrl+C 退出卡死的问题

- **Change ID**: `2026-12-08-05`
- **Date**: `2026-12-08`
- **Type**: `fix`
- **Related Plan / Progress**: 无（独立 Bug 修复 / 未关联大型 Plan）

---

## 1. Summary & Motivation (修改摘要与原因)

在 Web UI 打开期间通过 `Ctrl+C` 关闭 `xpu-pilot serve` 时，Uvicorn 会停在 `Waiting for background tasks to complete. (CTRL+C to force quit)` 并长期/无限阻塞。

根因是：
1. `/api/ws/events` 仅阻塞在 `await q.get()` 等待任务队列事件，`/api/containers/ws/{instance_id}/logs` 仅阻塞在 `stream_logs(..., follow=True)`，两者均未并发监听 `websocket.receive()`，无法感知客户端断开或 Uvicorn 停服发送的关闭帧；
2. `uvicorn.run(...)` 未配置 `timeout_graceful_shutdown`（默认 `None` 无限等待），导致任一长连接或流式请求未结束时无法超时继续执行 `lifespan` 清理。

## 2. Concrete Modifications (具体修改内容)

- **WebSocket 断开并发监听辅助工具 (`src/xpu_pilot/api/ws_utils.py`)**：新增 `run_until_ws_disconnect(websocket, coro)`，通过 `anyio.create_task_group()` 并发运行业务协程与 `websocket.receive()` 断开监听，任一端结束或断开即取消另一端并退出。
- **事件与日志 WebSocket 路由 (`routes_tasks_settings.py`, `routes_containers.py`)**：`ws_events` 与 `ws_container_logs` 接入 `run_until_ws_disconnect`，断开时立即释放订阅队列和日志流。
- **Uvicorn 优雅停服超时 (`src/xpu_pilot/cli/app.py`)**：`serve` 命令中为 `uvicorn.run(...)` 配置 `timeout_graceful_shutdown=3` 作为兜底，超时后自动取消残留请求任务并进入 `AppContext.close()`。
- **自动化测试 (`tests/test_container_lifecycle_and_api.py`)**：新增 `test_ws_events_exits_cleanly_on_disconnect` 与 `test_ws_container_logs_exits_cleanly_on_disconnect`，验证连接断开后处理器立即退出且正确清理订阅。

## 3. Affected Files (涉及文件清单)

- `src/xpu_pilot/api/ws_utils.py` — 新增 WebSocket 断开并发监听辅助函数 `run_until_ws_disconnect`
- `src/xpu_pilot/api/routes_tasks_settings.py` — `ws_events` 接入 `run_until_ws_disconnect`
- `src/xpu_pilot/api/routes_containers.py` — `ws_container_logs` 接入 `run_until_ws_disconnect`
- `src/xpu_pilot/cli/app.py` — `uvicorn.run` 增加 `timeout_graceful_shutdown=3`
- `tests/test_container_lifecycle_and_api.py` — 新增 WebSocket 断开退出测试

## 4. Compatibility & Migration Notes (兼容性与迁移说明)

完全向后兼容，无配置文件格式、SQLite 表结构或 API/CLI 参数破坏性变更。

## 5. Verification (验证记录)

- `uv run ruff check src tests scripts`：All checks passed!
- `uv run pytest -v`：19 passed (含新增 2 个 WebSocket 断开测试及文档完整性校验)
- `uv run python scripts/doc_tracker.py check`：通过
