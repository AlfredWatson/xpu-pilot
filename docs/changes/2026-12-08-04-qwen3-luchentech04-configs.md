# Change 2026-12-08-04: 新增 Qwen3.8-27B-FP8、Qwen3-Embedding-8B、Qwen3-Reranker-0.6B (CUDA vLLM) 模型配置

- **Change ID**: `2026-12-08-04`
- **Date**: `2026-12-08`
- **Type**: `feat` <!-- feat | fix | refactor | docs | test | chore -->
- **Related Plan / Progress**: 无（独立修改 / 未关联大型 Plan）

---

## 1. Summary & Motivation (修改摘要与原因)

将 `tmp/` 下针对 `luchentech-04`（NVIDIA H20 CUDA）的系列启动脚本及 `docker-compose.yml` 参考参数转化为 XPU-Pilot 标准模型配置文件，并在 `luchentech-04`（GPU 0）完成三服务同卡共部署与端到端推理验证。

## 2. Concrete Modifications (具体修改内容)

- **新增 Chat / Agent 模型配置 (`configs/models/Qwen_Qwen3.8-27B-FP8.yaml`)**：
  - 使用 `vllm/vllm-openai:v0.28.0`，提供 `agent`（262K 上下文、`0.55` 显存占比、开启 `qwen3_xml` 工具调用，端口 `30018`）与 `chat`（8K 上下文、`0.90` 显存占比，端口 `30018`）两个 Profile。
- **新增 Embedding 模型配置 (`configs/models/Qwen_Qwen3-Embedding-8B.yaml`)**：
  - 提供 `default`（`0.25` 显存占比，端口 `31995`）与 `standalone`（`0.90` 显存占比）两个 Profile，启用 `--runner pooling --convert embed`。
- **新增 Reranker 模型配置 (`configs/models/Qwen_Qwen3-Reranker-0.6B.yaml`)**：
  - 提供 `default`（`0.08` 显存占比，端口 `30019`）与 `standalone`（`0.50` 显存占比）两个 Profile，配置 `Qwen3ForSequenceClassification` `--hf-overrides` 与 `chat_template.jinja`。
- **主机配置调整**：为 `luchentech-04` 的 `model_root_dirs` 补充 `/home/shared/Qwen`，并导入本地离线镜像 `/home/haojifei/dev_resources/vllm-v0.28.0-linux-amd64.tar`。

## 3. Affected Files (涉及文件清单)

- `configs/models/Qwen_Qwen3.8-27B-FP8.yaml` — 新增 Qwen3.8-27B-FP8 CUDA 配置
- `configs/models/Qwen_Qwen3-Embedding-8B.yaml` — 新增 Qwen3-Embedding-8B CUDA 配置
- `configs/models/Qwen_Qwen3-Reranker-0.6B.yaml` — 新增 Qwen3-Reranker-0.6B CUDA 配置

## 4. Compatibility & Migration Notes (兼容性与迁移说明)

完全向后兼容，无需迁移。

## 5. Verification (验证记录)

- `uv run ruff check src tests scripts`：All checks passed!
- `uv run pytest -v`：17 passed
- `uv run python scripts/doc_tracker.py check`：Documentation consistency check PASSED
- `luchentech-04` 实机部署与推理测试（GPU 0）：
  - `Qwen/Qwen3.8-27B-FP8` (`agent`, `inst-fb688254b4`, 端口 `30018`)：`/health` HTTP 200，`/v1/chat/completions` 返回 `推理成功`；
  - `Qwen/Qwen3-Embedding-8B` (`default`, `inst-a0291d4290`, 端口 `31995`)：`/health` HTTP 200，`/v1/embeddings` 返回 2 条 4096 维向量；
  - `Qwen/Qwen3-Reranker-0.6B` (`default`, `inst-23295fa43c`, 端口 `30019`)：`/health` HTTP 200，`/v1/rerank` 返回排序结果 `[(1, 0.9986), (0, 0.0002)]`。
