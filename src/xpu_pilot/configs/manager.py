"""Bidirectional YAML manager for ./configs/models/*.yaml preserving comments."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from xpu_pilot.configs.model_schema import ModelConfigFile, ResolvedLaunchSpec


def _deep_update_commented_map(target: CommentedMap, source: dict[str, Any]) -> None:
    """Recursively update a ruamel CommentedMap in-place to preserve existing YAML comments."""
    for key in list(target.keys()):
        if key not in source:
            del target[key]
    for key, val in source.items():
        if isinstance(val, dict) and isinstance(target.get(key), CommentedMap):
            _deep_update_commented_map(target[key], val)
        else:
            target[key] = val


class ModelConfigManager:
    """Load, save, edit, and resolve model launch configurations in ./configs/models/."""

    def __init__(self, models_dir: Path) -> None:
        self._dir = models_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._yaml = YAML()
        self._yaml.preserve_quotes = True
        self._yaml.indent(mapping=2, sequence=4, offset=2)

    def _path_for(self, model_id: str) -> Path:
        safe_id = model_id.replace("/", "_")
        return self._dir / f"{safe_id}.yaml"

    def list_configs(self) -> list[ModelConfigFile]:
        configs: list[ModelConfigFile] = []
        for path in sorted(self._dir.glob("*.y*ml")):
            configs.append(self.load_file(path))
        return configs

    def load_file(self, path: Path) -> ModelConfigFile:
        with path.open("r", encoding="utf-8") as fh:
            raw = self._yaml.load(fh) or {}
        return ModelConfigFile.model_validate(raw)

    def get(self, model_id: str) -> ModelConfigFile:
        for path in sorted(self._dir.glob("*.y*ml")):
            cfg = self.load_file(path)
            if cfg.model_id == model_id:
                return cfg
        raise FileNotFoundError(f"Model config not found: {model_id}")

    def get_raw_yaml(self, model_id: str) -> str:
        for path in sorted(self._dir.glob("*.y*ml")):
            cfg = self.load_file(path)
            if cfg.model_id == model_id:
                return path.read_text(encoding="utf-8")
        raise FileNotFoundError(f"Model config not found: {model_id}")

    def save(self, config: ModelConfigFile) -> Path:
        target = self._path_for(config.model_id)
        for path in sorted(self._dir.glob("*.y*ml")):
            existing = self.load_file(path)
            if existing.model_id == config.model_id:
                target = path
                break

        payload = config.model_dump(mode="python", exclude_none=True)
        if target.exists():
            with target.open("r", encoding="utf-8") as fh:
                doc = self._yaml.load(fh)
            if isinstance(doc, CommentedMap):
                _deep_update_commented_map(doc, payload)
                with target.open("w", encoding="utf-8") as fh:
                    self._yaml.dump(doc, fh)
                return target

        with target.open("w", encoding="utf-8") as fh:
            self._yaml.dump(payload, fh)
        return target

    def save_raw_yaml(self, model_id: str, raw_yaml: str) -> ModelConfigFile:
        parsed = self._yaml.load(raw_yaml)
        cfg = ModelConfigFile.model_validate(parsed)
        if cfg.model_id != model_id:
            raise ValueError(f"YAML model_id ({cfg.model_id}) does not match target ({model_id})")
        target = self._path_for(model_id)
        for path in sorted(self._dir.glob("*.y*ml")):
            if self.load_file(path).model_id == model_id:
                target = path
                break
        target.write_text(raw_yaml, encoding="utf-8")
        return cfg

    def delete(self, model_id: str) -> None:
        for path in sorted(self._dir.glob("*.y*ml")):
            if self.load_file(path).model_id == model_id:
                path.unlink()
                return
        raise FileNotFoundError(f"Model config not found: {model_id}")

    def resolve_profile(
        self,
        model_id: str,
        platform_key: str,
        profile_name: str,
        *,
        override_device_ids: list[int] | None = None,
        override_host_port: int | None = None,
    ) -> ResolvedLaunchSpec:
        cfg = self.get(model_id)
        if platform_key not in cfg.platforms:
            raise KeyError(f"Platform '{platform_key}' not defined for model '{model_id}'")
        plat = cfg.platforms[platform_key]
        if profile_name not in plat.profiles:
            raise KeyError(f"Profile '{profile_name}' not defined under platform '{platform_key}'")

        prof = plat.profiles[profile_name]
        defs = plat.defaults

        merged_env = dict(defs.env)
        merged_env.update(prof.env)

        merged_volumes = list(defs.volumes)
        for v in prof.volumes:
            if v not in merged_volumes:
                merged_volumes.append(v)

        merged_extra_docker = list(defs.extra_docker_args) + list(prof.extra_docker_args)
        image = prof.image or defs.image
        if not image:
            raise ValueError(f"No Docker image specified for {model_id}/{platform_key}/{profile_name}")

        return ResolvedLaunchSpec(
            model_id=cfg.model_id,
            display_name=cfg.display_name,
            platform_key=platform_key,
            profile_name=profile_name,
            engine=prof.engine or defs.engine,
            image=image,
            container_model_path=prof.container_model_path or defs.container_model_path,
            shm_size=prof.shm_size if prof.shm_size is not None else defs.shm_size,
            device_ids=override_device_ids if override_device_ids is not None else list(prof.device_ids),
            host_port=override_host_port if override_host_port is not None else prof.host_port,
            container_port=prof.container_port,
            health_path=prof.health_path,
            models_path=prof.models_path,
            env=merged_env,
            volumes=merged_volumes,
            serve_args=list(prof.serve_args),
            extra_docker_args=merged_extra_docker,
            command_override=list(prof.command_override) if prof.command_override is not None else None,
            source=cfg.source,
        )
