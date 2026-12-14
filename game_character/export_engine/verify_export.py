"""Mandatory fresh-Blender post-export re-import verification (.fbx, .glb, .usd*).

Launches an isolated ``--background --factory-startup --disable-autoexec`` Blender 5.3.1
instance to re-import exported assets and inspect geometry, orientation, armature,
skinning weights, animations, morph targets, materials, and LOD objects.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import sys
from typing import Any, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from game_character.core import BlenderRunner  # noqa: E402

try:  # pragma: no cover - imported inside Blender runtime
    import bpy

    HAS_BPY = True
except ImportError:  # pragma: no cover - host Python path
    bpy = None  # type: ignore[assignment]
    HAS_BPY = False


@dataclass
class ExportVerificationExpectations:
    """Acceptance thresholds for post-export re-import verification."""

    expected_height_m: float | None = None
    min_height_m: float = 0.4
    max_height_m: float = 3.5
    height_tolerance_ratio: float = 0.15
    require_armature: bool = True
    min_bone_count: int = 4
    require_skinned_weights: bool = True
    require_animations: bool = True
    min_action_count: int = 1
    require_shape_keys: bool = False
    expected_shape_keys: list[str] = field(default_factory=list)
    require_materials: bool = True
    min_material_count: int = 1
    expected_lod_objects: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize expectations to dictionary."""
        return asdict(self)


@dataclass
class ExportVerificationReport:
    """Structured PASS/FAIL report from fresh-Blender re-import inspection."""

    status: str
    asset_path: str
    asset_format: str
    checks: dict[str, bool]
    metrics: dict[str, Any]
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to dictionary."""
        return asdict(self)


def _require_bpy() -> None:
    if not HAS_BPY:
        raise RuntimeError("verify_export Blender inspection must execute inside Blender")


def _extract_action_stats(action: Any) -> tuple[int, int, bool]:
    """Return (fcurve_count, keyframe_count, all_finite) supporting Blender 5.x slotted actions."""
    fcurves: list[Any] = []
    if hasattr(action, "layers"):
        for layer in action.layers:
            for strip in getattr(layer, "strips", []):
                for cbag in getattr(strip, "channelbags", []):
                    fcurves.extend(getattr(cbag, "fcurves", []))
    elif hasattr(action, "fcurves"):
        fcurves.extend(action.fcurves)

    keyframe_count = 0
    all_finite = True
    for fc in fcurves:
        for kp in getattr(fc, "keyframe_points", []):
            keyframe_count += 1
            if not (math.isfinite(kp.co[0]) and math.isfinite(kp.co[1])):
                all_finite = False
    return len(fcurves), keyframe_count, all_finite


def _resolve_bone_z(arm_obj: Any, names: Sequence[str]) -> float | None:
    lower_map = {b.name.lower(): b for b in arm_obj.data.bones}
    for cand in names:
        bone = arm_obj.data.bones.get(cand) or lower_map.get(cand.lower())
        if bone is not None:
            head_w = arm_obj.matrix_world @ bone.head_local
            return float(head_w.z)
    return None


def inspect_reimported_scene(
    asset_path: Path,
    asset_format: str,
    expectations: ExportVerificationExpectations,
) -> ExportVerificationReport:
    """Inspect an already-reimported Blender scene against verification expectations."""
    _require_bpy()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]

    min_pt = [float("inf"), float("inf"), float("inf")]
    max_pt = [float("-inf"), float("-inf"), float("-inf")]
    all_finite_verts = True
    positive_scale = True

    vertex_groups_found: list[str] = []
    weighted_vertex_total = 0
    armature_mod_meshes: list[str] = []
    shape_keys_found: list[str] = []
    materials_found: list[str] = []
    lod_objects_found: list[str] = []
    mesh_names: list[str] = []

    for obj in arms + meshes:
        if any((not math.isfinite(s) or s <= 0.0) for s in obj.scale):
            positive_scale = False

    for m in meshes:
        mesh_names.append(m.name)
        if "_lod" in m.name.lower() and m.name not in lod_objects_found:
            lod_objects_found.append(m.name)

        ev = m.evaluated_get(depsgraph)
        me = ev.to_mesh()
        try:
            for v in me.vertices:
                w = m.matrix_world @ v.co
                if not all(math.isfinite(c) for c in w):
                    all_finite_verts = False
                    continue
                for idx in range(3):
                    min_pt[idx] = min(min_pt[idx], float(w[idx]))
                    max_pt[idx] = max(max_pt[idx], float(w[idx]))
        finally:
            ev.to_mesh_clear()

        if any(md.type == "ARMATURE" and md.object is not None for md in m.modifiers):
            armature_mod_meshes.append(m.name)

        for vg in m.vertex_groups:
            if vg.name not in vertex_groups_found:
                vertex_groups_found.append(vg.name)

        for v in m.data.vertices:
            if any(g.weight > 1e-6 for g in v.groups):
                weighted_vertex_total += 1

        if m.data.shape_keys:
            for kb in m.data.shape_keys.key_blocks:
                if kb.name != "Basis" and kb.name not in shape_keys_found:
                    shape_keys_found.append(kb.name)

        for slot in m.material_slots:
            if slot.material and slot.material.name not in materials_found:
                materials_found.append(slot.material.name)

    has_bounds = max_pt[2] > min_pt[2] and all(math.isfinite(c) for c in (*min_pt, *max_pt))
    extent_x = (max_pt[0] - min_pt[0]) if has_bounds else 0.0
    extent_y = (max_pt[1] - min_pt[1]) if has_bounds else 0.0
    height_m = (max_pt[2] - min_pt[2]) if has_bounds else 0.0

    # Armature & bone checks
    total_bones = sum(len(a.data.bones) for a in arms)
    armature_ok = (len(arms) >= 1 and total_bones >= expectations.min_bone_count) if expectations.require_armature else True

    # Coordinate orientation check (Z-up upright check)
    orientation_ok = has_bounds and height_m > 0.0 and height_m >= extent_y * 0.5
    if arms:
        pelvis_z = _resolve_bone_z(arms[0], ("pelvis", "hips", "root"))
        head_z = _resolve_bone_z(arms[0], ("head", "neck_01", "neck"))
        if pelvis_z is not None and head_z is not None:
            orientation_ok = orientation_ok and (head_z > pelvis_z)

    # Height bounds check
    height_ok = (
        all_finite_verts
        and positive_scale
        and has_bounds
        and expectations.min_height_m <= height_m <= expectations.max_height_m
    )
    if height_ok and expectations.expected_height_m is not None and expectations.expected_height_m > 0.0:
        rel_err = abs(height_m - expectations.expected_height_m) / expectations.expected_height_m
        height_ok = rel_err <= expectations.height_tolerance_ratio

    # Skinning check
    skinning_ok = (
        (len(armature_mod_meshes) > 0 and len(vertex_groups_found) > 0 and weighted_vertex_total > 0)
        if expectations.require_skinned_weights
        else True
    )

    # Animation check
    action_summaries: list[dict[str, Any]] = []
    total_fcurves = 0
    total_keyframes = 0
    anim_finite = True
    for act in bpy.data.actions:
        fc_cnt, kf_cnt, fin = _extract_action_stats(act)
        total_fcurves += fc_cnt
        total_keyframes += kf_cnt
        anim_finite = anim_finite and fin
        action_summaries.append({"name": act.name, "fcurves": fc_cnt, "keyframes": kf_cnt})

    animations_ok = (
        (len(bpy.data.actions) >= expectations.min_action_count and total_keyframes > 0 and anim_finite)
        if expectations.require_animations
        else anim_finite
    )

    # Shape key / Morph Target check
    if expectations.expected_shape_keys:
        shape_keys_ok = all(
            any(exp.lower() in found.lower() for found in shape_keys_found)
            for exp in expectations.expected_shape_keys
        )
    elif expectations.require_shape_keys:
        shape_keys_ok = len(shape_keys_found) > 0
    else:
        shape_keys_ok = True

    # Material slots check
    materials_ok = (
        len(materials_found) >= expectations.min_material_count
        if expectations.require_materials
        else True
    )

    # LOD check
    if expectations.expected_lod_objects:
        all_candidate_names = [n.lower() for n in mesh_names] + [
            (m.data.name.lower() if m.data else "") for m in meshes
        ]
        lods_ok = all(
            any(exp.lower() in cand for cand in all_candidate_names)
            for exp in expectations.expected_lod_objects
        )
    else:
        lods_ok = True

    checks = {
        "scale_and_height_bounds": bool(height_ok),
        "coordinate_orientation_z_up": bool(orientation_ok),
        "armature_and_bones": bool(armature_ok),
        "skinned_vertex_groups": bool(skinning_ok),
        "imported_animations": bool(animations_ok),
        "shape_keys_morph_targets": bool(shape_keys_ok),
        "material_slots": bool(materials_ok),
        "lod_objects": bool(lods_ok),
    }

    errors: list[str] = []
    warnings: list[str] = []
    for check_name, passed in checks.items():
        if not passed:
            errors.append(f"Re-import verification failed check: {check_name}")

    metrics = {
        "mesh_count": len(meshes),
        "mesh_names": mesh_names,
        "armature_count": len(arms),
        "bone_count": total_bones,
        "bounds_min_m": [round(x, 5) for x in min_pt] if has_bounds else None,
        "bounds_max_m": [round(x, 5) for x in max_pt] if has_bounds else None,
        "extents_m": [round(extent_x, 5), round(extent_y, 5), round(height_m, 5)],
        "height_m": round(height_m, 5),
        "armature_modifier_meshes": armature_mod_meshes,
        "vertex_groups_count": len(vertex_groups_found),
        "weighted_vertex_total": weighted_vertex_total,
        "action_count": len(bpy.data.actions),
        "total_fcurves": total_fcurves,
        "total_keyframes": total_keyframes,
        "actions": action_summaries,
        "shape_keys": shape_keys_found,
        "materials": materials_found,
        "lod_objects": lod_objects_found,
    }

    status = "PASS" if not errors else "FAIL"
    return ExportVerificationReport(
        status=status,
        asset_path=str(asset_path),
        asset_format=asset_format,
        checks=checks,
        metrics=metrics,
        errors=errors,
        warnings=warnings,
    )


def _reimport_into_fresh_scene(asset_path: Path, asset_format: str) -> None:
    _require_bpy()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    fmt = asset_format.lower().lstrip(".")
    if fmt == "fbx":
        bpy.ops.import_scene.fbx(filepath=str(asset_path))
    elif fmt in ("glb", "gltf"):
        bpy.ops.import_scene.gltf(filepath=str(asset_path), disable_bone_shape=True)
    elif fmt in ("usd", "usdc", "usda"):
        bpy.ops.wm.usd_import(filepath=str(asset_path))
    else:
        raise ValueError(f"Unsupported verification re-import format: {asset_format!r}")


def verify_exported_asset(
    asset_path: Path,
    *,
    expectations: ExportVerificationExpectations | None = None,
    out_report_path: Path | None = None,
    runner: BlenderRunner | None = None,
    timeout_seconds: float = 120.0,
) -> ExportVerificationReport:
    """Verify an exported .fbx/.glb/.usd* asset in a fresh headless Blender 5.3.1 process."""
    resolved_asset = asset_path.resolve()
    if not resolved_asset.is_file():
        raise FileNotFoundError(f"Exported asset not found for verification: {resolved_asset}")

    fmt = resolved_asset.suffix.lower().lstrip(".")
    exp = expectations or ExportVerificationExpectations()
    report_file = (
        out_report_path.resolve()
        if out_report_path is not None
        else resolved_asset.with_name(f"{resolved_asset.stem}_verify_report.json")
    )
    job_cfg_path = report_file.with_name(f"{resolved_asset.stem}_verify_job.json")
    job_cfg_path.parent.mkdir(parents=True, exist_ok=True)
    job_cfg_path.write_text(
        json.dumps(
            {
                "asset_path": str(resolved_asset),
                "asset_format": fmt,
                "report_path": str(report_file),
                "expectations": exp.to_dict(),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    active_runner = runner or BlenderRunner()
    res = active_runner.run_blender_script(
        Path(__file__).resolve(),
        script_args=["--config", str(job_cfg_path)],
        source_blend=None,  # forces fresh --factory-startup --disable-autoexec
        log_path=report_file.with_suffix(".log.json"),
        timeout_seconds=timeout_seconds,
    )

    if not report_file.is_file():
        raise RuntimeError(
            f"Verification subprocess failed (rc={res.returncode}) without writing {report_file}: "
            f"{res.stderr.strip() or res.stdout.strip()}"
        )

    raw = json.loads(report_file.read_text(encoding="utf-8-sig"))
    return ExportVerificationReport(**raw)


def _main() -> int:  # pragma: no cover - Blender CLI entry
    _require_bpy()
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Fresh-Blender export re-import verifier")
    parser.add_argument("--config", required=True, help="Path to verify job JSON")
    args = parser.parse_args(argv)

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
    asset_path = Path(cfg["asset_path"])
    asset_format = str(cfg["asset_format"])
    report_path = Path(cfg["report_path"])
    exp = ExportVerificationExpectations(**cfg.get("expectations", {}))

    _reimport_into_fresh_scene(asset_path, asset_format)
    report = inspect_reimported_scene(asset_path, asset_format, exp)

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"BMC_VERIFY_STATUS={report.status}")
    return 0 if report.status == "PASS" else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_main())
