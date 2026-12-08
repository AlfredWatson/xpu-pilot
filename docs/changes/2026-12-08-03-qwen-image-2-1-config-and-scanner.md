# Change 2026-12-08-03: 新增 Qwen/Qwen-Image-2.1 (vLLM-Omni Ascend 910B) 模型配置并支持 org/model 嵌套权重扫描

- **Change ID**: `2026-12-08-03`
- **Date**: `2026-12-08`
- **Type**: `feat` <!-- feat | fix | refactor | docs | test | chore -->
- **Related Plan / Progress**: 无（独立修改 / 未关联大型 Plan）

---

## 1. Summary & Motivation (修改摘要与原因)

将 `tmp/` 目录下的 5 个手动启停脚本（`start_qwen_image_2_1.sh`、`start_qwen_image_2_1_2npu.sh`、`start_qwen_image_2_1_4npu.sh`、`start_qwen_image_2_1_8npu.sh`、`stop_qwen_image_2_1.sh`）（任务完成，5个脚本已删除）转化为 XPU-Pilot 标准模型配置文件，并在远程主机 `BMS-JSMX-20260608` 上完成容器启动与服务就绪验证。同时增强模型权重扫描器以支持 `org/model` 二级命名空间目录与 `model_index.json`（Diffusers/vLLM-Omni 模型格式）。

## 2. Concrete Modifications (具体修改内容)

- **模型权重扫描器 (`src/xpu_pilot/models_hub/scanner.py`)**：
  - 除 `config.json` 外新增 `model_index.json` 作为有效模型目录标记；
  - 当一级子目录（如 `/data/models/Qwen`）本身不含直接模型标记或权重文件时，自动向下扫描二级子目录并返回 `org/model` 形式名称（如 `Qwen/Qwen-Image-2.1`）。
- **模型配置 (`configs/models/Qwen_Qwen-Image-2.1.yaml`)**：
  - 定义 `Qwen/Qwen-Image-2.1` 在 `ascend-910b` 平台下的 `1npu`、`2npu`、`4npu`、`4npu_slot2`（用于 8 卡双实例）四个 Profile；
  - 配置 `quay.io/ascend/vllm-omni:v0.32.0`、`--omni`、`--ulysses-degree` / `--ulysses-mode strict`、Ascend 环境变量与 `/usr/local/dcmi`、`/etc/ascend_install.info` 挂载，以及 `--privileged` 与 `ASCEND_RT_VISIBLE_DEVICES` 隔离。
- **单元测试 (`tests/test_scanner.py`)**：新增扁平目录与 `org/model` + `model_index.json` 嵌套目录扫描测试。

## 3. Affected Files (涉及文件清单)

- `src/xpu_pilot/models_hub/scanner.py` — 支持 `model_index.json` 与 `org/model` 二级权重目录扫描
- `configs/models/Qwen_Qwen-Image-2.1.yaml` — 新增 `Qwen/Qwen-Image-2.1` Ascend 910B 多规格启动配置
- `tests/test_scanner.py` — 新增权重扫描器单元测试

## 4. Compatibility & Migration Notes (兼容性与迁移说明)

完全向后兼容，无需迁移。原有单层权重目录扫描行为保持不变，仅在组织命名空间目录下额外识别二级模型目录。

## 5. Verification (验证记录)

- `uv run ruff check src tests scripts`：All checks passed!
- `uv run pytest -v`：17 passed in 0.62s
- `uv run python scripts/doc_tracker.py check`：Documentation consistency check PASSED
- 实机启动测试（`BMS-JSMX-20260608`）：`uv run xpu-pilot up Qwen/Qwen-Image-2.1 -P ascend-910b -p 4npu -H BMS-JSMX-20260608` 成功启动实例 `inst-70a5f320af`（容器 `xpu-Qwen-Qwen-Image-2-1-4npu-20af`），约 70s 后 `http://127.0.0.1:8091/health` 返回 HTTP 200，`http://127.0.0.1:8091/v1/models` 返回 `Qwen/Qwen-Image-2.1`，`xpu-pilot ps` 显示 `Container=running`、`Service=ready`。
