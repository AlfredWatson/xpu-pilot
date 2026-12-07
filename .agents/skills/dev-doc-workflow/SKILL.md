---
name: dev-doc-workflow
description: >-
  Standard workflow for planning features, tracking implementation progress, and recording
  every system modification in XPU-Pilot's docs/ system (docs/plans/, docs/progress/,
  docs/changes/). Activate whenever planning a feature/change, implementing a plan, or
  making any code/configuration/documentation modification in this repository.
---

# XPU-Pilot Development & Documentation Workflow

Follow this procedure to keep `docs/plans/`, `docs/progress/`, `docs/changes/`, and `docs/README.md` synchronized on every task.

## 1. When Planning a Feature or Modification

1. Check existing plans and recent changes first:
   ```bash
   uv run python scripts/doc_tracker.py status
   ```
2. Scaffold a new plan ID (`NNNN`) and its paired progress tracker:
   ```bash
   uv run python scripts/doc_tracker.py new-plan <kebab-slug> --title "<Concise Plan Title>"
   ```
   This creates:
   - `docs/plans/NNNN-<kebab-slug>.md`
   - `docs/progress/NNNN-<kebab-slug>.md`
   - A new indexed row in `docs/README.md`
3. Fill out `docs/plans/NNNN-<kebab-slug>.md` completely (Goal, Design Decisions, Proposed Changes by Component, Batches/Steps, and Verification Plan).
   - *Note for strict `/plan` mode*: If workspace writes are blocked until the user approves the review artifact, scaffold and write `docs/plans/NNNN-<kebab-slug>.md` immediately as **Step 0** once approval is granted, before modifying code.

## 2. During & After Implementing a Plan

1. Set `Status: In Progress` in `docs/plans/NNNN-<kebab-slug>.md`, `docs/progress/NNNN-<kebab-slug>.md`, and `docs/README.md`.
2. As each batch/step finishes, check off items (`- [x]`) in `docs/progress/NNNN-<kebab-slug>.md` and record:
   - Actual created/modified/deleted file paths;
   - Any deviations or implementation refinements compared to the plan;
   - Automated test & build verification outputs;
   - Follow-up TODOs or known constraints.
3. Once verified, mark `Status: Completed` across `docs/plans/NNNN-<kebab-slug>.md`, `docs/progress/NNNN-<kebab-slug>.md`, and `docs/README.md`.

## 3. On Every System Modification (With or Without a Plan)

Every repository modification (feature delivery, bugfix, refactor, schema/config update, tooling/docs update) requires a change record:

1. Scaffold today's change record and prepend it to `docs/changes/CHANGELOG.md`:
   ```bash
   uv run python scripts/doc_tracker.py new-change <kebab-slug> \
     --type <feat|fix|refactor|docs|test|chore> \
     --title "<One-line modification summary>" \
     --plan <NNNN>   # omit --plan if this was a direct small fix without a plan
   ```
2. Fill in `docs/changes/YYYY-MM-DD-NN-<kebab-slug>.md` with motivation, concrete changes, affected files, compatibility/migration notes, and verification results.
3. If modules, CLI commands, API routes, DB models, or configs changed, update `docs/architecture.md` accordingly.
4. Run final validation:
   ```bash
   uv run python scripts/doc_tracker.py check
   uv run ruff check src tests scripts
   uv run pytest -v
   ```
