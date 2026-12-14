"""Blender 5.3.1 game asset exporter (.fbx, .glb, .usdc/.usd, .blend).

Safely importable on host Python and directly runnable inside headless Blender 5.3.1.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from game_character.export_engine.profiles import (  # noqa: E402
    EngineTarget,
    get_engine_profile,
)

try:  # pragma: no cover - imported inside Blender runtime
    import bpy

    HAS_BPY = True
except ImportError:  # pragma: no cover - host Python path
    bpy = None  # type: ignore[assignment]
    HAS_BPY = False


_IGNORED_PREFIXES = ("PHYS_", "WGT-", "WGT_", "CTRL_", "ICS_")


def _require_bpy() -> None:
    if not HAS_BPY:
        raise RuntimeError("blender_export functions requiring bpy must execute inside Blender")


def _is_exportable_mesh(obj: Any) -> bool:
    if obj.type != "MESH":
        return False
    if any(obj.name.startswith(prefix) for prefix in _IGNORED_PREFIXES):
        return False
    return True


def _collect_export_objects(
    armature_name: str | None = None,
    mesh_names: Sequence[str] | None = None,
) -> tuple[Any, list[Any]]:
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if armature_name:
        arm_obj = bpy.data.objects.get(armature_name)
    else:
        arm_obj = arms[0] if arms else None

    if mesh_names:
        meshes = [
            bpy.data.objects[name]
            for name in mesh_names
            if name in bpy.data.objects and bpy.data.objects[name].type == "MESH"
        ]
    else:
        meshes = [o for o in bpy.data.objects if _is_exportable_mesh(o)]
    return arm_obj, meshes


def _sync_mesh_data_names(meshes: Sequence[Any]) -> None:
    """Ensure unique mesh datablocks carry object names so glTF preserves LOD names."""
    for m in meshes:
        if m.data is not None and m.data.users == 1:
            m.data.name = m.name


def collect_source_summary(arm_obj: Any, meshes: Sequence[Any]) -> dict[str, Any]:
    """Inspect source Blender scene objects before export for verification parity."""
    _require_bpy()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    min_pt = [float("inf"), float("inf"), float("inf")]
    max_pt = [float("-inf"), float("-inf"), float("-inf")]

    shape_keys: list[str] = []
    materials: list[str] = []
    vertex_groups: list[str] = []
    lod_objects: list[str] = []

    for m in meshes:
        ev = m.evaluated_get(depsgraph)
        me = ev.to_mesh()
        try:
            for v in me.vertices:
                w = m.matrix_world @ v.co
                for idx in range(3):
                    min_pt[idx] = min(min_pt[idx], float(w[idx]))
                    max_pt[idx] = max(max_pt[idx], float(w[idx]))
        finally:
            ev.to_mesh_clear()

        if m.data.shape_keys:
            for kb in m.data.shape_keys.key_blocks:
                if kb.name != "Basis" and kb.name not in shape_keys:
                    shape_keys.append(kb.name)
        for slot in m.material_slots:
            if slot.material and slot.material.name not in materials:
                materials.append(slot.material.name)
        for vg in m.vertex_groups:
            if vg.name not in vertex_groups:
                vertex_groups.append(vg.name)
        if "_lod" in m.name.lower():
            lod_objects.append(m.name)

    all_bones = [b.name for b in arm_obj.data.bones] if arm_obj is not None else []
    deform_bones = [b.name for b in arm_obj.data.bones if b.use_deform] if arm_obj is not None else []
    actions = [a.name for a in bpy.data.actions]
    height_m = round(max_pt[2] - min_pt[2], 5) if max_pt[2] > min_pt[2] else 0.0

    return {
        "armature_name": arm_obj.name if arm_obj else None,
        "all_bones": all_bones,
        "deform_bones": deform_bones,
        "deform_bone_count": len(deform_bones),
        "mesh_names": [m.name for m in meshes],
        "lod_objects": lod_objects,
        "vertex_groups": vertex_groups,
        "shape_keys": shape_keys,
        "materials": materials,
        "actions": actions,
        "bounds_min_m": [round(x, 5) for x in min_pt] if min_pt[0] != float("inf") else [0.0, 0.0, 0.0],
        "bounds_max_m": [round(x, 5) for x in max_pt] if max_pt[0] != float("-inf") else [0.0, 0.0, 0.0],
        "height_m": height_m,
    }


def _select_for_export(arm_obj: Any, meshes: Sequence[Any]) -> None:
    if bpy.context.active_object is not None and bpy.context.active_object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    if arm_obj is not None:
        arm_obj.select_set(True)
        bpy.context.view_layer.objects.active = arm_obj
    elif meshes:
        bpy.context.view_layer.objects.active = meshes[0]


def export_assets_in_blender(config: dict[str, Any]) -> dict[str, Any]:
    """Execute requested exports inside Blender 5.3.1 and emit source summary."""
    _require_bpy()
    out_dir = Path(config["out_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    engine: EngineTarget = config.get("engine", "UE5")
    enable_root_motion = bool(config.get("enable_root_motion", True))
    profile = get_engine_profile(engine, enable_root_motion=enable_root_motion)

    arm_obj, meshes = _collect_export_objects(
        armature_name=config.get("armature_name"),
        mesh_names=config.get("mesh_names"),
    )
    if not meshes:
        raise RuntimeError("No exportable MESH objects found in Blender scene")

    _sync_mesh_data_names(meshes)
    summary = collect_source_summary(arm_obj, meshes)
    _select_for_export(arm_obj, meshes)

    base_name = str(config.get("asset_name") or (arm_obj.name if arm_obj else "Character"))
    formats = [f.lower().lstrip(".") for f in config.get("formats", ["fbx", "glb", "usdc", "blend"])]
    exported_files: dict[str, str] = {}

    for fmt in formats:
        if fmt == "fbx":
            fbx_path = out_dir / f"{base_name}_{engine}.fbx"
            kwargs = dict(profile.fbx_kwargs)
            kwargs["filepath"] = str(fbx_path)
            bpy.ops.export_scene.fbx(**kwargs)
            exported_files["fbx"] = str(fbx_path)
        elif fmt == "glb":
            glb_path = out_dir / f"{base_name}_{engine}.glb"
            kwargs = dict(profile.glb_kwargs)
            kwargs["filepath"] = str(glb_path)
            bpy.ops.export_scene.gltf(**kwargs)
            exported_files["glb"] = str(glb_path)
        elif fmt in ("usdc", "usd"):
            usd_path = out_dir / f"{base_name}_{engine}.{fmt}"
            kwargs = dict(profile.usd_kwargs)
            kwargs["filepath"] = str(usd_path)
            bpy.ops.wm.usd_export(**kwargs)
            exported_files[fmt] = str(usd_path)
        elif fmt == "blend":
            blend_path = out_dir / f"{base_name}_{engine}.blend"
            bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), copy=True)
            exported_files["blend"] = str(blend_path)
        else:
            raise ValueError(f"Unsupported export format: {fmt!r}")

    payload = {
        "status": "PASS",
        "engine": engine,
        "asset_name": base_name,
        "exported_files": exported_files,
        "source_summary": summary,
    }
    summary_path = out_dir / f"export_source_summary_{engine}.json"
    summary_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def _main() -> int:  # pragma: no cover - Blender CLI entry
    _require_bpy()
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Blender 5.3.1 game export worker")
    parser.add_argument("--config", required=True, help="Path to export job JSON")
    args = parser.parse_args(argv)
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
    result = export_assets_in_blender(cfg)
    print(f"BMC_EXPORT_STATUS={result['status']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_main())
