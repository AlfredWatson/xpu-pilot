"""Parser for OpenSSH client config files (~/.ssh/config) supporting Include and ProxyJump."""

from __future__ import annotations

import fnmatch
import glob
import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class SSHConfigHostCandidate:
    """A concrete host entry discovered from ~/.ssh/config."""

    alias: str
    hostname: str
    port: int = 22
    user: str | None = None
    identity_file: str | None = None
    proxy_jump: str | None = None
    source_file: str = ""


@dataclass
class _HostBlock:
    patterns: list[str]
    options: dict[str, list[str]] = field(default_factory=dict)
    source_file: str = ""


def _strip_comment(line: str) -> str:
    """Strip # comments outside quotes."""
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:idx]
    return line


def _parse_kv(line: str) -> tuple[str, list[str]] | None:
    cleaned = _strip_comment(line).strip()
    if not cleaned:
        return None
    if "=" in cleaned.split(None, 1)[0]:
        key, rest = cleaned.split("=", 1)
        key = key.strip().lower()
        try:
            vals = shlex.split(rest.strip())
        except ValueError:
            vals = rest.strip().split()
        return key, vals
    try:
        tokens = shlex.split(cleaned)
    except ValueError:
        tokens = cleaned.split()
    if not tokens:
        return None
    return tokens[0].lower(), tokens[1:]


def _resolve_include_paths(patterns: list[str], base_dir: Path) -> list[Path]:
    resolved: list[Path] = []
    for pat in patterns:
        expanded = os.path.expanduser(pat)
        p = Path(expanded)
        if not p.is_absolute():
            p = base_dir / p
        matched = sorted(glob.glob(str(p), recursive=True))
        for item in matched:
            path_obj = Path(item)
            if path_obj.is_file():
                resolved.append(path_obj.resolve())
    return resolved


def _read_blocks(
    config_path: Path,
    visited: set[Path],
    ssh_dir: Path,
) -> list[_HostBlock]:
    real = config_path.resolve()
    if real in visited or not real.is_file():
        return []
    visited.add(real)

    blocks: list[_HostBlock] = []
    current: _HostBlock | None = None

    with real.open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            parsed = _parse_kv(raw_line)
            if not parsed:
                continue
            key, vals = parsed
            if not vals:
                continue

            if key == "include":
                for inc_path in _resolve_include_paths(vals, ssh_dir):
                    blocks.extend(_read_blocks(inc_path, visited, ssh_dir))
                continue

            if key == "host":
                current = _HostBlock(patterns=vals, source_file=str(real))
                blocks.append(current)
                continue

            if key == "match":
                # Stop attaching subsequent directives to the previous Host block
                current = None
                continue

            if current is None:
                # Top-level options before any Host block act like Host *
                current = _HostBlock(patterns=["*"], source_file=str(real))
                blocks.append(current)

            current.options.setdefault(key, vals)

    return blocks


def _matches_host_patterns(alias: str, patterns: list[str]) -> bool:
    matched = False
    for pat in patterns:
        if pat.startswith("!"):
            if fnmatch.fnmatchcase(alias, pat[1:]):
                return False
        else:
            if fnmatch.fnmatchcase(alias, pat):
                matched = True
    return matched


def _is_concrete_alias(alias: str) -> bool:
    return not any(ch in alias for ch in ("*", "?", "!"))


def parse_ssh_config(config_path: Path | None = None) -> list[SSHConfigHostCandidate]:
    """Parse ~/.ssh/config (with Include & Host * inheritance) into concrete host candidates."""
    path = (config_path or Path("~/.ssh/config")).expanduser()
    if not path.is_file():
        return []

    ssh_dir = path.parent.resolve()
    blocks = _read_blocks(path, visited=set(), ssh_dir=ssh_dir)

    # Collect unique concrete aliases in order of appearance
    aliases: list[str] = []
    alias_source: dict[str, str] = {}
    for block in blocks:
        for pat in block.patterns:
            if _is_concrete_alias(pat) and pat not in alias_source:
                aliases.append(pat)
                alias_source[pat] = block.source_file

    candidates: list[SSHConfigHostCandidate] = []
    for alias in aliases:
        merged: dict[str, list[str]] = {}
        # OpenSSH applies the first obtained value for each parameter
        for block in blocks:
            if _matches_host_patterns(alias, block.patterns):
                for opt_key, opt_vals in block.options.items():
                    if opt_key not in merged:
                        merged[opt_key] = opt_vals

        hostname = merged.get("hostname", [alias])[0]
        port_str = merged.get("port", ["22"])[0]
        try:
            port = int(port_str)
        except ValueError:
            port = 22
        user = merged.get("user", [None])[0]
        identity_vals = merged.get("identityfile")
        identity_file = os.path.expanduser(identity_vals[0]) if identity_vals else None
        proxy_jump_vals = merged.get("proxyjump")
        proxy_jump = proxy_jump_vals[0] if proxy_jump_vals else None
        if proxy_jump and proxy_jump.lower() == "none":
            proxy_jump = None

        candidates.append(
            SSHConfigHostCandidate(
                alias=alias,
                hostname=hostname,
                port=port,
                user=user,
                identity_file=identity_file,
                proxy_jump=proxy_jump,
                source_file=alias_source[alias],
            )
        )

    return candidates
