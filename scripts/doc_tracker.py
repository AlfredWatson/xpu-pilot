#!/usr/bin/env python3
"""Documentation lifecycle scaffolding and consistency checker for XPU-Pilot.

Manages the 3-pillar repository documentation workflow required by AGENTS.md:
1. Plans:    docs/plans/NNNN-<slug>.md (+ docs/README.md registry table)
2. Progress: docs/progress/NNNN-<slug>.md (1-to-1 paired with plans)
3. Changes:  docs/changes/YYYY-MM-DD-NN-<slug>.md (+ docs/changes/CHANGELOG.md)
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

VALID_PLAN_STATUSES = {"Draft", "Approved", "In Progress", "Completed", "Superseded"}
VALID_CHANGE_TYPES = {"feat", "fix", "refactor", "docs", "test", "chore"}

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PLAN_FILE_RE = re.compile(r"^(\d{4})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")
CHANGE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}-\d{2})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")

PLANS_START_MARKER = "<!-- PLANS_TABLE_START -->"
PLANS_END_MARKER = "<!-- PLANS_TABLE_END -->"
CHANGELOG_START_MARKER = "<!-- CHANGELOG_TABLE_START -->"
CHANGELOG_END_MARKER = "<!-- CHANGELOG_TABLE_END -->"


def default_repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _extract_field(text: str, label: str) -> str | None:
    pattern = re.compile(rf"^-\s+\*\*{re.escape(label)}\*\*:\s*`([^`]+)`", re.MULTILINE)
    match = pattern.search(text)
    return match.group(1).strip() if match else None


def _extract_heading_title(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            raw = line[2:].strip()
            return raw.split(":", 1)[1].strip() if ":" in raw else raw
    return "Untitled"


def _validate_slug(slug: str) -> None:
    if not SLUG_RE.match(slug):
        raise ValueError(
            f"Invalid slug '{slug}': must be lowercase kebab-case alphanumeric (e.g. 'add-dcu-prober')."
        )


def _render_template(template_text: str, replacements: dict[str, str]) -> str:
    rendered = template_text
    for key, val in replacements.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", val)
    return rendered


def scaffold_new_plan(
    root: Path,
    *,
    slug: str,
    title: str,
    status: str = "Draft",
    today: str | None = None,
) -> tuple[Path, Path]:
    """Allocate next NNNN plan + paired progress file and register in docs/README.md."""
    _validate_slug(slug)
    if status not in VALID_PLAN_STATUSES:
        raise ValueError(f"Invalid plan status '{status}'. Expected one of {sorted(VALID_PLAN_STATUSES)}.")

    date_str = today or date.today().isoformat()
    docs_dir = root / "docs"
    plans_dir = docs_dir / "plans"
    progress_dir = docs_dir / "progress"
    plans_dir.mkdir(parents=True, exist_ok=True)
    progress_dir.mkdir(parents=True, exist_ok=True)

    existing_ids: list[int] = []
    for file in plans_dir.glob("*.md"):
        m = PLAN_FILE_RE.match(file.name)
        if m:
            existing_ids.append(int(m.group(1)))

    next_num = (max(existing_ids) + 1) if existing_ids else 1
    plan_id = f"{next_num:04d}"
    filename = f"{plan_id}-{slug}.md"

    plan_tpl = (docs_dir / "templates" / "plan-template.md").read_text(encoding="utf-8")
    prog_tpl = (docs_dir / "templates" / "progress-template.md").read_text(encoding="utf-8")

    replacements = {
        "PLAN_ID": plan_id,
        "SLUG": slug,
        "TITLE": title,
        "DATE": date_str,
    }
    plan_content = _render_template(plan_tpl, replacements).replace(
        "- **Status**: `Draft`", f"- **Status**: `{status}`", 1
    )
    prog_content = _render_template(prog_tpl, replacements).replace(
        "- **Status**: `Draft`", f"- **Status**: `{status}`", 1
    )

    plan_path = plans_dir / filename
    prog_path = progress_dir / filename
    plan_path.write_text(plan_content, encoding="utf-8")
    prog_path.write_text(prog_content, encoding="utf-8")

    readme_path = docs_dir / "README.md"
    readme_text = readme_path.read_text(encoding="utf-8")
    if PLANS_START_MARKER not in readme_text or PLANS_END_MARKER not in readme_text:
        raise RuntimeError("docs/README.md is missing PLANS_TABLE_START / PLANS_TABLE_END markers.")

    new_row = (
        f"| `{plan_id}` | {title} | `{status}` | {date_str} "
        f"| [{filename}](plans/{filename}) | [{filename}](progress/{filename}) |"
    )
    updated_readme = readme_text.replace(PLANS_END_MARKER, f"{new_row}\n{PLANS_END_MARKER}", 1)
    readme_path.write_text(updated_readme, encoding="utf-8")
    return plan_path, prog_path


def scaffold_new_change(
    root: Path,
    *,
    slug: str,
    change_type: str,
    title: str,
    plan_id: str | None = None,
    today: str | None = None,
) -> Path:
    """Allocate next daily YYYY-MM-DD-NN change record and prepend to docs/changes/CHANGELOG.md."""
    _validate_slug(slug)
    if change_type not in VALID_CHANGE_TYPES:
        raise ValueError(f"Invalid change type '{change_type}'. Expected one of {sorted(VALID_CHANGE_TYPES)}.")

    date_str = today or date.today().isoformat()
    docs_dir = root / "docs"
    changes_dir = docs_dir / "changes"
    changes_dir.mkdir(parents=True, exist_ok=True)

    daily_seqs: list[int] = []
    for file in changes_dir.glob(f"{date_str}-*.md"):
        m = CHANGE_FILE_RE.match(file.name)
        if m:
            seq_str = m.group(1).rsplit("-", 1)[-1]
            daily_seqs.append(int(seq_str))

    next_seq = (max(daily_seqs) + 1) if daily_seqs else 1
    change_id = f"{date_str}-{next_seq:02d}"
    filename = f"{change_id}-{slug}.md"

    plan_detail_link = "无（独立修改 / 未关联大型 Plan）"
    plan_table_cell = "-"
    if plan_id:
        norm_id = f"{int(plan_id):04d}" if plan_id.isdigit() else plan_id
        matches = list((docs_dir / "plans").glob(f"{norm_id}-*.md"))
        if not matches:
            raise ValueError(f"Referenced plan '{norm_id}' does not exist under docs/plans/.")
        plan_filename = matches[0].name
        plan_detail_link = (
            f"[Plan {norm_id}](../plans/{plan_filename}) / "
            f"[Progress {norm_id}](../progress/{plan_filename})"
        )
        plan_table_cell = f"[`{norm_id}`](../plans/{plan_filename})"

    change_tpl = (docs_dir / "templates" / "change-template.md").read_text(encoding="utf-8")
    change_content = _render_template(
        change_tpl,
        {
            "CHANGE_ID": change_id,
            "TITLE": title,
            "DATE": date_str,
            "TYPE": change_type,
            "PLAN_LINK": plan_detail_link,
        },
    )

    change_path = changes_dir / filename
    change_path.write_text(change_content, encoding="utf-8")

    changelog_path = changes_dir / "CHANGELOG.md"
    changelog_text = changelog_path.read_text(encoding="utf-8")
    if CHANGELOG_START_MARKER not in changelog_text or CHANGELOG_END_MARKER not in changelog_text:
        raise RuntimeError("docs/changes/CHANGELOG.md is missing CHANGELOG_TABLE markers.")

    before, rest = changelog_text.split(CHANGELOG_START_MARKER, 1)
    table_block, after = rest.split(CHANGELOG_END_MARKER, 1)
    lines = [ln for ln in table_block.strip("\n").splitlines() if ln.strip()]
    if len(lines) < 2:
        raise RuntimeError("docs/changes/CHANGELOG.md table header is malformed.")

    new_row = f"| `{change_id}` | {date_str} | `{change_type}` | {plan_table_cell} | {title} | [{filename}]({filename}) |"
    rebuilt_lines = [lines[0], lines[1], new_row, *lines[2:]]
    updated_changelog = (
        f"{before}{CHANGELOG_START_MARKER}\n"
        + "\n".join(rebuilt_lines)
        + f"\n{CHANGELOG_END_MARKER}{after}"
    )
    changelog_path.write_text(updated_changelog, encoding="utf-8")
    return change_path


def validate_docs_system(root: Path) -> list[str]:
    """Validate repository documentation structure, pairings, statuses, and index tables."""
    errors: list[str] = []

    required_files = [
        root / "AGENTS.md",
        root / "CLAUDE.md",
        root / "README.md",
        root / "docs" / "README.md",
        root / "docs" / "requirements.md",
        root / "docs" / "architecture.md",
        root / "docs" / "templates" / "plan-template.md",
        root / "docs" / "templates" / "progress-template.md",
        root / "docs" / "templates" / "change-template.md",
        root / "docs" / "changes" / "CHANGELOG.md",
    ]
    for req in required_files:
        if not req.is_file():
            errors.append(f"Missing required documentation file: {req.relative_to(root)}")
        elif req.stat().st_size == 0:
            errors.append(f"Required documentation file is empty: {req.relative_to(root)}")

    if errors:
        return errors

    docs_readme = (root / "docs" / "README.md").read_text(encoding="utf-8")
    if PLANS_START_MARKER not in docs_readme or PLANS_END_MARKER not in docs_readme:
        errors.append("docs/README.md missing PLANS_TABLE_START / PLANS_TABLE_END markers.")
        plans_table_section = ""
    else:
        plans_table_section = docs_readme.split(PLANS_START_MARKER, 1)[1].split(PLANS_END_MARKER, 1)[0]

    plans_dir = root / "docs" / "plans"
    progress_dir = root / "docs" / "progress"
    plan_files = sorted(p for p in plans_dir.glob("*.md")) if plans_dir.is_dir() else []
    progress_files = sorted(p for p in progress_dir.glob("*.md")) if progress_dir.is_dir() else []

    if not plan_files:
        errors.append("docs/plans/ must contain at least baseline plan 0001.")

    seen_plan_names: set[str] = set()
    for plan_file in plan_files:
        seen_plan_names.add(plan_file.name)
        m = PLAN_FILE_RE.match(plan_file.name)
        if not m:
            errors.append(f"Invalid plan filename format: docs/plans/{plan_file.name} (expected NNNN-slug.md)")
            continue

        plan_id = m.group(1)
        plan_text = plan_file.read_text(encoding="utf-8")
        plan_status = _extract_field(plan_text, "Status")
        if plan_status not in VALID_PLAN_STATUSES:
            errors.append(
                f"docs/plans/{plan_file.name}: invalid or missing Status '{plan_status}' "
                f"(expected one of {sorted(VALID_PLAN_STATUSES)})"
            )

        if f"(plans/{plan_file.name})" not in plans_table_section:
            errors.append(f"docs/plans/{plan_file.name} is not registered in docs/README.md Plans table.")
        else:
            matching_rows = [
                ln for ln in plans_table_section.splitlines() if f"(plans/{plan_file.name})" in ln
            ]
            if matching_rows and plan_status and f"`{plan_status}`" not in matching_rows[0]:
                errors.append(
                    f"Status mismatch for Plan {plan_id}: docs/plans/{plan_file.name} has "
                    f"`{plan_status}`, but docs/README.md row differs."
                )

        paired_prog = progress_dir / plan_file.name
        if not paired_prog.is_file():
            errors.append(
                f"Missing paired progress file docs/progress/{plan_file.name} for plan {plan_file.name}."
            )
            continue

        prog_text = paired_prog.read_text(encoding="utf-8")
        prog_status = _extract_field(prog_text, "Status")
        if prog_status != plan_status:
            errors.append(
                f"Status mismatch between docs/plans/{plan_file.name} (`{plan_status}`) "
                f"and docs/progress/{plan_file.name} (`{prog_status}`)."
            )

        if plan_status == "Completed":
            unchecked = re.findall(r"^\s*-\s+\[\s\]\s+", prog_text, flags=re.MULTILINE)
            checked = re.findall(r"^\s*-\s+\[[xX]\]\s+", prog_text, flags=re.MULTILINE)
            if unchecked:
                errors.append(
                    f"docs/progress/{plan_file.name} is marked Completed but still has "
                    f"{len(unchecked)} unchecked '- [ ]' item(s)."
                )
            if not checked:
                errors.append(
                    f"docs/progress/{plan_file.name} is marked Completed but has no checked '- [x]' items."
                )

    for prog_file in progress_files:
        if prog_file.name not in seen_plan_names:
            errors.append(
                f"Orphan progress file docs/progress/{prog_file.name} has no matching file in docs/plans/."
            )

    changelog_text = (root / "docs" / "changes" / "CHANGELOG.md").read_text(encoding="utf-8")
    if CHANGELOG_START_MARKER not in changelog_text or CHANGELOG_END_MARKER not in changelog_text:
        errors.append("docs/changes/CHANGELOG.md missing CHANGELOG_TABLE markers.")
        changelog_table_section = ""
    else:
        changelog_table_section = changelog_text.split(CHANGELOG_START_MARKER, 1)[1].split(
            CHANGELOG_END_MARKER, 1
        )[0]

    changes_dir = root / "docs" / "changes"
    change_files = sorted(p for p in changes_dir.glob("*.md") if p.name != "CHANGELOG.md")
    if not change_files:
        errors.append("docs/changes/ must contain at least one change record besides CHANGELOG.md.")

    for chg_file in change_files:
        m = CHANGE_FILE_RE.match(chg_file.name)
        if not m:
            errors.append(
                f"Invalid change filename format: docs/changes/{chg_file.name} "
                "(expected YYYY-MM-DD-NN-slug.md)"
            )
            continue
        chg_text = chg_file.read_text(encoding="utf-8")
        chg_type = _extract_field(chg_text, "Type")
        if chg_type not in VALID_CHANGE_TYPES:
            errors.append(
                f"docs/changes/{chg_file.name}: invalid or missing Type '{chg_type}' "
                f"(expected one of {sorted(VALID_CHANGE_TYPES)})"
            )
        if f"({chg_file.name})" not in changelog_table_section:
            errors.append(
                f"docs/changes/{chg_file.name} is not indexed in docs/changes/CHANGELOG.md."
            )

    return errors


def print_status(root: Path) -> None:
    """Print an overview of all plans, progress trackers, and recent change logs."""
    plans_dir = root / "docs" / "plans"
    progress_dir = root / "docs" / "progress"
    changes_dir = root / "docs" / "changes"

    print("=== XPU-Pilot Plans & Progress ===")
    for plan_file in sorted(plans_dir.glob("*.md")):
        m = PLAN_FILE_RE.match(plan_file.name)
        plan_id = m.group(1) if m else "????"
        p_text = plan_file.read_text(encoding="utf-8")
        p_status = _extract_field(p_text, "Status") or "?"
        title = _extract_heading_title(p_text)
        prog_file = progress_dir / plan_file.name
        prog_status = (
            (_extract_field(prog_file.read_text(encoding="utf-8"), "Status") or "?")
            if prog_file.is_file()
            else "MISSING"
        )
        print(f"  [{plan_id}] Plan={p_status:<11} | Progress={prog_status:<11} | {title} ({plan_file.name})")

    print("\n=== Recent System Modifications (Latest First) ===")
    change_files = sorted(
        (p for p in changes_dir.glob("*.md") if p.name != "CHANGELOG.md"),
        reverse=True,
    )
    for chg_file in change_files[:10]:
        c_text = chg_file.read_text(encoding="utf-8")
        c_id = _extract_field(c_text, "Change ID") or chg_file.stem
        c_type = _extract_field(c_text, "Type") or "?"
        title = _extract_heading_title(c_text)
        print(f"  [{c_id}] ({c_type:<8}) {title} -> docs/changes/{chg_file.name}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="XPU-Pilot Plan/Progress/Change documentation manager.")
    parser.add_argument(
        "--root",
        type=Path,
        default=default_repo_root(),
        help="Repository root directory (defaults to parent of scripts/).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Display current plans, progress statuses, and recent changes.")
    sub.add_parser("check", help="Validate all documentation rules, pairings, and index tables.")

    p_plan = sub.add_parser("new-plan", help="Create next NNNN plan + paired progress doc + index row.")
    p_plan.add_argument("slug", help="Lowercase kebab-case slug, e.g. 'cli-model-pull'")
    p_plan.add_argument("--title", required=True, help="Human-readable plan title")
    p_plan.add_argument(
        "--status",
        default="Draft",
        choices=sorted(VALID_PLAN_STATUSES),
        help="Initial plan status (default: Draft)",
    )
    p_plan.add_argument("--date", default=None, help="Override YYYY-MM-DD date")

    p_chg = sub.add_parser("new-change", help="Create YYYY-MM-DD-NN change record + prepend CHANGELOG row.")
    p_chg.add_argument("slug", help="Lowercase kebab-case slug, e.g. 'fix-ssh-proxyjump'")
    p_chg.add_argument("--type", required=True, dest="change_type", choices=sorted(VALID_CHANGE_TYPES))
    p_chg.add_argument("--title", required=True, help="Concise modification summary")
    p_chg.add_argument("--plan", default=None, help="Optional associated 4-digit Plan ID (e.g. 0003)")
    p_chg.add_argument("--date", default=None, help="Override YYYY-MM-DD date")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root: Path = args.root.resolve()

    if args.command == "status":
        print_status(root)
        return 0

    if args.command == "check":
        errors = validate_docs_system(root)
        if errors:
            print("Documentation consistency check FAILED:", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1
        print("Documentation consistency check PASSED (all plans, progress trackers, and changes synced).")
        return 0

    if args.command == "new-plan":
        plan_path, prog_path = scaffold_new_plan(
            root,
            slug=args.slug,
            title=args.title,
            status=args.status,
            today=args.date,
        )
        print(f"Created plan:     {plan_path.relative_to(root)}")
        print(f"Created progress: {prog_path.relative_to(root)}")
        print("Registered in:    docs/README.md")
        return 0

    if args.command == "new-change":
        chg_path = scaffold_new_change(
            root,
            slug=args.slug,
            change_type=args.change_type,
            title=args.title,
            plan_id=args.plan,
            today=args.date,
        )
        print(f"Created change record: {chg_path.relative_to(root)}")
        print("Prepended entry to:    docs/changes/CHANGELOG.md")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
