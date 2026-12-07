"""Scan local or remote model_root_dirs for available model weight directories."""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass

from xpu_pilot.executors.base import HostExecutor


@dataclass
class ScannedModelWeight:
    name: str
    root_dir: str
    full_path: str
    size_bytes: int
    has_config_json: bool
    weight_file_count: int


async def scan_host_model_weights(
    executor: HostExecutor,
    model_root_dirs: list[str],
) -> list[ScannedModelWeight]:
    """Scan configured model root directories on a host for model weight subdirectories."""
    if not model_root_dirs:
        return []

    py_script = (
        "import json, os, sys\n"
        "results = []\n"
        "exts = ('.safetensors', '.bin', '.gguf', '.pt', '.pth')\n"
        "for root in sys.argv[1:]:\n"
        "    root_exp = os.path.expanduser(root)\n"
        "    if not os.path.isdir(root_exp):\n"
        "        continue\n"
        "    for entry in sorted(os.listdir(root_exp)):\n"
        "        full = os.path.join(root_exp, entry)\n"
        "        if not os.path.isdir(full):\n"
        "            continue\n"
        "        total_b = 0\n"
        "        w_cnt = 0\n"
        "        has_cfg = os.path.isfile(os.path.join(full, 'config.json'))\n"
        "        for r, _, files in os.walk(full):\n"
        "            for fn in files:\n"
        "                fp = os.path.join(r, fn)\n"
        "                try:\n"
        "                    total_b += os.path.getsize(fp)\n"
        "                except OSError:\n"
        "                    pass\n"
        "                if fn.endswith(exts):\n"
        "                    w_cnt += 1\n"
        "        if has_cfg or w_cnt > 0:\n"
        "            results.append({'name': entry, 'root_dir': root, 'full_path': full, "
        "'size_bytes': total_b, 'has_config_json': has_cfg, 'weight_file_count': w_cnt})\n"
        "print(json.dumps(results))\n"
    )

    quoted_roots = " ".join(shlex.quote(d) for d in model_root_dirs)
    res = await executor.run(f"python3 -c {shlex.quote(py_script)} {quoted_roots}", timeout=60.0)
    if not res.ok or not res.stdout.strip():
        return []

    try:
        items = json.loads(res.stdout.strip())
    except json.JSONDecodeError:
        return []

    return [ScannedModelWeight(**item) for item in items]
