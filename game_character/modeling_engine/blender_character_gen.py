"""Headless Blender 5.3.1 procedural anatomical character generator.

Run inside Blender:
    blender --background --factory-startup --disable-autoexec --python-exit-code 1 \
        --python blender_character_gen.py -- --config <config.json>
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector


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


def _create_principled_material(
    name: str,
    base_color: tuple[float, float, float, float],
    *,
    metallic: float = 0.0,
    roughness: float = 0.55,
    subsurface_weight: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    nt = mat.node_tree
    if nt is not None:
        bsdf = nt.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = base_color
            bsdf.inputs["Metallic"].default_value = metallic
            bsdf.inputs["Roughness"].default_value = roughness
            if "Subsurface Weight" in bsdf.inputs:
                bsdf.inputs["Subsurface Weight"].default_value = subsurface_weight
    return mat


def _finalize_bmesh_object(
    bm: bmesh.types.BMesh,
    name: str,
    col: bpy.types.Collection,
    mat: bpy.types.Material,
    clay_color: tuple[float, float, float, float],
    *,
    smooth: bool = True,
) -> bpy.types.Object:
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    if smooth:
        for poly in mesh.polygons:
            poly.use_smooth = True

    obj = bpy.data.objects.new(name, mesh)
    obj.color = clay_color
    obj.data.materials.append(mat)
    _link_exclusively(obj, col)
    return obj


def _smart_uv_object(obj: bpy.types.Object) -> None:
    if obj.type != "MESH" or len(obj.data.polygons) == 0:
        return
    if not obj.data.uv_layers:
        obj.data.uv_layers.new(name="UVMap")
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.1519, island_margin=0.02, scale_to_bounds=True)
    bpy.ops.object.mode_set(mode="OBJECT")


def _loft_rings(
    bm: bmesh.types.BMesh,
    rings_verts: list[list[bmesh.types.BMVert]],
    *,
    cap_start: bool = True,
    cap_end: bool = True,
) -> list[bmesh.types.BMFace]:
    """Connect sequential rings of equal length with quad faces and optional quad-grid caps."""
    created_faces: list[bmesh.types.BMFace] = []
    n = len(rings_verts[0])
    for r_idx in range(len(rings_verts) - 1):
        r0 = rings_verts[r_idx]
        r1 = rings_verts[r_idx + 1]
        for i in range(n):
            j = (i + 1) % n
            f = bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
            created_faces.append(f)

    def _cap_ring(ring: list[bmesh.types.BMVert], reverse: bool) -> None:
        m = len(ring)
        if m == 4:
            verts = list(reversed(ring)) if reverse else list(ring)
            created_faces.append(bm.faces.new(verts))
            return
        # Build concentric inner ring for clean quad-dominant cap (no triangle fan!)
        center = sum((v.co for v in ring), Vector((0.0, 0.0, 0.0))) / float(m)
        inner = [bm.verts.new(v.co.lerp(center, 0.65)) for v in ring]
        for i in range(m):
            j = (i + 1) % m
            quad = (ring[j], ring[i], inner[i], inner[j]) if reverse else (ring[i], ring[j], inner[j], inner[i])
            created_faces.append(bm.faces.new(quad))
        if m % 2 == 0 and m >= 6:
            # Bridge opposite halves of inner ring into quads
            half = m // 2
            for i in range(half - 1):
                a = inner[i]
                b = inner[i + 1]
                c = inner[m - 1 - (i + 1)]
                d = inner[m - 1 - i]
                if len({a, b, c, d}) == 4:
                    quad = (d, c, b, a) if reverse else (a, b, c, d)
                    created_faces.append(bm.faces.new(quad))
                elif len({a, b, c, d}) == 3:
                    tri = [v for v in (a, b, c, d)]
                    uniq = []
                    for v in tri:
                        if v not in uniq:
                            uniq.append(v)
                    if len(uniq) == 3:
                        if reverse:
                            uniq.reverse()
                        created_faces.append(bm.faces.new(uniq))
        else:
            verts = list(reversed(inner)) if reverse else list(inner)
            created_faces.append(bm.faces.new(verts))

    if cap_start:
        _cap_ring(rings_verts[0], reverse=True)
    if cap_end:
        _cap_ring(rings_verts[-1], reverse=False)
    return created_faces


def _build_elliptical_ring(
    bm: bmesh.types.BMesh,
    center: Vector,
    rx: float,
    ry: float,
    segments: int,
    *,
    pectoral_bulge: float = 0.0,
    glute_bulge: float = 0.0,
    spine_groove: float = 0.0,
    sternum_groove: float = 0.0,
    tilt_x: float = 0.0,
) -> list[bmesh.types.BMVert]:
    """Create a 3D anatomical cross-section ring (character faces -Y)."""
    rot = Matrix.Rotation(tilt_x, 3, "X")
    verts: list[bmesh.types.BMVert] = []
    for i in range(segments):
        theta = (2.0 * math.pi * i) / segments
        cx = math.cos(theta)
        sy = math.sin(theta)
        x = rx * cx
        y = ry * sy
        # -Y is front, +Y is back
        if sy < 0.0:
            y -= pectoral_bulge * ((-sy) ** 1.3) * (0.4 + 0.6 * abs(cx))
            if abs(cx) < 0.28:
                y += sternum_groove * (1.0 - abs(cx) / 0.28) * (-sy)
        else:
            y += glute_bulge * (sy ** 1.4) * (0.35 + 0.65 * abs(cx))
            if abs(cx) < 0.25:
                y -= spine_groove * (1.0 - abs(cx) / 0.25) * sy
        pt = center + (rot @ Vector((x, y, 0.0)))
        verts.append(bm.verts.new(pt))
    return verts


def _build_limb_tube(
    bm: bmesh.types.BMesh,
    points: list[tuple[Vector, float, float]],
    segments: int = 12,
    *,
    cap_start: bool = True,
    cap_end: bool = True,
) -> tuple[list[list[bmesh.types.BMVert]], list[bmesh.types.BMFace]]:
    """Loft a tube along a 3D spine of (position, rx, ry) samples."""
    rings: list[list[bmesh.types.BMVert]] = []
    n_pts = len(points)
    for idx, (pos, rx, ry) in enumerate(points):
        if idx == 0:
            tangent = (points[1][0] - pos).normalized()
        elif idx == n_pts - 1:
            tangent = (pos - points[-2][0]).normalized()
        else:
            tangent = (points[idx + 1][0] - points[idx - 1][0]).normalized()
        ref = Vector((0.0, -1.0, 0.0))
        if abs(tangent.dot(ref)) > 0.92:
            ref = Vector((1.0, 0.0, 0.0))
        binorm = tangent.cross(ref).normalized()
        norm = binorm.cross(tangent).normalized()

        ring: list[bmesh.types.BMVert] = []
        for s in range(segments):
            ang = (2.0 * math.pi * s) / segments
            offset = binorm * (rx * math.cos(ang)) + norm * (ry * math.sin(ang))
            ring.append(bm.verts.new(pos + offset))
        rings.append(ring)

    faces = _loft_rings(bm, rings, cap_start=cap_start, cap_end=cap_end)
    return rings, faces


def _build_articulated_hand(
    bm: bmesh.types.BMesh,
    wrist_pos: Vector,
    arm_dir: Vector,
    side: int,
    hand_scale: float,
) -> list[bmesh.types.BMVert]:
    """Build a quad-only palm and 5 articulated fingers (thumb + 4 fingers) with phalanges."""
    # Establish local hand frame: forward = along fingers, palm_normal = downward/inward, side_axis = thumb-to-pinky
    fwd = arm_dir.normalized()
    # Palm faces inward toward body (-side * X) and slightly -Y
    up_hint = Vector((0.0, 1.0, 0.0)) if abs(fwd.y) < 0.8 else Vector((0.0, 0.0, 1.0))
    palm_in = Vector((-side * 0.45, -0.35, -0.82)).normalized()
    across = fwd.cross(palm_in).normalized()
    palm_normal = across.cross(fwd).normalized()
    if across.y * (-1.0) < 0:  # Keep thumb toward -Y (front)
        across = -across
        palm_normal = across.cross(fwd).normalized()

    palm_len = 0.088 * hand_scale
    palm_w = 0.078 * hand_scale
    palm_t = 0.024 * hand_scale

    # Build a 7-column x 1-row quad grid lofted from wrist to knuckle bar (4 finger slots + 3 web spacers)
    cols = 7
    row_fractions = [0.0, 0.45, 1.0]
    row_widths = [0.70 * palm_w, 0.95 * palm_w, 1.0 * palm_w]
    row_thicks = [1.05 * palm_t, 1.00 * palm_t, 0.85 * palm_t]

    grid: list[list[tuple[bmesh.types.BMVert, bmesh.types.BMVert]]] = []
    for f_len, w_cur, t_cur in zip(row_fractions, row_widths, row_thicks):
        row_pairs: list[tuple[bmesh.types.BMVert, bmesh.types.BMVert]] = []
        for c in range(cols + 1):
            u = (c / float(cols)) - 0.5  # -0.5 (thumb side) .. +0.5 (pinky side)
            arch = 0.004 * hand_scale * (1.0 - 4.0 * u * u)
            center = wrist_pos + fwd * (f_len * palm_len) + across * (u * w_cur) + palm_normal * arch
            v_top = bm.verts.new(center + palm_normal * (t_cur * 0.5))
            v_bot = bm.verts.new(center - palm_normal * (t_cur * 0.5))
            row_pairs.append((v_top, v_bot))
        grid.append(row_pairs)

    all_verts: list[bmesh.types.BMVert] = [v for row in grid for pair in row for v in pair]

    # Top and bottom faces of palm
    for r in range(len(grid) - 1):
        for c in range(cols):
            t00, b00 = grid[r][c]
            t01, b01 = grid[r][c + 1]
            t10, b10 = grid[r + 1][c]
            t11, b11 = grid[r + 1][c + 1]
            bm.faces.new((t00, t01, t11, t10))
            bm.faces.new((b00, b10, b11, b01))

    # Wrist cap (r=0)
    for c in range(cols):
        t0, b0 = grid[0][c]
        t1, b1 = grid[0][c + 1]
        bm.faces.new((t0, b0, b1, t1))

    # Lateral sides (c=0 thumb side, c=cols pinky side)
    thumb_root_face: bmesh.types.BMFace | None = None
    for r in range(len(grid) - 1):
        # Thumb side (c=0)
        f_side_t = bm.faces.new((grid[r][0][0], grid[r + 1][0][0], grid[r + 1][0][1], grid[r][0][1]))
        if r == 0:
            thumb_root_face = f_side_t
        # Pinky side (c=cols)
        bm.faces.new((grid[r][cols][0], grid[r][cols][1], grid[r + 1][cols][1], grid[r + 1][cols][0]))

    # Distal knuckle faces (c=0..cols-1); even columns 0,2,4,6 are finger roots, odd 1,3,5 are web caps
    finger_specs = [
        (0, 0.072 * hand_scale, 0.0085 * hand_scale, 0.03),   # Index
        (2, 0.080 * hand_scale, 0.0090 * hand_scale, 0.00),   # Middle
        (4, 0.074 * hand_scale, 0.0084 * hand_scale, -0.03),  # Ring
        (6, 0.058 * hand_scale, 0.0072 * hand_scale, -0.07),  # Pinky
    ]
    finger_root_faces: dict[int, bmesh.types.BMFace] = {}
    for c in range(cols):
        t0, b0 = grid[-1][c]
        t1, b1 = grid[-1][c + 1]
        f_end = bm.faces.new((t0, t1, b1, b0))
        if c in (0, 2, 4, 6):
            finger_root_faces[c] = f_end

    def _extrude_finger_from_quad(
        root_face: bmesh.types.BMFace,
        f_dir: Vector,
        total_len: float,
        radius_scale: float,
        segs: list[float],
    ) -> None:
        # Extrude 3 phalanges (or 2 for thumb) with subtle knuckle curl and tapered fingertip quad
        cur_verts = list(root_face.verts)
        bm.faces.remove(root_face)
        curl_axis = across
        cur_dir = f_dir.normalized()
        for idx, seg_frac in enumerate(segs):
            seg_len = total_len * seg_frac
            curl_rot = Matrix.Rotation(0.14 * (idx + 1), 3, curl_axis)
            step_dir = (curl_rot @ cur_dir).normalized()
            center_prev = sum((v.co for v in cur_verts), Vector((0, 0, 0))) / 4.0
            taper = 0.92 - 0.14 * idx
            if idx == len(segs) - 1:
                taper = 0.58
            next_verts: list[bmesh.types.BMVert] = []
            for v in cur_verts:
                rel = (v.co - center_prev) * taper
                # Keep radial proportions tidy
                if rel.length > 1e-6:
                    rel = rel.normalized() * min(rel.length, radius_scale * (1.15 - 0.15 * idx))
                nv = bm.verts.new(center_prev + step_dir * seg_len + rel)
                next_verts.append(nv)
                all_verts.append(nv)
            for k in range(4):
                kn = (k + 1) % 4
                bm.faces.new((cur_verts[k], cur_verts[kn], next_verts[kn], next_verts[k]))
            cur_verts = next_verts
        # Cap fingertip as quad
        bm.faces.new(cur_verts)

    for col_idx, f_len, f_rad, splay in finger_specs:
        f_dir = (fwd + across * splay + palm_normal * (-0.08)).normalized()
        _extrude_finger_from_quad(finger_root_faces[col_idx], f_dir, f_len, f_rad, [0.42, 0.32, 0.26])

    if thumb_root_face is not None:
        thumb_dir = (fwd * 0.62 - across * 0.72 + palm_normal * (-0.28)).normalized()
        _extrude_finger_from_quad(thumb_root_face, thumb_dir, 0.058 * hand_scale, 0.010 * hand_scale, [0.54, 0.46])

    return all_verts


def _build_body(spec: dict[str, Any], col: bpy.types.Collection, mat_skin: bpy.types.Material) -> dict[str, Any]:
    """Generate the anatomical quad-dominant humanoid body with 5-finger articulated hands."""
    H = float(spec["height"])
    head_h = H * float(spec["head_ratio"])
    shoulder_w = H * float(spec["shoulder_width_ratio"])
    chest_d = H * float(spec["chest_depth_ratio"])
    waist_w = H * float(spec["waist_width_ratio"])
    hip_w = H * float(spec["hip_width_ratio"])
    arm_len = H * float(spec["arm_length_ratio"])
    leg_len = H * float(spec["leg_length_ratio"])
    muscle = float(spec["muscle_definition"])
    pose = str(spec["pose"])

    pelvis_z = leg_len * 0.94
    waist_z = pelvis_z + H * 0.11
    chest_z = waist_z + H * 0.135
    shoulder_z = H - head_h - H * 0.045
    neck_base_z = shoulder_z + H * 0.025
    chin_z = H - head_h * 0.90

    bm = bmesh.new()
    vgroups: dict[str, list[bmesh.types.BMVert]] = {
        "torso": [],
        "chest": [],
        "shoulders": [],
        "waist": [],
        "hips": [],
        "neck": [],
        "arm_L": [],
        "arm_R": [],
        "hand_L": [],
        "hand_R": [],
        "leg_L": [],
        "leg_R": [],
        "foot_L": [],
        "foot_R": [],
    }

    # 1. Torso + Neck loft (16-segment rings)
    torso_profile = [
        ("hips", pelvis_z - 0.045 * H, hip_w * 0.44, chest_d * 0.40, 0.0, 0.014 * H, 0.005 * H, 0.0),
        ("hips", pelvis_z, hip_w * 0.50, chest_d * 0.48, 0.0, 0.022 * H, 0.006 * H, 0.0),
        ("hips", pelvis_z + 0.045 * H, hip_w * 0.48, chest_d * 0.45, 0.0, 0.012 * H, 0.006 * H, 0.0),
        ("waist", waist_z, waist_w * 0.50, chest_d * 0.42, 0.004 * H, 0.004 * H, 0.007 * H, 0.0),
        ("torso", waist_z + 0.065 * H, (waist_w + shoulder_w) * 0.24, chest_d * 0.48, 0.012 * H * muscle, 0.004 * H, 0.007 * H, 0.003 * H),
        ("chest", chest_z, shoulder_w * 0.43, chest_d * 0.52, 0.020 * H * (0.4 + 0.6 * muscle), 0.004 * H, 0.006 * H, 0.005 * H),
        ("shoulders", shoulder_z - 0.015 * H, shoulder_w * 0.45, chest_d * 0.44, 0.010 * H, 0.002 * H, 0.005 * H, 0.002 * H),
        ("shoulders", neck_base_z, shoulder_w * 0.22, chest_d * 0.27, 0.0, 0.0, 0.002 * H, 0.0),
        ("neck", (neck_base_z + chin_z) * 0.5, 0.032 * H, 0.034 * H, 0.0, 0.0, 0.0, 0.0),
        ("neck", chin_z + 0.015 * H, 0.030 * H, 0.032 * H, 0.0, 0.0, 0.0, 0.0),
    ]
    torso_rings: list[list[bmesh.types.BMVert]] = []
    for grp, z, rx, ry, pec, glute, spine, stern in torso_profile:
        ring = _build_elliptical_ring(
            bm,
            Vector((0.0, 0.0, z)),
            rx,
            ry,
            16,
            pectoral_bulge=pec,
            glute_bulge=glute,
            spine_groove=spine,
            sternum_groove=stern,
        )
        torso_rings.append(ring)
        vgroups["torso"].extend(ring)
        if grp != "torso":
            vgroups[grp].extend(ring)
    _loft_rings(bm, torso_rings, cap_start=True, cap_end=True)

    # 2. Arms + 5-Finger Articulated Hands (L=+1, R=-1)
    arm_drop_rad = math.radians(40.0 if pose == "A_POSE" else 4.0)
    upper_arm_len = arm_len * 0.53
    forearm_len = arm_len * 0.47
    hand_scale = H / 1.75

    for side, s_label in ((1, "L"), (-1, "R")):
        shoulder_pt = Vector((side * shoulder_w * 0.46, 0.006 * H, shoulder_z))
        arm_dir = Vector((side * math.cos(arm_drop_rad), -0.04, -math.sin(arm_drop_rad))).normalized()
        elbow_pt = shoulder_pt + arm_dir * upper_arm_len
        forearm_dir = (arm_dir + Vector((0.0, -0.10, -0.04))).normalized()
        wrist_pt = elbow_pt + forearm_dir * forearm_len

        arm_samples = [
            (shoulder_pt - arm_dir * (0.03 * H), 0.034 * H * (0.85 + 0.25 * muscle), 0.036 * H * (0.85 + 0.25 * muscle)),
            (shoulder_pt + arm_dir * (upper_arm_len * 0.22), 0.036 * H * (0.85 + 0.25 * muscle), 0.038 * H * (0.85 + 0.25 * muscle)),
            (shoulder_pt + arm_dir * (upper_arm_len * 0.58), 0.031 * H * (0.85 + 0.25 * muscle), 0.033 * H * (0.85 + 0.25 * muscle)),
            (elbow_pt, 0.025 * H, 0.026 * H),
            (elbow_pt + forearm_dir * (forearm_len * 0.30), 0.028 * H * (0.88 + 0.20 * muscle), 0.029 * H * (0.88 + 0.20 * muscle)),
            (elbow_pt + forearm_dir * (forearm_len * 0.72), 0.021 * H, 0.022 * H),
            (wrist_pt, 0.017 * H, 0.019 * H),
        ]
        arm_rings, _ = _build_limb_tube(bm, arm_samples, segments=12, cap_start=True, cap_end=True)
        for ring in arm_rings:
            vgroups[f"arm_{s_label}"].extend(ring)
        hand_verts = _build_articulated_hand(bm, wrist_pt, forearm_dir, side, hand_scale)
        vgroups[f"hand_{s_label}"].extend(hand_verts)

    # 3. Legs & Feet (L=+1, R=-1)
    hip_x = hip_w * 0.28
    ankle_z = 0.048 * H
    knee_z = ankle_z + (pelvis_z - ankle_z) * 0.50
    for side, s_label in ((1, "L"), (-1, "R")):
        hip_pt = Vector((side * hip_x, 0.005 * H, pelvis_z + 0.01 * H))
        knee_pt = Vector((side * hip_x * 0.96, -0.006 * H, knee_z))
        ankle_pt = Vector((side * hip_x * 0.90, 0.012 * H, ankle_z))
        leg_samples = [
            (hip_pt, 0.056 * H * (0.85 + 0.22 * muscle), 0.058 * H * (0.85 + 0.22 * muscle)),
            (hip_pt.lerp(knee_pt, 0.35), 0.052 * H * (0.85 + 0.22 * muscle), 0.054 * H * (0.85 + 0.22 * muscle)),
            (hip_pt.lerp(knee_pt, 0.75), 0.041 * H, 0.043 * H),
            (knee_pt, 0.034 * H, 0.036 * H),
            (knee_pt.lerp(ankle_pt, 0.32), 0.037 * H * (0.85 + 0.22 * muscle), 0.039 * H * (0.85 + 0.22 * muscle)),
            (knee_pt.lerp(ankle_pt, 0.72), 0.026 * H, 0.028 * H),
            (ankle_pt, 0.022 * H, 0.025 * H),
        ]
        leg_rings, _ = _build_limb_tube(bm, leg_samples, segments=12, cap_start=True, cap_end=True)
        for ring in leg_rings:
            vgroups[f"leg_{s_label}"].extend(ring)

        # Foot: heel -> instep -> forefoot -> toe cap resting flat at z = 0.0
        foot_samples = [
            (Vector((side * hip_x * 0.90, 0.032 * H, 0.024 * H)), 0.020 * H, 0.022 * H),
            (Vector((side * hip_x * 0.90, -0.008 * H, 0.026 * H)), 0.023 * H, 0.024 * H),
            (Vector((side * hip_x * 0.90, -0.062 * H, 0.018 * H)), 0.027 * H, 0.018 * H),
            (Vector((side * hip_x * 0.90, -0.105 * H, 0.013 * H)), 0.024 * H, 0.013 * H),
        ]
        foot_rings, _ = _build_limb_tube(bm, foot_samples, segments=10, cap_start=True, cap_end=True)
        for ring in foot_rings:
            for v in ring:
                if v.co.z < 0.0:
                    v.co.z = 0.0
            vgroups[f"foot_{s_label}"].extend(ring)

    # Create vertex groups before freeing bmesh
    bm.verts.ensure_lookup_table()
    v_index_map = {v: i for i, v in enumerate(bm.verts)}
    vgroup_indices = {
        k: sorted({v_index_map[v] for v in verts if v.is_valid})
        for k, verts in vgroups.items()
    }

    body_obj = _finalize_bmesh_object(
        bm,
        "Body_Base",
        col,
        mat_skin,
        (0.84, 0.68, 0.58, 1.0),
        smooth=True,
    )
    for grp_name, indices in vgroup_indices.items():
        if indices:
            vg = body_obj.vertex_groups.new(name=grp_name)
            vg.add(indices, 1.0, "REPLACE")
    _smart_uv_object(body_obj)

    return {
        "body_obj": body_obj,
        "landmarks": {
            "height": H,
            "head_h": head_h,
            "shoulder_w": shoulder_w,
            "chest_d": chest_d,
            "waist_w": waist_w,
            "hip_w": hip_w,
            "arm_len": arm_len,
            "leg_len": leg_len,
            "pelvis_z": pelvis_z,
            "waist_z": waist_z,
            "chest_z": chest_z,
            "shoulder_z": shoulder_z,
            "neck_base_z": neck_base_z,
            "chin_z": chin_z,
            "head_center_z": H - head_h * 0.48,
            "arm_drop_rad": arm_drop_rad,
            "hip_x": hip_x,
        },
    }


def _build_head_and_face(
    spec: dict[str, Any],
    landmarks: dict[str, float],
    col: bpy.types.Collection,
    mat_skin: bpy.types.Material,
) -> dict[str, Any]:
    """Build sculpted quad-only Head_Base plus Eyeballs, Eyelids, Inner_Mouth_Teeth, and Ears."""
    H = landmarks["height"]
    head_h = landmarks["head_h"]
    head_cz = landmarks["head_center_z"]
    head_ry = head_h * 0.42
    head_rx = head_h * 0.34
    head_rz = head_h * 0.50

    # 1. Quad-sphere Head_Base (subdivided cube with odd cuts=7 for exact X=0 centerline!)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=7, use_grid_fill=True)

    eye_x = head_rx * 0.40
    eye_y = -head_ry * 0.84
    eye_z = head_cz + head_rz * 0.08
    eye_rad = head_rx * 0.165

    mouth_z = head_cz - head_rz * 0.44
    nose_tip_z = head_cz - head_rz * 0.18

    vgroups: dict[str, list[int]] = {
        "eye_sockets": [],
        "nose_bridge": [],
        "nose_wings": [],
        "nose_tip": [],
        "lips": [],
        "jaw": [],
        "cheekbones": [],
    }

    bm.verts.ensure_lookup_table()
    for idx, v in enumerate(bm.verts):
        p = v.co.normalized()
        # Base cranium + jaw taper
        sx = head_rx * (0.97 - 0.19 * max(0.0, -p.z))
        sy = head_ry * (1.02 - 0.16 * max(0.0, -p.z))
        sz = head_rz
        pos = Vector((p.x * sx, p.y * sy, head_cz + p.z * sz))

        # Sculpt facial side (-Y)
        if p.y < -0.15:
            # Eye sockets (bilateral concave recess)
            for sx_sign in (-1.0, 1.0):
                dx = (pos.x - sx_sign * eye_x) / (eye_rad * 1.50)
                dz = (pos.z - eye_z) / (eye_rad * 1.15)
                r2 = dx * dx + dz * dz
                if r2 < 1.0:
                    recess = (1.0 - r2) * 0.018 * (head_h / 0.24)
                    pos.y += recess
                    vgroups["eye_sockets"].append(idx)

            # Brow ridge above eye sockets
            if -0.05 < p.z < 0.35 and abs(p.x) < 0.78:
                brow_w = math.exp(-((pos.z - (eye_z + eye_rad * 1.25)) / (eye_rad * 0.85)) ** 2)
                pos.y -= 0.011 * brow_w * (head_h / 0.24)

            # Cheekbones (zygomatic prominence)
            for sx_sign in (-1.0, 1.0):
                cx = (pos.x - sx_sign * head_rx * 0.56) / (head_rx * 0.32)
                cz = (pos.z - (eye_z - eye_rad * 1.25)) / (head_rz * 0.22)
                c2 = cx * cx + cz * cz
                if c2 < 1.0:
                    pos.y -= (1.0 - c2) * 0.013 * (head_h / 0.24)
                    vgroups["cheekbones"].append(idx)

            # Nose bridge, wings, and tip
            if abs(pos.x) < head_rx * 0.34 and (nose_tip_z - 0.020) < pos.z < (eye_z + eye_rad * 0.85):
                nx = pos.x / (head_rx * 0.24)
                nz = (pos.z - nose_tip_z) / (eye_z - nose_tip_z + 0.001)
                if -0.35 <= nz <= 1.05 and abs(nx) < 1.0:
                    nz_clamped = max(0.0, min(1.0, nz))
                    ridge = (1.0 - nx * nx) * (1.0 - 0.40 * nz_clamped)
                    pos.y -= 0.032 * ridge * (head_h / 0.24)
                    if nz_clamped > 0.55:
                        vgroups["nose_bridge"].append(idx)
                    else:
                        vgroups["nose_tip"].append(idx)
                # Nose wings
                wing_z = abs(pos.z - (nose_tip_z + 0.003)) / (head_rz * 0.12)
                wing_x = abs(abs(pos.x) - head_rx * 0.16) / (head_rx * 0.12)
                if wing_z < 1.0 and wing_x < 1.0:
                    pos.y -= 0.014 * (1.0 - wing_z) * (1.0 - wing_x) * (head_h / 0.24)
                    vgroups["nose_wings"].append(idx)

            # Upper/lower lips and oral recess
            if abs(pos.x) < head_rx * 0.42 and abs(pos.z - mouth_z) < head_rz * 0.18:
                mx = pos.x / (head_rx * 0.36)
                mz = (pos.z - mouth_z) / (head_rz * 0.11)
                if abs(mx) < 1.0 and abs(mz) < 1.4:
                    lip_profile = math.exp(-((abs(mz) - 0.52) / 0.36) ** 2) * (1.0 - mx * mx)
                    slit = math.exp(-(mz / 0.24) ** 2) * (1.0 - mx * mx)
                    pos.y -= 0.018 * lip_profile * (head_h / 0.24)
                    pos.y += 0.014 * slit * (head_h / 0.24)
                    vgroups["lips"].append(idx)

            # Chin & jawline definition
            if pos.z < mouth_z - head_rz * 0.10:
                chin_w = math.exp(-(pos.x / (head_rx * 0.25)) ** 2)
                pos.y -= 0.013 * chin_w * (head_h / 0.24)
                vgroups["jaw"].append(idx)

        if pos.z < head_cz - head_rz * 0.35 and abs(pos.x) > head_rx * 0.42:
            vgroups["jaw"].append(idx)

        v.co = pos

    head_obj = _finalize_bmesh_object(bm, "Head_Base", col, mat_skin, (0.86, 0.70, 0.60, 1.0), smooth=True)
    for gname, gidx in vgroups.items():
        if gidx:
            vg = head_obj.vertex_groups.new(name=gname)
            vg.add(sorted(set(gidx)), 1.0, "REPLACE")
    _smart_uv_object(head_obj)

    # 2. Separate Eyeballs (Eyeball_L, Eyeball_R)
    mat_eye = _create_principled_material("Mat_Eyeball", (0.93, 0.94, 0.95, 1.0), roughness=0.08)
    eyeballs: list[bpy.types.Object] = []
    for side, s_label in ((1, "L"), (-1, "R")):
        bm_e = bmesh.new()
        bmesh.ops.create_cube(bm_e, size=1.0)
        bmesh.ops.subdivide_edges(bm_e, edges=bm_e.edges[:], cuts=3, use_grid_fill=True)
        for v in bm_e.verts:
            p = v.co.normalized()
            # Subtle cornea bulge forward (-Y)
            cornea = 1.12 if p.y < -0.75 else 1.0
            v.co = Vector((side * eye_x, eye_y, eye_z)) + Vector((p.x * eye_rad, p.y * eye_rad * cornea, p.z * eye_rad))
        e_obj = _finalize_bmesh_object(bm_e, f"Eyeball_{s_label}", col, mat_eye, (0.95, 0.95, 0.98, 1.0), smooth=True)
        _smart_uv_object(e_obj)
        eyeballs.append(e_obj)

    # 3. Separate Eyelids (upper & lower lid shells around both eyes)
    bm_lids = bmesh.new()
    for side in (1, -1):
        cx = Vector((side * eye_x, eye_y, eye_z))
        for upper in (True, False):
            arc_pts = []
            for a_i in range(7):
                u = -1.0 + (2.0 * a_i) / 6.0  # -1..+1 across eye width
                ang_x = u * 0.95
                z_sign = 1.0 if upper else -1.0
                z_arc = z_sign * (0.28 + 0.52 * (1.0 - u * u)) * eye_rad
                x_arc = math.sin(ang_x) * eye_rad * 1.16
                y_arc = -math.cos(ang_x) * eye_rad * 1.12
                p_outer = cx + Vector((x_arc, y_arc, z_arc))
                p_rim = cx + Vector((x_arc * 0.96, y_arc - eye_rad * 0.14, z_arc * 0.72))
                arc_pts.append((p_outer, p_rim))
            rings = []
            for p_out, p_rim in arc_pts:
                v0 = bm_lids.verts.new(p_out)
                v1 = bm_lids.verts.new(p_rim)
                v2 = bm_lids.verts.new(p_rim + Vector((0.0, eye_rad * 0.16, 0.0)))
                v3 = bm_lids.verts.new(p_out + Vector((0.0, eye_rad * 0.16, 0.0)))
                rings.append([v0, v1, v2, v3])
            _loft_rings(bm_lids, rings, cap_start=True, cap_end=True)
    eyelids_obj = _finalize_bmesh_object(bm_lids, "Eyelids", col, mat_skin, (0.80, 0.62, 0.54, 1.0), smooth=True)
    _smart_uv_object(eyelids_obj)

    # 4. Inner Mouth & Teeth Block
    mat_teeth = _create_principled_material("Mat_Teeth", (0.90, 0.88, 0.82, 1.0), roughness=0.25)
    bm_teeth = bmesh.new()
    for upper, z_off in ((True, 0.0055), (False, -0.0055)):
        arch_rings = []
        for i in range(9):
            ang = -1.05 + (2.10 * i) / 8.0
            rx_t = head_rx * 0.24
            ry_t = head_ry * 0.18
            base = Vector((math.sin(ang) * rx_t, -head_ry * 0.68 + (1.0 - math.cos(ang)) * ry_t, mouth_z + z_off))
            w_t = 0.0035
            h_t = 0.0042 if upper else 0.0038
            arch_rings.append([
                bm_teeth.verts.new(base + Vector((0, -w_t, -h_t))),
                bm_teeth.verts.new(base + Vector((0, w_t, -h_t))),
                bm_teeth.verts.new(base + Vector((0, w_t, h_t))),
                bm_teeth.verts.new(base + Vector((0, -w_t, h_t))),
            ])
        _loft_rings(bm_teeth, arch_rings, cap_start=True, cap_end=True)
    teeth_obj = _finalize_bmesh_object(bm_teeth, "Inner_Mouth_Teeth", col, mat_teeth, (0.92, 0.89, 0.82, 1.0), smooth=True)
    _smart_uv_object(teeth_obj)

    # 5. Sculpted Ears (Ear_L, Ear_R combined as Ears)
    bm_ears = bmesh.new()
    ear_z = (eye_z + nose_tip_z) * 0.5
    for side in (1, -1):
        ear_rings = []
        ear_steps = 8
        for i in range(ear_steps):
            t = (i / float(ear_steps - 1)) * math.pi * 1.45 - 0.35
            z_e = ear_z + math.sin(t) * head_rz * 0.16
            y_e = head_ry * 0.05 + math.cos(t) * head_ry * 0.12
            x_e = side * (head_rx * 0.94 + math.sin(t * 0.5) * 0.008)
            r_tube = 0.0055 if i < ear_steps - 1 else 0.0065
            ear_rings.append([
                bm_ears.verts.new(Vector((x_e - side * 0.005, y_e - r_tube, z_e))),
                bm_ears.verts.new(Vector((x_e + side * 0.005, y_e - r_tube, z_e))),
                bm_ears.verts.new(Vector((x_e + side * 0.005, y_e + r_tube, z_e))),
                bm_ears.verts.new(Vector((x_e - side * 0.005, y_e + r_tube, z_e))),
            ])
        _loft_rings(bm_ears, ear_rings, cap_start=True, cap_end=True)
    ears_obj = _finalize_bmesh_object(bm_ears, "Ears", col, mat_skin, (0.83, 0.65, 0.56, 1.0), smooth=True)
    _smart_uv_object(ears_obj)

    return {
        "head_obj": head_obj,
        "eyeballs": eyeballs,
        "eyelids": eyelids_obj,
        "teeth": teeth_obj,
        "ears": ears_obj,
        "head_center": Vector((0.0, 0.0, head_cz)),
        "head_rx": head_rx,
        "head_ry": head_ry,
        "head_rz": head_rz,
        "eye_z": eye_z,
    }


def _build_clothing(
    spec: dict[str, Any],
    landmarks: dict[str, float],
    col: bpy.types.Collection,
) -> list[bpy.types.Object]:
    """Build separated clothing meshes (NOT merged with Body_Base) with independent material slots."""
    if not spec.get("include_clothing", True):
        return []

    parts = set(spec.get("clothing_parts", []))
    H = landmarks["height"]
    shoulder_w = landmarks["shoulder_w"]
    chest_d = landmarks["chest_d"]
    waist_w = landmarks["waist_w"]
    hip_w = landmarks["hip_w"]
    pelvis_z = landmarks["pelvis_z"]
    waist_z = landmarks["waist_z"]
    chest_z = landmarks["chest_z"]
    shoulder_z = landmarks["shoulder_z"]
    arm_len = landmarks["arm_len"]
    arm_drop_rad = landmarks["arm_drop_rad"]
    hip_x = landmarks["hip_x"]
    muscle = float(spec["muscle_definition"])

    created: list[bpy.types.Object] = []

    # 1. Bodysuit (fitted inner layer: torso + thigh briefs)
    if "bodysuit" in parts:
        mat_suit = _create_principled_material("Mat_Bodysuit", (0.14, 0.16, 0.21, 1.0), roughness=0.62)
        bm = bmesh.new()
        pad = 0.005 * H
        suit_rings = [
            _build_elliptical_ring(bm, Vector((0, 0, pelvis_z - 0.042 * H)), hip_w * 0.46 + pad, chest_d * 0.42 + pad, 16),
            _build_elliptical_ring(bm, Vector((0, 0, pelvis_z)), hip_w * 0.51 + pad, chest_d * 0.50 + pad, 16, glute_bulge=0.020 * H),
            _build_elliptical_ring(bm, Vector((0, 0, waist_z)), waist_w * 0.51 + pad, chest_d * 0.44 + pad, 16),
            _build_elliptical_ring(bm, Vector((0, 0, chest_z)), shoulder_w * 0.44 + pad, chest_d * 0.54 + pad, 16, pectoral_bulge=0.018 * H * muscle),
            _build_elliptical_ring(bm, Vector((0, 0, shoulder_z - 0.010 * H)), shoulder_w * 0.45 + pad, chest_d * 0.45 + pad, 16),
            _build_elliptical_ring(bm, Vector((0, 0, shoulder_z + 0.022 * H)), shoulder_w * 0.24 + pad, chest_d * 0.29 + pad, 16),
        ]
        _loft_rings(bm, suit_rings, cap_start=True, cap_end=True)
        # Fitted thigh legs
        for side in (1, -1):
            _build_limb_tube(
                bm,
                [
                    (Vector((side * hip_x, 0.005 * H, pelvis_z)), 0.060 * H, 0.062 * H),
                    (Vector((side * hip_x * 0.94, -0.002 * H, pelvis_z * 0.62)), 0.046 * H, 0.048 * H),
                ],
                segments=12,
                cap_start=True,
                cap_end=True,
            )
        obj = _finalize_bmesh_object(bm, "Cloth_Bodysuit", col, mat_suit, (0.20, 0.24, 0.30, 1.0), smooth=True)
        _smart_uv_object(obj)
        created.append(obj)

    # 2. Jacket / Tunic (outer layered shell with collar & sleeves)
    if "jacket" in parts:
        mat_jacket = _create_principled_material("Mat_Jacket", (0.22, 0.28, 0.32, 1.0), roughness=0.72)
        bm = bmesh.new()
        pad = 0.014 * H
        jacket_rings = [
            _build_elliptical_ring(bm, Vector((0, 0, pelvis_z - 0.025 * H)), hip_w * 0.55 + pad, chest_d * 0.52 + pad, 16),
            _build_elliptical_ring(bm, Vector((0, 0, waist_z)), waist_w * 0.54 + pad, chest_d * 0.48 + pad, 16),
            _build_elliptical_ring(bm, Vector((0, 0, chest_z)), shoulder_w * 0.47 + pad, chest_d * 0.56 + pad, 16, pectoral_bulge=0.016 * H),
            _build_elliptical_ring(bm, Vector((0, 0, shoulder_z)), shoulder_w * 0.48 + pad, chest_d * 0.47 + pad, 16),
            _build_elliptical_ring(bm, Vector((0, 0, shoulder_z + 0.045 * H)), shoulder_w * 0.27 + pad, chest_d * 0.33 + pad, 16),
        ]
        _loft_rings(bm, jacket_rings, cap_start=True, cap_end=True)
        # Jacket sleeves
        for side in (1, -1):
            s_pt = Vector((side * shoulder_w * 0.46, 0.006 * H, shoulder_z))
            a_dir = Vector((side * math.cos(arm_drop_rad), -0.04, -math.sin(arm_drop_rad))).normalized()
            _build_limb_tube(
                bm,
                [
                    (s_pt, 0.046 * H, 0.048 * H),
                    (s_pt + a_dir * (arm_len * 0.48), 0.036 * H, 0.038 * H),
                    (s_pt + a_dir * (arm_len * 0.84), 0.030 * H, 0.032 * H),
                ],
                segments=12,
                cap_start=True,
                cap_end=True,
            )
        obj = _finalize_bmesh_object(bm, "Cloth_Jacket_Tunic", col, mat_jacket, (0.34, 0.42, 0.46, 1.0), smooth=True)
        _smart_uv_object(obj)
        created.append(obj)

    # 3. Sci-Fi / Tactical Armor Plates (chest plate, shoulder pauldrons, forearm vambraces, knee guards)
    if "armor_plates" in parts:
        mat_armor = _create_principled_material("Mat_Armor", (0.45, 0.48, 0.52, 1.0), metallic=0.85, roughness=0.28)
        bm = bmesh.new()

        def _add_plate_box(
            center: Vector,
            size: tuple[float, float, float],
            rot_matrix: Matrix | None = None,
        ) -> None:
            r_mat = rot_matrix if rot_matrix is not None else Matrix.Identity(4)
            mat_xform = Matrix.Translation(center) @ r_mat @ Matrix.Diagonal((*size, 1.0))
            ret = bmesh.ops.create_cube(bm, size=1.0, matrix=mat_xform)
            verts = ret["verts"]
            edges = list({e for v in verts for e in v.link_edges})
            bmesh.ops.bevel(bm, geom=edges, offset=0.004 * H, segments=1, affect="EDGES")

        # Chest armor plate (seated clearly outside jacket front)
        _add_plate_box(
            Vector((0.0, -chest_d * 0.67, chest_z + 0.015 * H)),
            (shoulder_w * 0.50, 0.026 * H, 0.115 * H),
            Euler((0.06, 0.0, 0.0), "XYZ").to_matrix().to_4x4(),
        )
        # Back spine armor plate
        _add_plate_box(
            Vector((0.0, chest_d * 0.62, chest_z + 0.010 * H)),
            (shoulder_w * 0.42, 0.022 * H, 0.125 * H),
            Euler((-0.05, 0.0, 0.0), "XYZ").to_matrix().to_4x4(),
        )

        # Pauldrons, forearm vambraces (aligned to forearm axis), and knee guards
        for side in (1, -1):
            s_pt = Vector((side * shoulder_w * 0.51, 0.0, shoulder_z + 0.020 * H))
            _add_plate_box(
                s_pt,
                (0.075 * H, 0.095 * H, 0.048 * H),
                Euler((0.0, side * 0.35, 0.0), "XYZ").to_matrix().to_4x4(),
            )

            a_dir = Vector((side * math.cos(arm_drop_rad), -0.04, -math.sin(arm_drop_rad))).normalized()
            elbow_pt = Vector((side * shoulder_w * 0.46, 0.006 * H, shoulder_z)) + a_dir * (arm_len * 0.53)
            forearm_dir = (a_dir + Vector((0.0, -0.10, -0.04))).normalized()
            forearm_pt = elbow_pt + forearm_dir * (arm_len * 0.24)
            forearm_rot = forearm_dir.to_track_quat("Z", "Y").to_matrix().to_4x4()
            _add_plate_box(forearm_pt, (0.058 * H, 0.058 * H, 0.095 * H), forearm_rot)

            # Knee guard
            knee_z = 0.048 * H + (pelvis_z - 0.048 * H) * 0.50
            _add_plate_box(Vector((side * hip_x * 0.96, -0.046 * H, knee_z)), (0.058 * H, 0.026 * H, 0.068 * H))

        obj = _finalize_bmesh_object(bm, "Armor_Plates", col, mat_armor, (0.64, 0.68, 0.72, 1.0), smooth=False)
        _smart_uv_object(obj)
        created.append(obj)

    # 4. Leather Boots
    if "boots" in parts:
        mat_boots = _create_principled_material("Mat_Leather_Boots", (0.16, 0.11, 0.08, 1.0), roughness=0.45)
        bm = bmesh.new()
        ankle_z = 0.048 * H
        knee_z = ankle_z + (pelvis_z - ankle_z) * 0.50
        for side in (1, -1):
            shaft_samples = [
                (Vector((side * hip_x * 0.94, 0.005 * H, knee_z * 0.76)), 0.041 * H, 0.043 * H),
                (Vector((side * hip_x * 0.92, 0.008 * H, knee_z * 0.48)), 0.035 * H, 0.037 * H),
                (Vector((side * hip_x * 0.90, 0.012 * H, ankle_z)), 0.030 * H, 0.033 * H),
            ]
            _build_limb_tube(bm, shaft_samples, segments=12, cap_start=True, cap_end=True)
            _build_limb_tube(
                bm,
                [
                    (Vector((side * hip_x * 0.90, 0.036 * H, 0.028 * H)), 0.026 * H, 0.028 * H),
                    (Vector((side * hip_x * 0.90, -0.008 * H, 0.028 * H)), 0.029 * H, 0.029 * H),
                    (Vector((side * hip_x * 0.90, -0.065 * H, 0.022 * H)), 0.033 * H, 0.022 * H),
                    (Vector((side * hip_x * 0.90, -0.112 * H, 0.016 * H)), 0.029 * H, 0.016 * H),
                ],
                segments=10,
                cap_start=True,
                cap_end=True,
            )
        obj = _finalize_bmesh_object(bm, "Leather_Boots", col, mat_boots, (0.36, 0.25, 0.19, 1.0), smooth=True)
        _smart_uv_object(obj)
        created.append(obj)

    # 5. Leather Gloves
    if "gloves" in parts:
        mat_gloves = _create_principled_material("Mat_Leather_Gloves", (0.18, 0.12, 0.09, 1.0), roughness=0.42)
        bm = bmesh.new()
        for side in (1, -1):
            s_pt = Vector((side * shoulder_w * 0.46, 0.006 * H, shoulder_z))
            a_dir = Vector((side * math.cos(arm_drop_rad), -0.04, -math.sin(arm_drop_rad))).normalized()
            elbow_pt = s_pt + a_dir * (arm_len * 0.53)
            forearm_dir = (a_dir + Vector((0.0, -0.10, -0.04))).normalized()
            wrist_pt = elbow_pt + forearm_dir * (arm_len * 0.47)
            _build_limb_tube(
                bm,
                [
                    (wrist_pt - forearm_dir * (0.065 * H), 0.026 * H, 0.028 * H),
                    (wrist_pt, 0.022 * H, 0.024 * H),
                    (wrist_pt + forearm_dir * (0.055 * H), 0.024 * H, 0.018 * H),
                ],
                segments=10,
                cap_start=True,
                cap_end=True,
            )
        obj = _finalize_bmesh_object(bm, "Leather_Gloves", col, mat_gloves, (0.38, 0.27, 0.20, 1.0), smooth=True)
        _smart_uv_object(obj)
        created.append(obj)

    # 6. Leather Belt + Buckle + Pouches (wrapped cleanly outside Jacket hem)
    if "belt" in parts:
        mat_belt = _create_principled_material("Mat_Leather_Belt", (0.20, 0.13, 0.08, 1.0), roughness=0.38)
        bm = bmesh.new()
        belt_z = (pelvis_z + waist_z) * 0.52
        belt_rx = hip_w * 0.56 + 0.016 * H
        belt_ry = chest_d * 0.53 + 0.016 * H
        belt_rings = [
            _build_elliptical_ring(bm, Vector((0, 0, belt_z - 0.018 * H)), belt_rx, belt_ry, 16),
            _build_elliptical_ring(bm, Vector((0, 0, belt_z + 0.018 * H)), belt_rx * 0.99, belt_ry * 0.99, 16),
        ]
        _loft_rings(bm, belt_rings, cap_start=True, cap_end=True)
        # Buckle
        bmesh.ops.create_cube(
            bm,
            size=1.0,
            matrix=Matrix.Translation(Vector((0.0, -belt_ry - 0.006 * H, belt_z)))
            @ Matrix.Diagonal((0.048 * H, 0.016 * H, 0.044 * H, 1.0)),
        )
        # Side pouches
        for side in (1, -1):
            bmesh.ops.create_cube(
                bm,
                size=1.0,
                matrix=Matrix.Translation(Vector((side * (belt_rx + 0.012 * H), -0.01 * H, belt_z - 0.015 * H)))
                @ Matrix.Diagonal((0.026 * H, 0.052 * H, 0.056 * H, 1.0)),
            )
        obj = _finalize_bmesh_object(bm, "Leather_Belt", col, mat_belt, (0.42, 0.30, 0.20, 1.0), smooth=False)
        _smart_uv_object(obj)
        created.append(obj)

    return created


def _build_hair(
    spec: dict[str, Any],
    head_info: dict[str, Any],
    col: bpy.types.Collection,
) -> list[bpy.types.Object]:
    """Build budget-aware hair: Blender CURVES hair strands + UV-mapped Hair_Cards + Hair_Physics_Proxy."""
    hair_mode = str(spec.get("hair_mode", "both"))
    strand_count = int(spec.get("hair_strand_count", 64))
    card_count = int(spec.get("hair_card_count", 28))

    head_obj = head_info["head_obj"]
    hc_center = head_info["head_center"]
    rx = head_info["head_rx"]
    ry = head_info["head_ry"]
    rz = head_info["head_rz"]

    mat_hair = _create_principled_material("Mat_Hair_Strands", (0.09, 0.07, 0.06, 1.0), roughness=0.45)
    mat_cards = _create_principled_material("Mat_Hair_Cards", (0.11, 0.08, 0.07, 1.0), roughness=0.40)

    created: list[bpy.types.Object] = []

    # 1. Blender CURVES hair strands (parted above face/eyes!)
    if hair_mode in ("both", "curves"):
        hc_data = bpy.data.hair_curves.new("Hair_Strands_Data")
        pts_per_strand = 6
        hc_data.add_curves([pts_per_strand] * strand_count)
        hc_data.surface = head_obj
        hc_data.materials.append(mat_hair)

        p_idx = 0
        for s_i in range(strand_count):
            # Distribute across sides & back (-0.30*pi to +1.30*pi), plus short parted crown bangs
            u = (s_i + 0.5) / float(strand_count)
            is_bangs = (s_i % 5 == 0)
            if is_bangs:
                # Front hairline parted left/right above brow ridge
                side_s = 1.0 if (s_i % 2 == 0) else -1.0
                az = -math.pi * 0.5 + side_s * (0.20 + 0.45 * u)
                elev = 0.65 + 0.45 * ((s_i * 3) % 7) / 6.0
            else:
                az = -0.22 * math.pi + u * (1.44 * math.pi)
                elev = 0.20 + 1.05 * ((s_i * 7) % 11) / 10.0

            root_dir = Vector((math.cos(az) * math.cos(elev), math.sin(az) * math.cos(elev), math.sin(elev))).normalized()
            root_pos = Vector((hc_center.x + root_dir.x * rx * 1.00, hc_center.y + root_dir.y * ry * 1.00, hc_center.z + root_dir.z * rz * 1.02))
            # Sweep bangs laterally away from face center; sweep crown/back outward & down
            if is_bangs:
                sweep_dir = Vector((1.0 if root_dir.x >= 0 else -1.0, 0.25, -0.35)).normalized()
                strand_len = 0.065 * (rz / 0.12)
            else:
                sweep_dir = Vector((root_dir.x, max(0.05, root_dir.y), 0.18)).normalized()
                strand_len = 0.22 * (rz / 0.12)

            for k in range(pts_per_strand):
                t = k / float(pts_per_strand - 1)
                arch = math.sin(t * math.pi * 0.75) * 0.020
                if is_bangs:
                    pt = root_pos + sweep_dir * (strand_len * t) + Vector((0.0, -0.008 * math.sin(t * math.pi), 0.0))
                else:
                    pt = root_pos + sweep_dir * (arch + 0.012 * t) + Vector((0.0, 0.0, -strand_len * (t ** 1.15)))
                hc_data.points[p_idx].position = pt
                hc_data.points[p_idx].radius = 0.0045 * (1.0 - 0.75 * t)
                p_idx += 1

        hc_obj = bpy.data.objects.new("Hair_Strands", hc_data)
        hc_obj.color = (0.15, 0.12, 0.10, 1.0)
        _link_exclusively(hc_obj, col)
        created.append(hc_obj)

    # 2. Game-ready UV-mapped Hair Card strips (crown + parted sides/back, leaving face clear)
    if hair_mode in ("both", "cards"):
        bm_cards = bmesh.new()
        uv_layer = bm_cards.loops.layers.uv.new("UVMap")
        card_segs = 4
        for c_i in range(card_count):
            # Cover side-to-back-to-side arc (-0.25*pi to +1.25*pi) including crown top
            az = -0.22 * math.pi + (1.44 * math.pi * c_i) / max(1, card_count - 1)
            layer_r = 1.02 + 0.03 * (c_i % 3)
            elev = 0.60 + 0.65 * ((c_i % 4) / 3.0)
            r_dir = Vector((math.cos(az) * math.cos(elev), math.sin(az) * math.cos(elev), math.sin(elev))).normalized()
            tangent = Vector((-math.sin(az), math.cos(az), 0.0)).normalized()
            out_n = Vector((math.cos(az), max(0.1, math.sin(az)), 0.28)).normalized()

            root = Vector((hc_center.x + r_dir.x * rx * layer_r, hc_center.y + r_dir.y * ry * layer_r, hc_center.z + r_dir.z * rz * layer_r))
            card_half_w = 0.028 * (rx / 0.085)
            card_len = 0.24 * (rz / 0.12)

            rows: list[tuple[bmesh.types.BMVert, bmesh.types.BMVert]] = []
            for k in range(card_segs + 1):
                t = k / float(card_segs)
                w_scale = 1.0 - 0.50 * (t ** 1.4)
                arc = math.sin(t * math.pi * 0.65) * 0.025
                center = root + out_n * arc + Vector((0.0, 0.0, -card_len * t))
                v_l = bm_cards.verts.new(center - tangent * (card_half_w * w_scale))
                v_r = bm_cards.verts.new(center + tangent * (card_half_w * w_scale))
                rows.append((v_l, v_r))

            for k in range(card_segs):
                v00, v01 = rows[k]
                v10, v11 = rows[k + 1]
                f = bm_cards.faces.new((v00, v01, v11, v10))
                t0 = k / float(card_segs)
                t1 = (k + 1) / float(card_segs)
                uvs = [(0.0, 1.0 - t0), (1.0, 1.0 - t0), (1.0, 1.0 - t1), (0.0, 1.0 - t1)]
                for loop, uv in zip(f.loops, uvs):
                    loop[uv_layer].uv = uv

        cards_obj = _finalize_bmesh_object(bm_cards, "Hair_Cards", col, mat_cards, (0.18, 0.14, 0.12, 1.0), smooth=True)
        created.append(cards_obj)

    # 3. Hair Physics Proxy mesh (closed quad-only manifold drape shell, 0 degenerate faces)
    bm_proxy = bmesh.new()
    proxy_rings_outer: list[list[bmesh.types.BMVert]] = []
    proxy_rings_inner: list[list[bmesh.types.BMVert]] = []
    proxy_z = [hc_center.z + rz * 0.72, hc_center.z + rz * 0.15, hc_center.z - rz * 0.50, hc_center.z - rz * 1.05]
    proxy_scale = [0.96, 1.15, 1.22, 1.06]
    thickness = 0.010
    for z_p, sc in zip(proxy_z, proxy_scale):
        r_out: list[bmesh.types.BMVert] = []
        r_in: list[bmesh.types.BMVert] = []
        for s in range(8):
            ang = -0.15 * math.pi + (1.30 * math.pi * s) / 7.0
            nx, ny = math.cos(ang), math.sin(ang)
            base_x = nx * rx * 1.16 * sc
            base_y = ny * ry * 1.18 * sc
            r_out.append(bm_proxy.verts.new(Vector((base_x + nx * thickness, base_y + ny * thickness, z_p))))
            r_in.append(bm_proxy.verts.new(Vector((base_x, base_y, z_p))))
        proxy_rings_outer.append(r_out)
        proxy_rings_inner.append(r_in)

    n_r = len(proxy_rings_outer)
    n_s = 7
    for r in range(n_r - 1):
        for s in range(n_s):
            bm_proxy.faces.new((proxy_rings_outer[r][s], proxy_rings_outer[r][s + 1], proxy_rings_outer[r + 1][s + 1], proxy_rings_outer[r + 1][s]))
            bm_proxy.faces.new((proxy_rings_inner[r][s], proxy_rings_inner[r + 1][s], proxy_rings_inner[r + 1][s + 1], proxy_rings_inner[r][s + 1]))
        # Side end caps
        bm_proxy.faces.new((proxy_rings_outer[r][0], proxy_rings_outer[r + 1][0], proxy_rings_inner[r + 1][0], proxy_rings_inner[r][0]))
        bm_proxy.faces.new((proxy_rings_outer[r][n_s], proxy_rings_inner[r][n_s], proxy_rings_inner[r + 1][n_s], proxy_rings_outer[r + 1][n_s]))
    # Top and bottom end caps
    for s in range(n_s):
        bm_proxy.faces.new((proxy_rings_outer[0][s], proxy_rings_inner[0][s], proxy_rings_inner[0][s + 1], proxy_rings_outer[0][s + 1]))
        bm_proxy.faces.new((proxy_rings_outer[-1][s], proxy_rings_outer[-1][s + 1], proxy_rings_inner[-1][s + 1], proxy_rings_inner[-1][s]))

    mat_proxy = _create_principled_material("Mat_Hair_Proxy", (0.25, 0.20, 0.18, 1.0), roughness=0.65)
    proxy_obj = _finalize_bmesh_object(bm_proxy, "Hair_Physics_Proxy", col, mat_proxy, (0.24, 0.19, 0.17, 1.0), smooth=True)
    proxy_obj.hide_render = True
    _smart_uv_object(proxy_obj)
    created.append(proxy_obj)

    return created


def _setup_studio_and_render(
    spec: dict[str, Any],
    landmarks: dict[str, float],
    col: bpy.types.Collection,
    render_dir: Path,
) -> dict[str, str]:
    """Configure studio lighting, turnaround cameras, and render clay turnaround PNGs."""
    H = landmarks["height"]
    head_cz = landmarks["head_center_z"]
    body_center = Vector((0.0, 0.0, H * 0.50))
    face_center = Vector((0.0, -landmarks["head_h"] * 0.25, head_cz))

    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0

    # Studio 3-point lighting
    lights_spec = [
        ("Studio_Key_Light", Vector((1.6, -2.2, H * 1.35)), 240.0, 1.2),
        ("Studio_Fill_Light", Vector((-1.8, -1.6, H * 0.85)), 95.0, 1.8),
        ("Studio_Rim_Light", Vector((0.2, 2.2, H * 1.25)), 180.0, 1.0),
    ]
    for l_name, loc, energy, size in lights_spec:
        ldata = bpy.data.lights.new(l_name, type="AREA")
        ldata.energy = energy
        ldata.size = size
        lobj = bpy.data.objects.new(l_name, ldata)
        lobj.location = loc
        direction = body_center - loc
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        _link_exclusively(lobj, col)

    # Configure clay Workbench render
    res_w, res_h = spec.get("render_resolution", [512, 512])
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "MATCAP"
    scene.display.shading.color_type = "OBJECT"
    scene.display.shading.show_cavity = True
    scene.display.shading.show_shadows = False
    scene.render.resolution_x = int(res_w)
    scene.render.resolution_y = int(res_h)
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"

    dist = max(2.2, H * 1.55)
    cam_defs = {
        "front": (Vector((0.0, -dist, body_center.z)), body_center, "ORTHO", H * 1.22, 50.0),
        "side": (Vector((dist, 0.0, body_center.z)), body_center, "ORTHO", H * 1.22, 50.0),
        "back": (Vector((0.0, dist, body_center.z)), body_center, "ORTHO", H * 1.22, 50.0),
        "oblique": (Vector((dist * 0.72, -dist * 0.72, body_center.z + H * 0.16)), body_center, "PERSP", H * 1.22, 50.0),
        "face_closeup": (Vector((0.0, -0.75, face_center.z + 0.01)), face_center, "PERSP", 0.5, 65.0),
    }

    rendered: dict[str, str] = {}
    views_to_render = set(spec.get("render_views", list(cam_defs.keys())))
    render_flag = bool(spec.get("render_turnaround", True))
    render_dir.mkdir(parents=True, exist_ok=True)

    for view_name, (eye, target, cam_type, ortho_scale, lens) in cam_defs.items():
        cdata = bpy.data.cameras.new(f"Cam_{view_name}")
        cdata.type = cam_type
        cdata.ortho_scale = ortho_scale
        cdata.lens = lens
        cdata.clip_start = 0.01
        cdata.clip_end = 100.0
        cobj = bpy.data.objects.new(f"Cam_{view_name}", cdata)
        cobj.location = eye
        cobj.rotation_euler = (target - eye).to_track_quat("-Z", "Y").to_euler()
        _link_exclusively(cobj, col)

        if render_flag and view_name in views_to_render:
            scene.camera = cobj
            out_png = (render_dir / f"{view_name}.png").resolve()
            scene.render.filepath = str(out_png)
            bpy.ops.render.render(write_still=True)
            rendered[view_name] = str(out_png)

    return rendered


def _collect_mesh_stats(obj: bpy.types.Object) -> dict[str, Any]:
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
        1 for e in bm.edges if len(e.link_faces) > 2 or len(e.link_faces) == 0 or (len(e.link_faces) == 2 and not e.is_contiguous)
    )
    degen = sum(1 for f in bm.faces if f.calc_area() < 1e-10)
    vert_count = len(bm.verts)
    bm.free()

    return {
        "name": obj.name,
        "verts": vert_count,
        "faces": face_count,
        "tris": tri_count,
        "quad_ratio": round(quad_count / float(face_count), 4) if face_count else 1.0,
        "boundary_edges": boundary_edges,
        "non_manifold_edges": non_manifold,
        "degenerate_faces": degen,
        "material_slots": len(obj.data.materials),
        "uv_layers": len(obj.data.uv_layers),
    }


def generate_character(config: dict[str, Any]) -> dict[str, Any]:
    """Generate the complete multi-collection character scene inside Blender."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    spec = config["spec"]
    out_blend = Path(config["out_blend"]).resolve()
    render_dir = Path(config["render_dir"]).resolve()
    report_path = Path(config["report_path"]).resolve()

    col_body = _ensure_collection(scene, "01_Body")
    col_head = _ensure_collection(scene, "02_Head_Face")
    col_cloth = _ensure_collection(scene, "03_Clothing")
    col_hair = _ensure_collection(scene, "04_Hair")
    col_cam = _ensure_collection(scene, "05_Cameras_Studio")

    mat_skin = _create_principled_material(
        "Mat_Skin",
        (0.76, 0.56, 0.46, 1.0),
        roughness=0.48,
        subsurface_weight=0.18,
    )

    body_info = _build_body(spec, col_body, mat_skin)
    landmarks = body_info["landmarks"]
    head_info = _build_head_and_face(spec, landmarks, col_head, mat_skin)
    clothing_objs = _build_clothing(spec, landmarks, col_cloth)
    hair_objs = _build_hair(spec, head_info, col_hair)
    renders = _setup_studio_and_render(spec, landmarks, col_cam, render_dir)

    sub_lvl = int(spec.get("subdivision_preview", 0))
    if sub_lvl > 0:
        for obj in [body_info["body_obj"], head_info["head_obj"]]:
            mod = obj.modifiers.new("Subsurf_Preview", "SUBSURF")
            mod.levels = sub_lvl
            mod.render_levels = sub_lvl

    bpy.context.view_layer.update()
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))

    mesh_reports = [_collect_mesh_stats(o) for o in bpy.data.objects if o.type == "MESH"]
    curves_reports = [
        {"name": o.name, "curves": len(o.data.curves), "points": len(o.data.points)}
        for o in bpy.data.objects
        if o.type == "CURVES"
    ]
    collections_summary = {
        c_name: [o.name for o in bpy.data.collections[c_name].objects]
        for c_name in ("01_Body", "02_Head_Face", "03_Clothing", "04_Hair", "05_Cameras_Studio")
    }

    report = {
        "status": "PASS",
        "character_id": spec["character_id"],
        "blender_version": bpy.app.version_string,
        "blend_path": str(out_blend),
        "collections": collections_summary,
        "renders": renders,
        "meshes": mesh_reports,
        "hair_curves": curves_reports,
        "clothing_count": len(clothing_objs),
        "hair_object_count": len(hair_objs),
        "total_tris": sum(m["tris"] for m in mesh_reports),
        "total_verts": sum(m["verts"] for m in mesh_reports),
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        raw = sys.argv
        argv = raw[raw.index("--") + 1 :] if "--" in raw else []
    parser = argparse.ArgumentParser(description="Headless Blender 5.3.1 character generator.")
    parser.add_argument("--config", required=True, help="Path to JSON generation config.")
    args = parser.parse_args(argv)

    cfg_path = Path(args.config).resolve()
    config = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    report = generate_character(config)
    print("BMC_MODEL_JSON=" + json.dumps({"status": report["status"], "total_tris": report["total_tris"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
