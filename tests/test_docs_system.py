"""Automated tests for the repository's AGENTS.md & Plan/Progress/Change documentation system."""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "doc_tracker.py"


def _load_doc_tracker():
    spec = importlib.util.spec_from_file_location("doc_tracker", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_repository_documentation_integrity() -> None:
    """Guardrail test: enforces that the live repo's plans, progress docs, and changelog stay synced."""
    tracker = _load_doc_tracker()
    errors = tracker.validate_docs_system(REPO_ROOT)
    assert errors == [], "Documentation system violations found:\n" + "\n".join(errors)


def test_scaffold_new_plan_and_change_in_sandbox(tmp_path: Path) -> None:
    """Verify new-plan, new-change, and validation checks work end-to-end on a sandboxed copy."""
    tracker = _load_doc_tracker()

    for rel_file in ("AGENTS.md", "CLAUDE.md", "README.md"):
        shutil.copy2(REPO_ROOT / rel_file, tmp_path / rel_file)
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")

    assert tracker.validate_docs_system(tmp_path) == []

    # 1. Scaffold next Plan + Progress dynamically
    existing_nums = [
        int(m.group(1))
        for p in (tmp_path / "docs" / "plans").glob("*.md")
        if (m := tracker.PLAN_FILE_RE.match(p.name))
    ]
    next_id = f"{(max(existing_nums) + 1) if existing_nums else 1:04d}"

    plan_path, prog_path = tracker.scaffold_new_plan(
        tmp_path,
        slug="cli-tunnel-and-model-pull",
        title="补齐 CLI 模型拉取与 SSH 隧道子命令",
        status="In Progress",
        today="2026-12-09",
    )
    assert plan_path.name == f"{next_id}-cli-tunnel-and-model-pull.md"
    assert prog_path.name == f"{next_id}-cli-tunnel-and-model-pull.md"
    assert tracker.validate_docs_system(tmp_path) == []

    # 2. If marked Completed while leaving '- [ ]' unchecked, validation must catch it
    plan_path.write_text(
        plan_path.read_text(encoding="utf-8").replace("`In Progress`", "`Completed`"),
        encoding="utf-8",
    )
    prog_path.write_text(
        prog_path.read_text(encoding="utf-8").replace("`In Progress`", "`Completed`"),
        encoding="utf-8",
    )
    readme_path = tmp_path / "docs" / "README.md"
    readme_path.write_text(
        readme_path.read_text(encoding="utf-8").replace("`In Progress`", "`Completed`"),
        encoding="utf-8",
    )
    errs = tracker.validate_docs_system(tmp_path)
    assert any("unchecked '- [ ]'" in e for e in errs)

    # 3. Check off all items -> validation passes again
    prog_path.write_text(
        prog_path.read_text(encoding="utf-8").replace("- [ ]", "- [x]"),
        encoding="utf-8",
    )
    assert tracker.validate_docs_system(tmp_path) == []

    # 4. Scaffold two change records on the same day (one linked to next_id, one standalone fix)
    chg1 = tracker.scaffold_new_change(
        tmp_path,
        slug="add-cli-tunnel-cmd",
        change_type="feat",
        title="新增 xpu-pilot tunnel 与 model pull CLI 子命令",
        plan_id=next_id,
        today="2026-12-09",
    )
    chg2 = tracker.scaffold_new_change(
        tmp_path,
        slug="fix-ssh-timeout-msg",
        change_type="fix",
        title="优化 SSH 连接超时错误提示",
        plan_id=None,
        today="2026-12-09",
    )
    assert chg1.name == "2026-12-09-01-add-cli-tunnel-cmd.md"
    assert chg2.name == "2026-12-09-02-fix-ssh-timeout-msg.md"
    assert tracker.validate_docs_system(tmp_path) == []

    # Ensure reverse-chronological ordering in CHANGELOG.md (02 appears before 01)
    changelog = (tmp_path / "docs" / "changes" / "CHANGELOG.md").read_text(encoding="utf-8")
    assert changelog.index("2026-12-09-02") < changelog.index("2026-12-09-01")

    with pytest.raises(ValueError, match="Invalid slug"):
        tracker.scaffold_new_plan(tmp_path, slug="Bad_Slug!", title="Invalid")
