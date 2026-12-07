# Progress 0001: XPU-Pilot 核心系统工程落地（Phase 1 + Phase 2）

- **Plan ID**: `0001`
- **Paired Plan**: [0001-phase1-phase2-core-system.md](../plans/0001-phase1-phase2-core-system.md)
- **Status**: `Completed`
- **Started At**: `2026-12-08`
- **Updated At**: `2026-12-08`
- **Related Changes**: [2026-12-08-01-initial-core-implementation.md](../changes/2026-12-08-01-initial-core-implementation.md)

---

## 1. Execution Checklist (实施进度清单)

- [x] **Step 1**: 搭建工程脚手架、存储与脱敏日志核心（`pyproject.toml`、`core/`、`configs/global_settings.py`、`db/`）
- [x] **Step 2**: 实现 `~/.ssh/config` 解析与统一执行器（`ssh/config_parser.py`、`executors/local.py`、`executors/ssh.py`）
- [x] **Step 3**: 实现多平台（Linux / 银河麒麟 / macOS / Windows）与异构 XPU（NVIDIA / 昇腾 Ascend）/ 推理镜像探测引擎（`probe/`）
- [x] **Step 4**: 实现 YAML 多 Profile 配置双向读写与设备挂载命令渲染器（`configs/model_schema.py`、`manager.py`、`renderer.py`）
- [x] **Step 5**: 实现跨架构 OCI Registry v2 直拉归档、远端镜像回退流水线与 ModelScope/HF 权重分发（`tasks/`、`oci/`、`pipelines/`、`models_hub/`）
- [x] **Step 6**: 实现容器生命周期管控、删除前自动归档日志、`/health` 就绪轮询、SSH 端口隧道、Playground、FastAPI 与 CLI（`services/`、`api/`、`cli/`）
- [x] **Step 7**: 构建 React + TypeScript + Tailwind CSS Web 控制台并完成全量测试与打包校验（`web/`、`tests/`）

---

## 2. Delivered Artifacts & Modified Files (实际交付文件)

- **工程配置**：`pyproject.toml`、`uv.lock`、`.gitignore`（并移除占位 `main.py`）
- **后端与 CLI 源码（`src/xpu_pilot/`）**：
  - `core/`：`paths.py`、`crypto.py`、`logging.py`
  - `configs/`：`global_settings.py`、`model_schema.py`、`manager.py`、`renderer.py`
  - `db/`：`models.py`、`session.py`
  - `ssh/`：`config_parser.py`
  - `executors/`：`base.py`、`local.py`、`ssh.py`
  - `probe/`：`schemas.py`、`system_prober.py`、`docker_prober.py`、`xpu/base.py`、`xpu/nvidia.py`、`xpu/ascend.py`、`xpu/registry.py`
  - `oci/` & `pipelines/`：`oci/puller.py`、`pipelines/image_fallback.py`
  - `models_hub/`：`scanner.py`、`downloader.py`、`pipeline.py`
  - `tasks/`：`engine.py`
  - `services/`：`context.py`、`host_service.py`、`container_manager.py`、`readiness_poller.py`、`tunnel_manager.py`、`playground.py`
  - `api/`：`app.py`、`routes_hosts.py`、`routes_assets.py`、`routes_configs.py`、`routes_containers.py`、`routes_playground.py`、`routes_tasks_settings.py`
  - `cli/`：`app.py`
- **前端工程（`web/`）**：
  - `package.json`、`bun.lock`、`vite.config.ts`、`tsconfig.json`、`index.html`
  - `src/api/client.ts`、`src/App.tsx`
  - `src/pages/`：`HostsPage.tsx`、`AssetsPage.tsx`、`ConfigsPage.tsx`、`InstancesPage.tsx`、`PlaygroundPage.tsx`、`SettingsTasksPage.tsx`
- **自动化测试（`tests/`）**：
  - `test_ssh_and_crypto.py`、`test_yaml_configs.py`、`test_probers.py`、`test_oci_and_fallback.py`、`test_container_lifecycle_and_api.py`

---

## 3. Deviations & Implementation Notes (与原计划的偏差及实现说明)

1. **API 与 CLI 模块聚合简化**：
   - 原计划将 FastAPI 路由拆分为 8 个文件，实施时将镜像与模型权重路由聚合为高内聚的 `routes_assets.py`，将任务与全局设置路由聚合为 `routes_tasks_settings.py`（共 6 个路由模块），接口功能完全一致。
   - CLI 集中在单文件 `src/xpu_pilot/cli/app.py`（382 行）以便维护；首批实现了 `serve`、`host (scan-ssh/list/add/probe)`、`image (list/tag-engine)`、`model list`、`config list`、`up`、`ps`、`stop/start/restart/rm`、`logs`（权重下载/同步与 SSH 隧道已在后端 API 与 Web 控制台完整提供）。
2. **前端包管理器切换为 `bun`**：
   - 本机环境下 `bun install --cwd web && bun run --cwd web build` 相比 `npm` 依赖解析更快且更稳定，已生成 `web/bun.lock` 并完成构建产物输出至 `src/xpu_pilot/web_dist/`。
3. **SQLAlchemy Async 依赖显式声明**：
   - `pyproject.toml` 中使用 `sqlalchemy[asyncio]>=2.0.36` 确保 `greenlet` 在 Python 3.14 环境下自动安装。

---

## 4. Verification Results (验证结果)

| 检查项 | 执行命令 | 结果 |
| --- | --- | --- |
| Python 静态检查 | `uv run ruff check src tests` | 通过（0 错误 / 0 告警） |
| 自动化单元测试 | `uv run pytest -v` | **14 / 14 全部通过**（耗时 < 1s） |
| CLI 入口烟雾校验 | `uv run xpu-pilot --help` | 通过 |
| 前端构建校验 | `bun run --cwd web build` (`tsc -b && vite build`) | 通过（输出至 `src/xpu_pilot/web_dist/`） |

---

## 5. Follow-ups & Known Limitations (后续待办与已知限制)

- CLI 侧后续可按需补齐 `xpu-pilot model pull`、`xpu-pilot model sync`、`xpu-pilot config show <model>` 与 `xpu-pilot tunnel <instance>` 子命令，直接复用 `models_hub` 与 `SSHTunnelManager` 已有服务层。
- Phase 3 可继续扩展海光 DCU、寒武纪 MLU 等国产加速卡 `XPUDetector` 插件。
