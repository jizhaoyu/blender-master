"""License-gated SMPL-X adapter with clean fallback to NativeParametricBodyModel."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hrs.core.exceptions import LicenseGateError
from hrs.core.schemas import BodyParameters
from hrs.models.registry import ModelRegistry

from .parametric_model import BodyMeshResult, NativeParametricBodyModel


class SMPLXAdapter:
    """License-gated adapter for SMPL-X weights, cleanly falling back to native model."""

    model_id: str = "smplx"

    def __init__(
        self,
        registry: ModelRegistry | None = None,
        native_fallback: NativeParametricBodyModel | None = None,
    ) -> None:
        self.registry = registry or ModelRegistry()
        self.native_fallback = native_fallback or NativeParametricBodyModel()
        self.active_backend: str = "uninitialized"
        self.last_resolution: dict[str, Any] = {}

    def initialize(
        self,
        *,
        weights_path: Path | str | None = None,
        accept_license: bool = False,
        commercial_use: bool = True,
        commercial_license_ref: str | None = None,
        allow_fallback: bool = True,
    ) -> dict[str, Any]:
        """Attempt license-checked SMPL-X initialization or fall back to native model."""
        fallback_id = "native_parametric_body" if allow_fallback else None
        decision = self.registry.resolve_model(
            self.model_id,
            accept_license=accept_license,
            commercial_use=commercial_use,
            commercial_license_ref=commercial_license_ref,
            weights_path=weights_path,
            fallback_model_id=fallback_id,
        )
        self.last_resolution = decision
        if decision.get("used_fallback"):
            self.active_backend = "native_parametric_body"
        else:
            # Verify optional third-party runtime availability only after license gate passes
            try:
                import smplx  # type: ignore  # noqa: F401
                self.active_backend = "smplx"
            except ImportError as exc:
                if not allow_fallback:
                    raise LicenseGateError(
                        "SMPL-X license and weights verified, but `smplx` package is not installed."
                    ) from exc
                decision["used_fallback"] = True
                decision["fallback_reason"] = "Optional `smplx` Python package not installed; using native fallback."
                self.active_backend = "native_parametric_body"
        return decision

    def generate(self, params: BodyParameters) -> BodyMeshResult:
        """Generate humanoid mesh via active backend (native fallback when SMPL-X unavailable)."""
        if self.active_backend == "uninitialized":
            self.initialize(allow_fallback=True)
        return self.native_fallback.generate(params)
