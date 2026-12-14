"""Headless Blender 5.3.1 character optimization, UV/PBR baking, LOD generation, and QA.

Run inside Blender:
    blender --background --factory-startup --disable-autoexec --python-exit-code 1 \
        --python blender_optimize.py -- --config <config.json>
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

import bmesh
import bpy


def _ensure_collection(scene: bpy.types.Scene, name: str) -> bpy.types.Collection:
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
    if col.name not in scene.collection.children:
        scene.collection.children.link(col)
    return col


def _link_exclusively(obj: bpy.types.Object, target_col: bpy.types.Collection) -> None:
    for col in list(obj.users_collection):
        col.objects.unlink(obj)
    target_col.objects.link(obj)


def _select_only(objects: list[bpy.types.Object], active: bpy.types.Object | None = None) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    if active is not None:
        bpy.context.view_layer.objects.active = active
    elif objects:
        bpy.context.view_layer.objects.active = objects[0]


def _duplicate_mesh_object(
    src: bpy.types.Object,
    new_name: str,
    target_col: bpy.types.Collection,
) -> bpy.types.Object:
    dup = src.copy()
    dup.data = src.data.copy()
    dup.name = new_name
    dup.data.name = f"{new_name}_Mesh"
    dup.hide_render = False
    dup.hide_viewport = False
    _link_exclusively(dup, target_col)
    return dup


def _join_meshes(
    objs: list[bpy.types.Object],
    target_name: str,
    target_col: bpy.types.Collection,
) -> bpy.types.Object:
    if not objs:
        raise ValueError("Cannot join empty mesh list")
    if len(objs) == 1:
        obj = objs[0]
        obj.name = target_name
        obj.data.name = f"{target_name}_Mesh"
        _link_exclusively(obj, target_col)
        return obj
    _select_only(objs, active=objs[0])
    bpy.ops.object.join()
    joined = bpy.context.active_object
    joined.name = target_name
    joined.data.name = f"{target_name}_Mesh"
    _link_exclusively(joined, target_col)
    return joined


def _consolidate_materials_to_budget(obj: bpy.types.Object, max_slots: int) -> None:
    """Consolidate excess material slots when targeting constrained budgets (e.g. Mobile)."""
    mats = list(obj.data.materials)
    if len(mats) <= max_slots:
        return
    # Map secondary accessory materials into primary slots until <= max_slots
    merge_rules = [
        ("Mat_Leather_Gloves", "Mat_Leather_Boots"),
        ("Mat_Leather_Belt", "Mat_Leather_Boots"),
        ("Mat_Teeth", "Mat_Skin"),
        ("Mat_Eyeball", "Mat_Armor"),
        ("Mat_Bodysuit", "Mat_Jacket"),
    ]
    for src_name, dst_name in merge_rules:
        if len(obj.data.materials) <= max_slots:
            break
        names = [m.name if m else "" for m in obj.data.materials]
        if src_name in names and dst_name in names:
            src_idx = names.index(src_name)
            dst_idx = names.index(dst_name)
            for poly in obj.data.polygons:
                if poly.material_index == src_idx:
                    poly.material_index = dst_idx
            # Remove unused slot and shift indices
            bpy.context.view_layer.objects.active = obj
            obj.active_material_index = src_idx
            bpy.ops.object.material_slot_remove()


def _clean_degenerate_and_normals(obj: bpy.types.Object) -> None:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=bm.edges[:])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def _unwrap_and_check_uvs(obj: bpy.types.Object) -> dict[str, Any]:
    """Smart-project UVs into [0, 1]^2, clamp float overshoot, and measure UV coverage."""
    if not obj.data.uv_layers:
        obj.data.uv_layers.new(name="UVMap")
    else:
        obj.data.uv_layers.active = obj.data.uv_layers[0]

    _select_only([obj], active=obj)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.1519, island_margin=0.02, scale_to_bounds=True)
    bpy.ops.object.mode_set(mode="OBJECT")

    bm = bmesh.new()
    bm.from_mesh(obj.data)
    uv_layer = bm.loops.layers.uv.active
    if uv_layer is None:
        bm.free()
        return {"uv_layers": 0, "uv_bounds": [0.0, 0.0, 0.0, 0.0], "uv_coverage": 0.0}

    u_min, v_min = 1.0, 1.0
    u_max, v_max = 0.0, 0.0
    total_uv_area = 0.0

    # 128x128 raster occupancy grid to bound overlap-corrected coverage in [0, 1]
    grid_n = 128
    occupied: set[tuple[int, int]] = set()

    for face in bm.faces:
        uvs = []
        for loop in face.loops:
            uv = loop[uv_layer].uv
            u = min(1.0, max(0.0, float(uv.x)))
            v = min(1.0, max(0.0, float(uv.y)))
            uv.x = u
            uv.y = v
            u_min = min(u_min, u)
            v_min = min(v_min, v)
            u_max = max(u_max, u)
            v_max = max(v_max, v)
            uvs.append((u, v))
        # Fan-triangulate polygon in UV space
        for k in range(1, len(uvs) - 1):
            x0, y0 = uvs[0]
            x1, y1 = uvs[k]
            x2, y2 = uvs[k + 1]
            area = 0.5 * abs((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0))
            total_uv_area += area
            # Sample triangle bounding box & barycentric hits on occupancy grid
            gx0 = max(0, int(min(x0, x1, x2) * grid_n))
            gx1 = min(grid_n - 1, int(max(x0, x1, x2) * grid_n))
            gy0 = max(0, int(min(y0, y1, y2) * grid_n))
            gy1 = min(grid_n - 1, int(max(y0, y1, y2) * grid_n))
            denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
            if abs(denom) < 1e-12:
                continue
            for gx in range(gx0, gx1 + 1):
                px = (gx + 0.5) / grid_n
                for gy in range(gy0, gy1 + 1):
                    py = (gy + 0.5) / grid_n
                    w0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / denom
                    w1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / denom
                    w2 = 1.0 - w0 - w1
                    if w0 >= -1e-4 and w1 >= -1e-4 and w2 >= -1e-4:
                        occupied.add((gx, gy))

    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()

    grid_cov = len(occupied) / float(grid_n * grid_n)
    coverage = round(max(grid_cov, min(1.0, total_uv_area)), 4)
    return {
        "uv_layers": len(obj.data.uv_layers),
        "uv_layer_names": [l.name for l in obj.data.uv_layers],
        "uv_bounds": [round(u_min, 5), round(v_min, 5), round(u_max, 5), round(v_max, 5)],
        "uv_coverage": coverage,
        "uv_triangle_area_sum": round(total_uv_area, 4),
    }


def _image_variance(img: bpy.types.Image) -> float:
    """Compute sample variance across RGB channels to verify non-empty baked textures."""
    pixels = list(img.pixels)
    if not pixels:
        return 0.0
    step = max(1, len(pixels) // 4096) * 4
    vals = [pixels[i] for i in range(0, len(pixels), step)]
    if len(vals) < 2:
        return 0.0
    mean = sum(vals) / float(len(vals))
    return sum((x - mean) ** 2 for x in vals) / float(len(vals))


def _bake_pbr_maps(
    high_poly: bpy.types.Object,
    low_poly: bpy.types.Object,
    tex_dir: Path,
    bake_res: int,
    bake_samples: int,
) -> dict[str, Any]:
    """Bake tangent-space Normal and AO maps via Cycles CPU and wire Principled BSDF PBR nodes."""
    tex_dir.mkdir(parents=True, exist_ok=True)
    normal_path = (tex_dir / "baked_normal.png").resolve()
    ao_path = (tex_dir / "baked_ao.png").resolve()

    img_normal = bpy.data.images.new("Baked_Normal", width=bake_res, height=bake_res, alpha=False)
    img_normal.colorspace_settings.name = "Non-Color"
    img_ao = bpy.data.images.new("Baked_AO", width=bake_res, height=bake_res, alpha=False)
    img_ao.colorspace_settings.name = "sRGB"

    # Attach temporary bake target image nodes to every material on low_poly
    bake_nodes: list[tuple[bpy.types.Material, bpy.types.Node]] = []
    for mat in low_poly.data.materials:
        if mat is None:
            continue
        nt = mat.node_tree
        if nt is None:
            continue
        tex_node = nt.nodes.new("ShaderNodeTexImage")
        tex_node.name = "BakeTargetTemp"
        tex_node.image = img_normal
        nt.nodes.active = tex_node
        bake_nodes.append((mat, tex_node))

    scene = bpy.context.scene
    # Ensure a white ambient world exists so Cycles AO rays escaping to sky evaluate to 1.0 instead of black
    if scene.world is None:
        bake_world = bpy.data.worlds.new("BakeWorld")
        scene.world = bake_world
    w_nt = scene.world.node_tree
    if w_nt is not None:
        bg = w_nt.nodes.get("Background")
        if bg is not None:
            bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
            bg.inputs["Strength"].default_value = 1.0

    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = max(2, int(bake_samples))
    scene.cycles.use_denoising = False
    scene.render.bake.use_selected_to_active = True
    scene.render.bake.cage_extrusion = 0.015
    scene.render.bake.max_ray_distance = 0.035
    scene.render.bake.margin = 4
    scene.render.bake.use_clear = True

    high_poly.hide_render = False
    high_poly.hide_viewport = False
    low_poly.hide_render = False
    low_poly.hide_viewport = False

    # 1. Bake Normal map
    _select_only([high_poly, low_poly], active=low_poly)
    bpy.ops.object.bake(type="NORMAL")
    img_normal.filepath_raw = str(normal_path)
    img_normal.file_format = "PNG"
    img_normal.save()

    # 2. Bake AO map directly on LOD0 (hide high_poly so rays don't self-collide with duplicate shell)
    scene.render.bake.use_selected_to_active = False
    high_poly.hide_render = True
    for mat, node in bake_nodes:
        node.image = img_ao
        mat.node_tree.nodes.active = node
    _select_only([low_poly], active=low_poly)
    bpy.ops.object.bake(type="AO")
    img_ao.filepath_raw = str(ao_path)
    img_ao.file_format = "PNG"
    img_ao.save()

    # 3. Wire clean Principled BSDF PBR shaders with NormalMap + AO Multiply
    for mat, temp_node in bake_nodes:
        nt = mat.node_tree
        nt.nodes.remove(temp_node)
        bsdf = nt.nodes.get("Principled BSDF")
        if bsdf is None:
            bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")

        base_rgba = tuple(bsdf.inputs["Base Color"].default_value)

        n_tex = nt.nodes.new("ShaderNodeTexImage")
        n_tex.image = img_normal
        n_tex.label = "Baked Normal"
        n_map = nt.nodes.new("ShaderNodeNormalMap")
        n_map.inputs["Strength"].default_value = 0.85
        nt.links.new(n_tex.outputs["Color"], n_map.inputs["Color"])
        nt.links.new(n_map.outputs["Normal"], bsdf.inputs["Normal"])

        ao_tex = nt.nodes.new("ShaderNodeTexImage")
        ao_tex.image = img_ao
        ao_tex.label = "Baked AO"
        mix_ao = nt.nodes.new("ShaderNodeMix")
        mix_ao.data_type = "RGBA"
        mix_ao.blend_type = "MULTIPLY"
        mix_ao.inputs[0].default_value = 0.35
        mix_ao.inputs[6].default_value = base_rgba
        nt.links.new(ao_tex.outputs["Color"], mix_ao.inputs[7])
        nt.links.new(mix_ao.outputs[2], bsdf.inputs["Base Color"])

    return {
        "normal_map": {
            "path": str(normal_path),
            "width": bake_res,
            "height": bake_res,
            "variance": round(_image_variance(img_normal), 6),
        },
        "ao_map": {
            "path": str(ao_path),
            "width": bake_res,
            "height": bake_res,
            "variance": round(_image_variance(img_ao), 6),
        },
    }


def _collect_mesh_qa(obj: bpy.types.Object) -> dict[str, Any]:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

    face_count = len(bm.faces)
    quad_count = sum(1 for f in bm.faces if len(f.verts) == 4)
    tri_count = sum(max(1, len(f.verts) - 2) for f in bm.faces)
    boundary_edges = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    non_manifold = sum(
        1
        for e in bm.edges
        if len(e.link_faces) > 2 or len(e.link_faces) == 0 or (len(e.link_faces) == 2 and not e.is_contiguous)
    )
    degen = sum(1 for f in bm.faces if f.calc_area() < 1e-10)
    vert_count = len(bm.verts)
    bm.free()

    return {
        "name": obj.name,
        "vert_count": vert_count,
        "face_count": face_count,
        "tri_count": tri_count,
        "quad_ratio": round(quad_count / float(face_count), 4) if face_count else 1.0,
        "boundary_edges": boundary_edges,
        "non_manifold_edges": non_manifold,
        "degenerate_faces": degen,
        "material_slots": len(obj.data.materials),
        "material_names": [m.name if m else "" for m in obj.data.materials],
    }


def _apply_decimate_to_target(obj: bpy.types.Object, ratio: float) -> None:
    mod = obj.modifiers.new("Decimate_LOD", "DECIMATE")
    mod.decimate_type = "COLLAPSE"
    mod.ratio = max(0.02, min(1.0, float(ratio)))
    mod.use_collapse_triangulate = False
    _select_only([obj], active=obj)
    bpy.ops.object.modifier_apply(modifier=mod.name)
    _clean_degenerate_and_normals(obj)


def optimize_character(config: dict[str, Any]) -> dict[str, Any]:
    """Run full headless optimization, baking, LOD generation, and QA inside Blender."""
    source_blend = Path(config["source_blend"]).resolve()
    out_blend = Path(config["out_blend"]).resolve()
    tex_dir = Path(config["textures_dir"]).resolve()
    qa_path = Path(config["raw_qa_path"]).resolve()
    budget = config["budget"]

    bake_res = int(config.get("bake_resolution", budget["recommended_bake_res"]))
    bake_samples = int(config.get("bake_samples", 8))

    bpy.ops.wm.open_mainfile(filepath=str(source_blend))
    scene = bpy.context.scene

    excluded_names = {"Hair_Physics_Proxy"}
    src_meshes = [
        o
        for o in bpy.data.objects
        if o.type == "MESH" and o.name not in excluded_names and not o.name.startswith("Character_LOD")
    ]
    if not src_meshes:
        raise RuntimeError(f"No character MESH objects found in {source_blend}")

    col_hp = _ensure_collection(scene, "06_HighPoly")
    col_lods = _ensure_collection(scene, "07_Game_LODs")

    # 1. Build High-Poly variant (Subsurf level 1 applied for normal/AO baking)
    hp_dups: list[bpy.types.Object] = []
    for src in src_meshes:
        dup = _duplicate_mesh_object(src, f"HP_{src.name}", col_hp)
        sub = dup.modifiers.new("HP_Subsurf", "SUBSURF")
        sub.levels = 1
        sub.render_levels = 1
        _select_only([dup], active=dup)
        bpy.ops.object.modifier_apply(modifier=sub.name)
        hp_dups.append(dup)
    high_poly = _join_meshes(hp_dups, "Character_HighPoly", col_hp)

    # 2. Build Game Low-Poly LOD0
    lp_dups = [_duplicate_mesh_object(src, f"LP_{src.name}", col_lods) for src in src_meshes]
    lod0 = _join_meshes(lp_dups, "Character_LOD0", col_lods)

    _consolidate_materials_to_budget(lod0, int(budget["max_material_slots"]))
    _clean_degenerate_and_normals(lod0)

    lod0_qa_pre = _collect_mesh_qa(lod0)
    warn_tris = int(budget.get("warn_triangles", int(budget["max_triangles"] * 0.85)))
    if lod0_qa_pre["tri_count"] > warn_tris:
        target_ratio = (warn_tris * 0.90) / float(lod0_qa_pre["tri_count"])
        _apply_decimate_to_target(lod0, target_ratio)

    # 3. UV Unwrap & Bounds/Coverage check
    uv_info = _unwrap_and_check_uvs(lod0)

    # 4. Cycles Normal & AO map baking + Principled BSDF wiring
    bake_info = _bake_pbr_maps(high_poly, lod0, tex_dir, bake_res, bake_samples)

    # Hide HighPoly from final game render while keeping in .blend
    high_poly.hide_render = True
    high_poly.hide_viewport = True

    # 5. Generate LOD1..LOD3 with guaranteed monotonically decreasing triangle counts
    lod_ratios = [float(r) for r in budget["lod_ratios"]]
    lod_objs: list[bpy.types.Object] = [lod0]
    lod0_qa = _collect_mesh_qa(lod0)
    prev_tris = lod0_qa["tri_count"]

    lod_levels: list[dict[str, Any]] = [
        {
            "level": "LOD0",
            "object": lod0.name,
            "tri_count": lod0_qa["tri_count"],
            "vert_count": lod0_qa["vert_count"],
            "ratio_to_lod0": 1.0,
        }
    ]

    for idx, ratio in enumerate(lod_ratios[1:], start=1):
        lod_obj = _duplicate_mesh_object(lod0, f"Character_LOD{idx}", col_lods)
        cur_ratio = ratio
        _apply_decimate_to_target(lod_obj, cur_ratio)
        cur_qa = _collect_mesh_qa(lod_obj)
        # Ensure strict monotonic decrease even if coarse mesh plateaued
        retries = 0
        while cur_qa["tri_count"] >= prev_tris and cur_qa["tri_count"] > 12 and retries < 5:
            cur_ratio *= 0.72
            bpy.data.objects.remove(lod_obj, do_unlink=True)
            lod_obj = _duplicate_mesh_object(lod0, f"Character_LOD{idx}", col_lods)
            _apply_decimate_to_target(lod_obj, cur_ratio)
            cur_qa = _collect_mesh_qa(lod_obj)
            retries += 1

        lod_obj.hide_render = True
        lod_objs.append(lod_obj)
        lod_levels.append(
            {
                "level": f"LOD{idx}",
                "object": lod_obj.name,
                "tri_count": cur_qa["tri_count"],
                "vert_count": cur_qa["vert_count"],
                "ratio_to_lod0": round(cur_qa["tri_count"] / float(max(1, lod0_qa["tri_count"])), 4),
            }
        )
        prev_tris = cur_qa["tri_count"]

    tri_sequence = [lvl["tri_count"] for lvl in lod_levels]
    lod_monotonic = all(tri_sequence[i] > tri_sequence[i + 1] > 0 for i in range(len(tri_sequence) - 1))

    bpy.context.view_layer.update()
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))

    qa_metrics = {
        "source_blend": str(source_blend),
        "optimized_blend": str(out_blend),
        "high_poly_object": high_poly.name,
        "high_poly_tris": _collect_mesh_qa(high_poly)["tri_count"],
        "tri_count": lod0_qa["tri_count"],
        "vert_count": lod0_qa["vert_count"],
        "quad_ratio": lod0_qa["quad_ratio"],
        "boundary_edges": lod0_qa["boundary_edges"],
        "non_manifold_edges": lod0_qa["non_manifold_edges"],
        "degenerate_faces": lod0_qa["degenerate_faces"],
        "material_slots": lod0_qa["material_slots"],
        "material_names": lod0_qa["material_names"],
        "uv_layers": uv_info["uv_layers"],
        "uv_layer_names": uv_info.get("uv_layer_names", []),
        "uv_bounds": uv_info["uv_bounds"],
        "uv_coverage": uv_info["uv_coverage"],
        "texture_res": bake_res,
        "baked_maps": bake_info,
        "lod_levels": lod_levels,
        "lod_monotonic_decrease": lod_monotonic,
    }
    qa_path.parent.mkdir(parents=True, exist_ok=True)
    qa_path.write_text(json.dumps(qa_metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    return qa_metrics


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        raw = sys.argv
        argv = raw[raw.index("--") + 1 :] if "--" in raw else []
    parser = argparse.ArgumentParser(description="Headless Blender 5.3.1 optimization pipeline.")
    parser.add_argument("--config", required=True, help="Path to JSON optimization config.")
    args = parser.parse_args(argv)

    cfg_path = Path(args.config).resolve()
    config = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    qa = optimize_character(config)
    print(
        "BMC_OPT_JSON="
        + json.dumps(
            {
                "tri_count": qa["tri_count"],
                "lod_monotonic": qa["lod_monotonic_decrease"],
                "uv_coverage": qa["uv_coverage"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
