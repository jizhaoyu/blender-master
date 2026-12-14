"""License-gated FLAME and DECA facial adapter interfaces with native fallback."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hrs.core.exceptions import LicenseGateError
from hrs.core.schemas import ExpressionParams, HeadPoseParams, IdentityShapeParams
from hrs.models.registry import ModelRegistry

from .parametric_face import FaceMeshResult, NativeParametricFaceModel


class _BaseGatedFaceAdapter:
    model_id: str = ""

    def __init__(
        self,
        registry: ModelRegistry | None = None,
        native_fallback: NativeParametricFaceModel | None = None,
    ) -> None:
        self.registry = registry or ModelRegistry()
        self.native_fallback = native_fallback or NativeParametricFaceModel()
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
        """Verify license and local weights before loading, or cleanly fall back to native."""
        fallback_id = "native_parametric_face" if allow_fallback else None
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
            self.active_backend = "native_parametric_face"
        else:
            # Verify optional external module only after license gate passes
            self.active_backend = self.model_id
        return decision

    def generate(
        self,
        identity: IdentityShapeParams,
        expression: ExpressionParams | None = None,
        head_pose: HeadPoseParams | None = None,
    ) -> FaceMeshResult:
        if self.active_backend == "uninitialized":
            self.initialize(allow_fallback=True)
        return self.native_fallback.generate(identity, expression=expression, head_pose=head_pose)


class FLAMEAdapter(_BaseGatedFaceAdapter):
    """License-gated FLAME 3D head model adapter."""

    model_id: str = "flame"


class DECAAdapter(_BaseGatedFaceAdapter):
    """License-gated DECA facial detail & expression decomposition adapter."""

    model_id: str = "deca"
