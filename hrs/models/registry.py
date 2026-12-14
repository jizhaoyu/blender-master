"""Local model registry with license-gated resolution and safe open-source fallback."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hrs.core.exceptions import LicenseGateError

from .license_gate import LicenseGate, ModelLicensePolicy


@dataclass
class RegisteredWeightAsset:
    """Metadata for a local model weight file."""

    model_id: str
    weights_path: Path
    sha256: str | None = None
    commercial_license_ref: str | None = None


class ModelRegistry:
    """Registry tracking local model files and resolving gated vs native models."""

    def __init__(self, models_root: Path | None = None, gate: LicenseGate | None = None) -> None:
        self.models_root = Path(models_root).resolve() if models_root else None
        self.gate = gate or LicenseGate()
        self._assets: dict[str, RegisteredWeightAsset] = {}

    def register_local_weights(
        self,
        model_id: str,
        weights_path: Path | str,
        *,
        sha256: str | None = None,
        commercial_license_ref: str | None = None,
    ) -> RegisteredWeightAsset:
        """Register an existing local weight file without downloading anything."""
        path = Path(weights_path).resolve()
        if not path.is_file():
            raise LicenseGateError(f"Cannot register missing weight file: {path}")
        asset = RegisteredWeightAsset(
            model_id=model_id.lower(),
            weights_path=path,
            sha256=sha256,
            commercial_license_ref=commercial_license_ref,
        )
        self._assets[asset.model_id] = asset
        return asset

    def request_download(self, model_id: str, url: str) -> None:
        """Explicitly block any programmatic model weight download."""
        self.gate.block_remote_download(model_id, url=url)

    def resolve_model(
        self,
        model_id: str,
        *,
        accept_license: bool = False,
        commercial_use: bool = True,
        commercial_license_ref: str | None = None,
        weights_path: Path | str | None = None,
        fallback_model_id: str | None = None,
    ) -> dict[str, Any]:
        """Resolve a model through the LicenseGate, optionally falling back to a native model."""
        key = model_id.lower()
        asset = self._assets.get(key)
        effective_path = weights_path or (asset.weights_path if asset else None)
        effective_ref = commercial_license_ref or (asset.commercial_license_ref if asset else None)
        expected_sha = asset.sha256 if asset else None

        try:
            decision = self.gate.authorize_load(
                key,
                weights_path=effective_path,
                accept_license=accept_license,
                commercial_use=commercial_use,
                commercial_license_ref=effective_ref,
                expected_sha256=expected_sha,
            )
            decision["used_fallback"] = False
            return decision
        except LicenseGateError as exc:
            if fallback_model_id:
                fb_decision = self.gate.authorize_load(
                    fallback_model_id,
                    accept_license=True,
                    commercial_use=commercial_use,
                )
                fb_decision["used_fallback"] = True
                fb_decision["fallback_reason"] = str(exc)
                fb_decision["requested_model_id"] = key
                return fb_decision
            raise

    def summary(self) -> dict[str, Any]:
        """Return an inventory of audited policies and registered local assets."""
        policies: list[ModelLicensePolicy] = self.gate.list_policies()
        return {
            "policies": [p.model_id for p in policies],
            "registered_local_assets": {
                k: str(v.weights_path) for k, v in self._assets.items()
            },
        }
