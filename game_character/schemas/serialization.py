"""Atomic JSON serialization and JSON Schema export for unified character schemas."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from .models import (
    AnimationConfig,
    CharacterProject,
    ExportConfig,
    HumanProfile,
    ReconstructionConfig,
)

TModel = TypeVar("TModel", bound=BaseModel)

SCHEMA_MODELS_BY_FILENAME: dict[str, type[BaseModel]] = {
    "human_profile.json": HumanProfile,
    "character_project.json": CharacterProject,
    "reconstruction_config.json": ReconstructionConfig,
    "animation_config.json": AnimationConfig,
    "export_config.json": ExportConfig,
}

SCHEMA_MODELS_BY_NAME: dict[str, type[BaseModel]] = {
    "human_profile": HumanProfile,
    "character_project": CharacterProject,
    "reconstruction_config": ReconstructionConfig,
    "animation_config": AnimationConfig,
    "export_config": ExportConfig,
}


def save_schema(model: BaseModel, path: Path) -> Path:
    """Serialize a Pydantic v2 schema model to UTF-8 JSON atomically."""
    resolved = path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    payload = model.model_dump(mode="json")
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp_path = resolved.with_suffix(resolved.suffix + ".tmp")
    tmp_path.write_text(serialized, encoding="utf-8")
    tmp_path.replace(resolved)
    return resolved


def load_schema(model_cls: type[TModel], path: Path) -> TModel:
    """Load and validate a Pydantic v2 schema model from a UTF-8 JSON file."""
    resolved = path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Schema file not found: {resolved}")
    raw = resolved.read_text(encoding="utf-8-sig")
    return model_cls.model_validate_json(raw)


def schema_sha256(model: BaseModel) -> str:
    """Compute a deterministic SHA256 digest of a schema model's canonical JSON form."""
    canonical = json.dumps(model.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def export_json_schema(model_cls: type[BaseModel], out_path: Path | None = None) -> dict[str, Any]:
    """Generate a JSON Schema dictionary for `model_cls` and optionally write it to disk."""
    schema_dict = model_cls.model_json_schema()
    if out_path is not None:
        resolved = out_path.resolve()
        resolved.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = resolved.with_suffix(resolved.suffix + ".tmp")
        tmp_path.write_text(json.dumps(schema_dict, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp_path.replace(resolved)
    return schema_dict


def export_all_json_schemas(out_dir: Path) -> dict[str, Path]:
    """Export JSON Schema files (`*.schema.json`) for all 5 canonical config/profile schemas."""
    resolved_dir = out_dir.resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    exported: dict[str, Path] = {}
    for name, model_cls in SCHEMA_MODELS_BY_NAME.items():
        target = resolved_dir / f"{name}.schema.json"
        export_json_schema(model_cls, target)
        exported[name] = target
    return exported
