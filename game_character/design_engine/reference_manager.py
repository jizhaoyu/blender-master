"""Reference asset provenance management and CONCEPT_REFERENCE guardrails."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from PIL import Image

from game_character.core.security import validate_safe_path

from .types import (
    ReferenceAssetRecord,
    ReferenceAssetType,
    ReferencePose,
    TurnaroundView,
)

AI_CONCEPT_SOURCE_KINDS: frozenset[str] = frozenset(
    {
        "ai_generated",
        "gpt_image",
        "external_ai",
        "concept_art",
        "synthetic_turnaround",
        "prompt_pack_render",
    }
)


class ReferencePolicyError(ValueError):
    """Raised when reference provenance or usage policy is violated."""


class ConceptGroundTruthPromotionError(ReferencePolicyError):
    """Raised when a CONCEPT_REFERENCE is promoted or used as photogrammetric ground truth."""


def _compute_file_sha256_and_size(path: Path) -> tuple[str, int, int]:
    """Compute SHA256 digest and image pixel dimensions using Pillow."""
    if not path.is_file():
        raise FileNotFoundError(f"Reference image does not exist: {path}")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    with Image.open(path) as img:
        width, height = img.size
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid image dimensions ({width}x{height}) for {path}")
    return digest, width, height


def validate_reference_tagging(
    *,
    asset_type: ReferenceAssetType,
    source_kind: str,
    is_photogrammetric_ground_truth: bool,
    can_drive_geometry_metrics: bool,
) -> None:
    """Validate strict separation between concept references and ground-truth geometry/photo assets."""
    normalized_source = source_kind.strip().lower()
    if normalized_source in AI_CONCEPT_SOURCE_KINDS and asset_type != ReferenceAssetType.CONCEPT_REFERENCE:
        raise ConceptGroundTruthPromotionError(
            f"Source kind {source_kind!r} produces concept imagery and must be tagged "
            f"CONCEPT_REFERENCE, not {asset_type.value}."
        )
    if asset_type == ReferenceAssetType.CONCEPT_REFERENCE:
        if is_photogrammetric_ground_truth or can_drive_geometry_metrics:
            raise ConceptGroundTruthPromotionError(
                "CONCEPT_REFERENCE assets cannot be marked as photogrammetric ground truth "
                "or permitted to drive quantitative geometry metrics."
            )
    if is_photogrammetric_ground_truth and asset_type != ReferenceAssetType.PHOTO_REFERENCE:
        raise ReferencePolicyError(
            f"Only PHOTO_REFERENCE assets can serve as photogrammetric ground truth, "
            f"got {asset_type.value}."
        )


def assert_not_concept_ground_truth(asset: ReferenceAssetRecord) -> None:
    """Reject any CONCEPT_REFERENCE masquerading as photogrammetric or metric ground truth."""
    if asset.asset_type == ReferenceAssetType.CONCEPT_REFERENCE:
        raise ConceptGroundTruthPromotionError(
            f"Asset {asset.asset_id!r} is tagged CONCEPT_REFERENCE and cannot be used "
            "or promoted as photogrammetric ground truth."
        )
    if asset.source_kind.strip().lower() in AI_CONCEPT_SOURCE_KINDS:
        raise ConceptGroundTruthPromotionError(
            f"Asset {asset.asset_id!r} has AI/concept source {asset.source_kind!r} and "
            "cannot serve as photogrammetric ground truth."
        )


def assert_photogrammetric_ground_truth(asset: ReferenceAssetRecord) -> None:
    """Ensure an asset is a verified PHOTO_REFERENCE suitable for photogrammetric ground truth."""
    assert_not_concept_ground_truth(asset)
    if asset.asset_type != ReferenceAssetType.PHOTO_REFERENCE:
        raise ReferencePolicyError(
            f"Asset {asset.asset_id!r} is {asset.asset_type.value}; "
            "photogrammetric ground truth requires PHOTO_REFERENCE."
        )
    if not asset.is_photogrammetric_ground_truth:
        raise ReferencePolicyError(
            f"PHOTO_REFERENCE asset {asset.asset_id!r} is not marked is_photogrammetric_ground_truth=True."
        )


def assert_geometry_reference(asset: ReferenceAssetRecord) -> None:
    """Ensure an asset is permitted to guide quantitative 3D geometry metrics."""
    assert_not_concept_ground_truth(asset)
    if asset.asset_type not in {
        ReferenceAssetType.GEOMETRY_REFERENCE,
        ReferenceAssetType.PHOTO_REFERENCE,
    }:
        raise ReferencePolicyError(
            f"Asset {asset.asset_id!r} ({asset.asset_type.value}) cannot drive geometry metrics."
        )


def promote_reference_asset(
    asset: ReferenceAssetRecord,
    target_type: ReferenceAssetType,
    *,
    as_photogrammetric_ground_truth: bool = False,
) -> ReferenceAssetRecord:
    """Attempt to change reference classification while blocking CONCEPT_REFERENCE promotion."""
    if asset.asset_type == ReferenceAssetType.CONCEPT_REFERENCE:
        raise ConceptGroundTruthPromotionError(
            f"Cannot promote CONCEPT_REFERENCE asset {asset.asset_id!r} to {target_type.value} "
            "or photogrammetric ground truth."
        )
    if as_photogrammetric_ground_truth and target_type != ReferenceAssetType.PHOTO_REFERENCE:
        raise ReferencePolicyError(
            "Photogrammetric ground truth promotion requires target_type=PHOTO_REFERENCE."
        )
    validate_reference_tagging(
        asset_type=target_type,
        source_kind=asset.source_kind,
        is_photogrammetric_ground_truth=as_photogrammetric_ground_truth,
        can_drive_geometry_metrics=target_type
        in {ReferenceAssetType.GEOMETRY_REFERENCE, ReferenceAssetType.PHOTO_REFERENCE},
    )
    return asset.model_copy(
        update={
            "asset_type": target_type,
            "is_photogrammetric_ground_truth": as_photogrammetric_ground_truth,
            "can_drive_geometry_metrics": True,
        }
    )


class ReferenceManager:
    """Manages isolated workspace reference assets and manifest persistence."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.references_dir = self.workspace_dir / "references"
        self.manifest_path = self.references_dir / "reference_manifest.json"
        self.references_dir.mkdir(parents=True, exist_ok=True)
        self._records: dict[str, ReferenceAssetRecord] = {}
        if self.manifest_path.is_file():
            self.load_manifest()

    def register_reference_image(
        self,
        source_path: Path,
        *,
        asset_id: str,
        asset_type: ReferenceAssetType,
        source_kind: str,
        view: TurnaroundView | None = None,
        pose: ReferencePose | None = None,
        is_photogrammetric_ground_truth: bool = False,
        can_drive_geometry_metrics: bool | None = None,
        copy_into_workspace: bool = True,
        notes: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> ReferenceAssetRecord:
        """Validate, optionally copy into workspace, and register a reference asset."""
        drive_metrics = (
            asset_type != ReferenceAssetType.CONCEPT_REFERENCE
            if can_drive_geometry_metrics is None
            else can_drive_geometry_metrics
        )
        validate_reference_tagging(
            asset_type=asset_type,
            source_kind=source_kind,
            is_photogrammetric_ground_truth=is_photogrammetric_ground_truth,
            can_drive_geometry_metrics=drive_metrics,
        )

        src = source_path.resolve()
        digest, width, height = _compute_file_sha256_and_size(src)

        if copy_into_workspace:
            safe_stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in asset_id)
            ext = src.suffix.lower() or ".png"
            dest = validate_safe_path(
                self.references_dir / f"{safe_stem}{ext}",
                self.references_dir,
            )
            if src != dest:
                shutil.copy2(src, dest)
            stored_path = dest
        else:
            stored_path = src

        record = ReferenceAssetRecord(
            asset_id=asset_id,
            asset_type=asset_type,
            source_kind=source_kind,
            file_path=stored_path,
            sha256=digest,
            width=width,
            height=height,
            view=view,
            pose=pose,
            is_photogrammetric_ground_truth=is_photogrammetric_ground_truth,
            can_drive_geometry_metrics=drive_metrics,
            notes=notes,
            metadata=metadata or {},
        )
        self._records[asset_id] = record
        self.save_manifest()
        return record

    def import_external_concept_image(
        self,
        source_path: Path,
        *,
        asset_id: str,
        source_kind: str = "external_ai",
        view: TurnaroundView | None = None,
        pose: ReferencePose | None = None,
        asset_type: ReferenceAssetType = ReferenceAssetType.CONCEPT_REFERENCE,
        promote_to_ground_truth: bool = False,
        copy_into_workspace: bool = True,
        notes: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> ReferenceAssetRecord:
        """Import an external AI/GPT or artist concept image strictly as CONCEPT_REFERENCE."""
        if promote_to_ground_truth or asset_type != ReferenceAssetType.CONCEPT_REFERENCE:
            raise ConceptGroundTruthPromotionError(
                "External AI / GPT concept images can only be imported as CONCEPT_REFERENCE "
                "and cannot be promoted to photogrammetric ground truth."
            )
        return self.register_reference_image(
            source_path=source_path,
            asset_id=asset_id,
            asset_type=ReferenceAssetType.CONCEPT_REFERENCE,
            source_kind=source_kind,
            view=view,
            pose=pose,
            is_photogrammetric_ground_truth=False,
            can_drive_geometry_metrics=False,
            copy_into_workspace=copy_into_workspace,
            notes=notes,
            metadata=metadata,
        )

    def get_asset(self, asset_id: str) -> ReferenceAssetRecord:
        """Return a registered reference asset by ID."""
        if asset_id not in self._records:
            raise KeyError(f"Unknown reference asset_id: {asset_id!r}")
        return self._records[asset_id]

    def list_assets(
        self, asset_type: ReferenceAssetType | None = None
    ) -> list[ReferenceAssetRecord]:
        """List registered reference assets, optionally filtered by ReferenceAssetType."""
        records = list(self._records.values())
        if asset_type is not None:
            records = [r for r in records if r.asset_type == asset_type]
        return records

    def save_manifest(self) -> Path:
        """Persist reference manifest JSON inside the workspace."""
        payload = {
            "version": 1,
            "assets": [r.model_dump(mode="json") for r in self._records.values()],
        }
        self.manifest_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return self.manifest_path

    def load_manifest(self) -> list[ReferenceAssetRecord]:
        """Load reference manifest JSON from workspace."""
        raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        self._records = {}
        for item in raw.get("assets", []):
            record = ReferenceAssetRecord.model_validate(item)
            self._records[record.asset_id] = record
        return list(self._records.values())
