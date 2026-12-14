"""License gate and download blocker for third-party human reconstruction models."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hrs.core.exceptions import LicenseGateError


@dataclass(frozen=True)
class ModelLicensePolicy:
    """License and distribution policy for a reconstruction model."""

    model_id: str
    display_name: str
    code_license: str
    weights_license: str
    commercial_allowed_by_default: bool
    requires_license_acceptance: bool
    requires_local_weights: bool
    allow_remote_download: bool = False
    license_url: str = ""
    notes: str = ""


DEFAULT_LICENSE_POLICIES: dict[str, ModelLicensePolicy] = {
    "native_parametric_body": ModelLicensePolicy(
        model_id="native_parametric_body",
        display_name="HRS Native Parametric Body Model",
        code_license="MIT",
        weights_license="MIT (procedural, no external weights)",
        commercial_allowed_by_default=True,
        requires_license_acceptance=False,
        requires_local_weights=False,
        allow_remote_download=False,
        notes="Fully open-source NumPy/SciPy parametric humanoid mesh and skeleton.",
    ),
    "native_parametric_face": ModelLicensePolicy(
        model_id="native_parametric_face",
        display_name="HRS Native Parametric Face Model",
        code_license="MIT",
        weights_license="MIT (procedural, no external weights)",
        commercial_allowed_by_default=True,
        requires_license_acceptance=False,
        requires_local_weights=False,
        allow_remote_download=False,
        notes="Open-source decoupled identity/expression/head-pose facial model.",
    ),
    "opencv_heuristic_vision": ModelLicensePolicy(
        model_id="opencv_heuristic_vision",
        display_name="HRS OpenCV/NumPy Vision Baseline",
        code_license="Apache-2.0",
        weights_license="Apache-2.0 (no external weights)",
        commercial_allowed_by_default=True,
        requires_license_acceptance=False,
        requires_local_weights=False,
        allow_remote_download=False,
        notes="Offline segmentation, keypoint, quality, and camera baseline.",
    ),
    "mediapipe_pose": ModelLicensePolicy(
        model_id="mediapipe_pose",
        display_name="MediaPipe Pose/FaceLandmarker Adapter",
        code_license="Apache-2.0",
        weights_license="Apache-2.0",
        commercial_allowed_by_default=True,
        requires_license_acceptance=False,
        requires_local_weights=True,
        allow_remote_download=False,
        notes="Optional local plugin adapter; must not silently download weights.",
    ),
    "smplx": ModelLicensePolicy(
        model_id="smplx",
        display_name="SMPL-X Body Model",
        code_license="Max Planck Non-Commercial Software License",
        weights_license="Non-Commercial Academic/Research Only (separate commercial license required)",
        commercial_allowed_by_default=False,
        requires_license_acceptance=True,
        requires_local_weights=True,
        allow_remote_download=False,
        license_url="https://smpl-x.is.tue.mpg.de/license.html",
        notes="Requires user-supplied local weights and explicit license acceptance.",
    ),
    "flame": ModelLicensePolicy(
        model_id="flame",
        display_name="FLAME 3D Head Model",
        code_license="Max Planck Non-Commercial Software License",
        weights_license="Non-Commercial Academic/Research Only (separate commercial license required)",
        commercial_allowed_by_default=False,
        requires_license_acceptance=True,
        requires_local_weights=True,
        allow_remote_download=False,
        license_url="https://flame.is.tue.mpg.de/license.html",
        notes="Requires user-supplied local weights and explicit license acceptance.",
    ),
    "deca": ModelLicensePolicy(
        model_id="deca",
        display_name="DECA Facial Detail Estimator",
        code_license="Max Planck Non-Commercial Software License",
        weights_license="Non-Commercial Academic/Research Only (depends on FLAME weights)",
        commercial_allowed_by_default=False,
        requires_license_acceptance=True,
        requires_local_weights=True,
        allow_remote_download=False,
        license_url="https://github.com/yfeng95/DECA/blob/master/LICENSE",
        notes="Requires user-supplied local weights and explicit license acceptance.",
    ),
}


class LicenseGate:
    """Enforces license acceptance, commercial-use rules, and offline weight checks."""

    def __init__(self, policies: dict[str, ModelLicensePolicy] | None = None) -> None:
        self._policies: dict[str, ModelLicensePolicy] = dict(DEFAULT_LICENSE_POLICIES)
        if policies:
            self._policies.update(policies)

    def get_policy(self, model_id: str) -> ModelLicensePolicy:
        key = model_id.lower()
        if key not in self._policies:
            raise LicenseGateError(
                f"Unknown or unaudited model '{model_id}'. Register an audited policy before loading."
            )
        return self._policies[key]

    def list_policies(self) -> list[ModelLicensePolicy]:
        return list(self._policies.values())

    def block_remote_download(self, model_id: str, url: str = "") -> None:
        """Unconditionally block unauthorized remote weight downloads."""
        target = f" from '{url}'" if url else ""
        raise LicenseGateError(
            f"Blocked remote download for model '{model_id}'{target}. "
            "HRS never downloads third-party weights automatically; "
            "place verified local weights on disk and accept the model license explicitly."
        )

    def authorize_load(
        self,
        model_id: str,
        *,
        weights_path: Path | str | None = None,
        accept_license: bool = False,
        commercial_use: bool = True,
        commercial_license_ref: str | None = None,
        expected_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Validate whether `model_id` may be loaded under current license and weight rules."""
        policy = self.get_policy(model_id)

        if policy.requires_license_acceptance and not accept_license:
            raise LicenseGateError(
                f"Model '{policy.display_name}' requires explicit license acceptance "
                f"(accept_license=True). License: {policy.weights_license}"
            )

        if commercial_use and not policy.commercial_allowed_by_default:
            if not commercial_license_ref or not commercial_license_ref.strip():
                raise LicenseGateError(
                    f"Model '{policy.display_name}' is restricted to non-commercial research "
                    f"({policy.weights_license}). Provide a valid commercial_license_ref or set "
                    "commercial_use=False, or use the open-source native fallback."
                )

        resolved_path: Path | None = None
        if policy.requires_local_weights:
            if weights_path is None:
                raise LicenseGateError(
                    f"Model '{policy.display_name}' requires local weights on disk; "
                    "automatic download is disabled."
                )
            resolved_path = Path(weights_path).resolve()
            if not resolved_path.is_file():
                raise LicenseGateError(
                    f"Local weights for '{policy.display_name}' not found at '{resolved_path}'. "
                    "Automatic download is blocked."
                )
            if expected_sha256:
                actual = hashlib.sha256(resolved_path.read_bytes()).hexdigest()
                if actual.lower() != expected_sha256.lower():
                    raise LicenseGateError(
                        f"SHA256 mismatch for '{resolved_path}': expected {expected_sha256}, got {actual}."
                    )

        return {
            "authorized": True,
            "model_id": policy.model_id,
            "code_license": policy.code_license,
            "weights_license": policy.weights_license,
            "weights_path": str(resolved_path) if resolved_path else None,
            "commercial_use": commercial_use,
        }
