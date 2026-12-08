from pathlib import Path

import pytest

from xpu_pilot.executors.local import LocalExecutor
from xpu_pilot.models_hub.scanner import scan_host_model_weights


@pytest.mark.asyncio
async def test_scan_host_model_weights_flat_and_org_subdirs(tmp_path: Path) -> None:
    # 1. Flat model directory with config.json
    flat = tmp_path / "DeepSeek-V2-Lite"
    flat.mkdir()
    (flat / "config.json").write_text("{}", encoding="utf-8")
    (flat / "model.safetensors").write_bytes(b"1234")

    # 2. Org/Model nested directory with model_index.json (e.g. Qwen/Qwen-Image-2.1)
    nested = tmp_path / "Qwen" / "Qwen-Image-2.1"
    (nested / "transformer").mkdir(parents=True)
    (nested / "model_index.json").write_text("{}", encoding="utf-8")
    (nested / "transformer" / "diffusion_pytorch_model.safetensors").write_bytes(b"123456")

    # 3. Another model under same org
    nested2 = tmp_path / "Qwen" / "Qwen3-Embedding-4B"
    nested2.mkdir(parents=True)
    (nested2 / "config.json").write_text("{}", encoding="utf-8")

    ex = LocalExecutor()
    items = await scan_host_model_weights(ex, [str(tmp_path)])
    by_name = {it.name: it for it in items}

    assert "DeepSeek-V2-Lite" in by_name
    assert by_name["DeepSeek-V2-Lite"].size_bytes == 6

    assert "Qwen/Qwen-Image-2.1" in by_name
    assert by_name["Qwen/Qwen-Image-2.1"].full_path == str(nested)
    assert by_name["Qwen/Qwen-Image-2.1"].has_config_json is True
    assert by_name["Qwen/Qwen-Image-2.1"].weight_file_count == 1

    assert "Qwen/Qwen3-Embedding-4B" in by_name
    assert "Qwen" not in by_name
