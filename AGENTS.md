---
description: Core repository guidelines, architecture invariants, and mandatory Plan -> Progress -> Change documentation workflow for all AI coding agents working on XPU-Pilot.
---

# AGENTS.md — XPU-Pilot Agent Development Constitution

Welcome to **XPU-Pilot**, a cross-platform Docker model deployment and inference service management client (Local Web Console + CLI) supporting local machines and agentless remote SSH hosts across heterogeneous compute (NVIDIA GPU, Huawei Ascend NPU, CPU) and OS environments (Linux, Kylin OS / 麒麟, macOS, Windows).

Every AI coding agent (Antigravity, Claude Code, Codex, Cursor, Windsurf, Copilot, etc.) operating in this repository **MUST** follow the rules in this file.

---

## 1. Mandatory Development & Documentation Lifecycle (强制文档闭环规范)

All work in this repository follows a strict **Plan → Progress → Change Log** lifecycle persisted under `docs/`. **Never rely solely on ephemeral chat messages or external IDE scratch/artifact directories**—all plans, implementation progress, and modification records must live inside Git under `docs/`.

### Rule 1: Persist Every Feature / Modification Plan (`docs/plans/`)
Whenever you create or revise a plan to add, modify, or refactor system functionality:
1. Save the plan in `docs/plans/NNNN-<slug>.md` (4-digit zero-padded sequential ID, lowercase kebab-case slug, e.g., `0003-cli-model-pull-and-tunnel.md`) following [plan-template.md](docs/templates/plan-template.md).
2. Register or update the entry in the **Plans & Progress Registry** table in [docs/README.md](docs/README.md).
3. **IDE `/plan` Mode Compatibility**:
   - If your host environment's `/plan` mode restricts workspace edits before user approval, draft the user-facing review artifact first, and **immediately upon approval (as Step 0 before writing any code)** copy/persist the approved plan into `docs/plans/NNNN-<slug>.md` and register it in `docs/README.md`.
   - Whenever a plan changes mid-flight, update `docs/plans/NNNN-<slug>.md` to keep it authoritative.

### Rule 2: Persist Implementation Progress (`docs/progress/`)
Whenever you implement an approved plan (`docs/plans/NNNN-<slug>.md`):
1. Create and maintain the paired 1-to-1 progress file `docs/progress/NNNN-<slug>.md` (using the **exact same `NNNN-<slug>`** basename) following [progress-template.md](docs/templates/progress-template.md).
2. Update `docs/progress/NNNN-<slug>.md` as batches/tasks complete (and before finishing your final turn) with:
   - Step/batch completion checklist (`[x]` / `[ ]`);
   - Concrete files created, modified, or deleted;
   - Any design adjustments or deviations from the original plan and why;
   - Exact verification commands run and their results;
   - Known limitations or follow-up TODOs.
3. Update the `Status` field (`Draft` → `Approved` → `In Progress` → `Completed`) in `docs/plans/NNNN-<slug>.md`, `docs/progress/NNNN-<slug>.md`, and [docs/README.md](docs/README.md).

### Rule 3: Record Every System Modification (`docs/changes/`)
**Every** modification to the repository—whether completing a full `NNNN` plan, fixing a bug, refactoring code, adjusting schemas/configs, or updating tooling/docs (even small standalone edits that did not require a formal plan)—**MUST** be logged before finishing the task:
1. Create a change record `docs/changes/YYYY-MM-DD-NN-<slug>.md` (`NN` is the 2-digit daily sequence `01`, `02`, ...) following [change-template.md](docs/templates/change-template.md).
2. Prepend a summary row/entry to the top of [docs/changes/CHANGELOG.md](docs/changes/CHANGELOG.md) (reverse-chronological order), linking the change file and any associated `NNNN` Plan/Progress.
3. If the change adds/alters modules, CLI commands, API endpoints, database tables, or configuration schemas, update [docs/architecture.md](docs/architecture.md) (and [docs/requirements.md](docs/requirements.md) if product requirements evolved) in the same session.

### Quick Scaffolding & Validation CLI
Use [scripts/doc_tracker.py](scripts/doc_tracker.py) to scaffold IDs without manual numbering mistakes and validate consistency:
```bash
# Inspect current plans, progress status, and recent changes
uv run python scripts/doc_tracker.py status

# Allocate next NNNN plan + paired progress file + docs/README.md index row
uv run python scripts/doc_tracker.py new-plan <slug> --title "<Plan Title>"

# Allocate today's YYYY-MM-DD-NN change record + prepend to docs/changes/CHANGELOG.md
uv run python scripts/doc_tracker.py new-change <slug> --type <feat|fix|refactor|docs|test|chore> --title "<Summary>" [--plan NNNN]

# Validate all plan/progress/change cross-references (also enforced in pytest!)
uv run python scripts/doc_tracker.py check
```

---

## 2. Read-First Documentation Map

Before exploring the entire codebase from scratch, read these canonical docs in `docs/`:
1. [docs/README.md](docs/README.md) — Documentation hub, workflow overview, and full registry of past/active Plans & Progress.
2. [docs/architecture.md](docs/architecture.md) — Ground-truth module map, data models, API routes, CLI commands, and extension guides.
3. [docs/changes/CHANGELOG.md](docs/changes/CHANGELOG.md) — Chronological ledger of recent modifications to understand latest system changes.
4. [docs/requirements.md](docs/requirements.md) — Product requirements specification and user workflow baseline.

---

## 3. Tech Stack & Toolchain Conventions

| Layer | Stack & Tooling | Key Rules |
| --- | --- | --- |
| **Python Backend & CLI** | Python `>=3.11` (dev `.python-version` is `3.14`), managed with **`uv`** (`pyproject.toml` + `uv.lock`, `hatchling` build) | Always run Python tools via `uv run ...` (never bare global `pip` or system `python`). Keep code compatible with Python 3.11+ so enterprise Linux / Kylin servers can run it. |
| **Web Framework & Async** | `FastAPI`, `uvicorn`, `SQLAlchemy[asyncio]` + `aiosqlite`, `asyncssh`, `httpx[socks]` | Keep I/O non-blocking (`async`/`await`). Route all host operations through `HostExecutor` (`LocalExecutor` / `SSHExecutor`). |
| **Config & YAML** | `Pydantic v2`, `ruamel.yaml` | Use `ruamel.yaml` round-trip mode for `./configs/models/*.yaml` and `./configs/settings.yaml` so user comments and formatting are preserved on UI edits. |
| **Web Console (`web/`)** | `React 19`, `TypeScript ~5.7`, `Vite 6`, `Tailwind CSS v4`, `lucide-react`, managed with **`bun`** (`web/bun.lock`) | Production build outputs directly to `src/xpu_pilot/web_dist/` (served by FastAPI). **Rebuild `web/` whenever `web/src/` changes.** |
| **Linting & Testing** | `ruff` (line-length `110`, rules `E,F,I,UP,B`), `pytest`, `pytest-asyncio`, `respx` | Every code or doc change must pass `ruff check`, `pytest`, and `doc_tracker.py check`. |

---

## 4. Core Architectural Invariants (关键架构约束)

Do **not** violate these invariants when modifying XPU-Pilot:

1. **Agentless Remote Execution (`HostExecutor`)**:
   - Remote servers must remain zero-intrusion (no custom remote daemon). All remote probing, Docker commands, file transfers, log streaming, and port checks go through `src/xpu_pilot/executors/ssh.py` (`SSHExecutor`) sharing the `HostExecutor` protocol with `LocalExecutor`.
   - Large transfers (OCI image archives, model weights) must preserve `.part` resumable upload + atomic rename and pre-flight remote disk free-space checks.
2. **Cross-Architecture Image Safety**:
   - Local fallback pulls in `src/xpu_pilot/oci/puller.py` and `src/xpu_pilot/pipelines/image_fallback.py` **must always resolve and pass the target host's probed OCI platform** (`linux/amd64`, `linux/arm64`, etc.), never the control machine's `uname` (e.g., `Darwin arm64`), and cache archives as `<repo>__<tag>__<os>_<arch>.tar.gz` under `./resources/images/`.
   - Respect independent cleanup switches: `remote_cleanup_image_archive` (host override > global default `true`) and `local_cleanup_image_archive` (global default `false`).
3. **Inference Engine Classification & XPU Extensibility**:
   - In `src/xpu_pilot/probe/docker_prober.py`, specific engine rules such as `vllm-ascend` **must match before** prefix substrings like `vllm`, and user overrides in SQLite `ImageEngineTag` always take precedence over auto-detected labels.
   - New accelerator vendors (e.g., Hygon DCU, Cambricon MLU) must plug into `src/xpu_pilot/probe/xpu/` via `XPUDetector` + `register_xpu_detector(...)` and corresponding device-flag rendering in `src/xpu_pilot/configs/renderer.py`.
4. **Managed Container Safety Boundary & Log Archiving**:
   - Every container launched by XPU-Pilot must carry `--label xpu-pilot.managed=true` (plus `xpu-pilot.instance_id`, `xpu-pilot.model`, `xpu-pilot.profile`).
   - Lifecycle mutations (`stop`, `start`, `restart`, `delete`) in `ContainerManager` **only** operate on `xpu-pilot` managed containers—never mutate unmanaged host containers (unmanaged containers are read-only for port/XPU conflict preflight).
   - **Pre-delete & abnormal-exit log archival**: `delete_container` and crash/OOM reconciliation must archive container logs to `./logs/containers/` before `docker rm -f`.
5. **Credential Encryption & Secret Redaction**:
   - Never store plaintext passwords, SSH passphrases, registry passwords, or Hub/Web tokens in YAML or SQLite. Always encrypt via `SecretBox` (`src/xpu_pilot/core/crypto.py`) and register sensitive values with `get_redactor().register(...)` (`src/xpu_pilot/core/logging.py`) so `./logs/app.log` and task logs remain redacted.

---

## 5. Verification Checklist Before Completing Any Task

Run and verify all applicable checks before reporting completion:

```bash
# 1. Python lint & static checks
uv run ruff check src tests scripts

# 2. Full automated test suite (includes documentation system integrity check)
uv run pytest -v

# 3. Documentation tracker consistency check
uv run python scripts/doc_tracker.py check

# 4. Frontend TypeScript typecheck & Vite bundle build (required if web/ was touched)
bun run --cwd web build
```
