"""OBJ/MTL/PNG, structured JSON payload, and bpy script exporter for Blender integration."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from hrs.body.parametric_model import BodyMeshResult
from hrs.core.coordinates import CANONICAL_AXIS_SYSTEM
from hrs.core.schemas import BodyParameters, FaceParameters


def export_obj_with_texture(
    body_mesh: BodyMeshResult,
    obj_path: Path | str,
    texture_bgr: np.ndarray | None = None,
) -> dict[str, str]:
    """Export reconstructed mesh to Wavefront OBJ + MTL + optional PNG albedo texture."""
    out_obj = Path(obj_path).resolve()
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    stem = out_obj.stem
    mtl_path = out_obj.with_suffix(".mtl")
    tex_path = out_obj.parent / f"{stem}_albedo.png"

    has_tex = texture_bgr is not None
    if has_tex and texture_bgr is not None:
        cv2.imwrite(str(tex_path), texture_bgr)

    mtl_lines = [
        "# HRS Parametric Character Material",
        "newmtl hrs_character_mat",
        "Ka 0.1 0.1 0.1",
        "Kd 0.8 0.8 0.8",
        "Ks 0.1 0.1 0.1",
        "d 1.0",
    ]
    if has_tex:
        mtl_lines.append(f"map_Kd {tex_path.name}")
    mtl_path.write_text("\n".join(mtl_lines) + "\n", encoding="utf-8")

    lines: list[str] = [
        "# HRS Reconstructed Humanoid Mesh (Right-Handed Z-Up)",
        f"mtllib {mtl_path.name}",
        "o HRS_Character",
    ]
    for v in body_mesh.vertices:
        lines.append(f"v {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}")
    for vt in body_mesh.uvs:
        lines.append(f"vt {vt[0]:.6f} {vt[1]:.6f}")
    for vn in body_mesh.normals:
        lines.append(f"vn {vn[0]:.6f} {vn[1]:.6f} {vn[2]:.6f}")

    lines.append("usemtl hrs_character_mat")
    for f in body_mesh.faces:
        i0, i1, i2 = int(f[0]) + 1, int(f[1]) + 1, int(f[2]) + 1
        lines.append(f"f {i0}/{i0}/{i0} {i1}/{i1}/{i1} {i2}/{i2}/{i2}")

    out_obj.write_text("\n".join(lines) + "\n", encoding="utf-8")
    artifacts = {"obj": str(out_obj), "mtl": str(mtl_path)}
    if has_tex:
        artifacts["albedo_png"] = str(tex_path)
    return artifacts


def export_blender_payload_json(
    body_mesh: BodyMeshResult,
    body_params: BodyParameters,
    face_params: FaceParameters,
    json_path: Path | str,
    texture_path: Path | str | None = None,
) -> Path:
    """Export complete mesh, skeleton, skin weights, and decoupled face parameters to JSON."""
    out_json = Path(json_path).resolve()
    out_json.parent.mkdir(parents=True, exist_ok=True)

    payload: dict[str, Any] = {
        "coordinate_system": CANONICAL_AXIS_SYSTEM,
        "body_parameters": body_params.model_dump(mode="json"),
        "face_parameters": face_params.model_dump(mode="json"),
        "mesh": {
            "vertex_count": int(len(body_mesh.vertices)),
            "face_count": int(len(body_mesh.faces)),
            "vertices": np.round(body_mesh.vertices, 6).tolist(),
            "faces": body_mesh.faces.tolist(),
            "uvs": np.round(body_mesh.uvs, 6).tolist(),
            "normals": np.round(body_mesh.normals, 6).tolist(),
        },
        "skeleton": {
            "bone_names": list(body_mesh.bone_names),
            "bone_parents": dict(body_mesh.bone_parents),
            "joints": {k: np.round(v, 6).tolist() for k, v in body_mesh.joints.items()},
            "landmarks": {k: np.round(v, 6).tolist() for k, v in body_mesh.landmarks.items()},
            "skin_weights": np.round(body_mesh.skin_weights, 5).tolist(),
        },
        "texture_path": str(Path(texture_path).resolve()) if texture_path else None,
    }
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_json


def generate_bpy_import_script(
    payload_json_path: Path | str,
    script_path: Path | str,
    mesh_name: str = "HRS_Character",
    armature_name: str = "HRS_Armature",
) -> Path:
    """Generate a self-contained Blender Python (`bpy`) script to import the HRS payload."""
    out_script = Path(script_path).resolve()
    out_script.parent.mkdir(parents=True, exist_ok=True)
    payload_str = json.dumps(str(Path(payload_json_path).resolve()))
    mesh_str = json.dumps(mesh_name)
    arm_str = json.dumps(armature_name)

    code = f'''"""Auto-generated Blender 5.x import script for HRS payload."""

from __future__ import annotations

import json
from pathlib import Path

import bpy
from mathutils import Vector


def import_hrs_character(payload_path: str = {payload_str}) -> tuple[bpy.types.Object, bpy.types.Object]:
    data = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    mesh_data_in = data["mesh"]
    skel_in = data["skeleton"]

    mesh = bpy.data.meshes.new({mesh_str})
    mesh.from_pydata(mesh_data_in["vertices"], [], mesh_data_in["faces"])
    mesh.update()

    uv_layer = mesh.uv_layers.new(name="UVMap")
    uvs = mesh_data_in["uvs"]
    for poly in mesh.polygons:
        for loop_idx in poly.loop_indices:
            v_idx = mesh.loops[loop_idx].vertex_index
            uv_layer.data[loop_idx].uv = tuple(uvs[v_idx])

    mesh_obj = bpy.data.objects.new({mesh_str}, mesh)
    bpy.context.scene.collection.objects.link(mesh_obj)

    arm_data = bpy.data.armatures.new({arm_str})
    arm_obj = bpy.data.objects.new({arm_str}, arm_data)
    bpy.context.scene.collection.objects.link(arm_obj)

    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    joints = skel_in["joints"]
    parents = skel_in["bone_parents"]
    bone_names = skel_in["bone_names"]
    edit_bones = arm_data.edit_bones

    for bname in bone_names:
        eb = edit_bones.new(bname)
        head = Vector(joints[bname])
        eb.head = head
        eb.tail = head + Vector((0.0, 0.0, 0.08))
    for bname in bone_names:
        parent = parents.get(bname)
        if parent and parent in edit_bones:
            edit_bones[bname].parent = edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")

    # Assign vertex groups from skin_weights
    weights = skel_in["skin_weights"]
    for b_idx, bname in enumerate(bone_names):
        vg = mesh_obj.vertex_groups.new(name=bname)
        for v_idx, row in enumerate(weights):
            w = float(row[b_idx])
            if w > 1e-4:
                vg.add([v_idx], w, "REPLACE")

    mod = mesh_obj.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = arm_obj
    mesh_obj.parent = arm_obj

    tex_path = data.get("texture_path")
    if tex_path and Path(tex_path).is_file():
        mat = bpy.data.materials.new(name="HRS_Material")
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        tex_node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        tex_node.image = bpy.data.images.load(tex_path)
        if bsdf is not None:
            mat.node_tree.links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])
        mesh_obj.data.materials.append(mat)

    return mesh_obj, arm_obj


if __name__ == "__main__":
    import_hrs_character()
'''
    ast.parse(code)
    out_script.write_text(code, encoding="utf-8")
    return out_script
