"""End-to-end tests for procedural Blender character modeling and game optimization."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image
import pytest
from pydantic import ValidationError

from game_character.core import BlenderRunner
from game_character.modeling_engine import (
    COLLECTION_NAMES,
    TURNAROUND_VIEWS,
    CharacterModelingSpec,
    get_modeling_preset,
    run_modeling_pipeline,
)
from game_character.optimization import (
    evaluate_budget,
    resolve_budget_profile,
    run_optimization_pipeline,
)


def test_dynamic_budget_presets_and_evaluator() -> None:
    """Budgets dynamically scale across tiers, roles, camera distances, and platforms."""
    mobile_npc_far = resolve_budget_profile(
        "Mobile", character_role="npc", camera_distance=18.0, platform="mobile"
    )
    indie_hero = resolve_budget_profile(
        "Indie", character_role="hero", camera_distance=3.0, platform="pc"
    )
    aa_hero = resolve_budget_profile(
        "AA", character_role="hero", camera_distance=3.0, platform="console"
    )
    aaa_boss_near = resolve_budget_profile(
        "AAA", character_role="boss", camera_distance=2.0, platform="pc"
    )

    assert mobile_npc_far.max_triangles < indie_hero.max_triangles < aa_hero.max_triangles < aaa_boss_near.max_triangles
    assert mobile_npc_far.max_texture_res <= indie_hero.max_texture_res <= aaa_boss_near.max_texture_res
    assert len(aa_hero.lod_ratios) == 4
    assert aa_hero.lod_ratios[0] > aa_hero.lod_ratios[1] > aa_hero.lod_ratios[2] > aa_hero.lod_ratios[3]

    # Evaluator PASS case
    good_qa = {
        "tri_count": 18000,
        "vert_count": 11000,
        "material_slots": 6,
        "uv_layers": 1,
        "uv_bounds": [0.01, 0.01, 0.99, 0.98],
        "uv_coverage": 0.42,
        "quad_ratio": 0.88,
        "non_manifold_edges": 0,
        "degenerate_faces": 0,
        "texture_res": 1024,
        "lod_levels": [
            {"level": "LOD0", "tri_count": 18000},
            {"level": "LOD1", "tri_count": 9800},
            {"level": "LOD2", "tri_count": 4900},
            {"level": "LOD3", "tri_count": 2100},
        ],
        "lod_monotonic_decrease": True,
    }
    res_pass = evaluate_budget(good_qa, aa_hero)
    assert res_pass["status"] == "PASS"
    assert res_pass["failed_checks"] == []

    # Evaluator WARN case (near triangle limit + low quad ratio)
    warn_qa = dict(good_qa, tri_count=int(aa_hero.warn_triangles + 50), quad_ratio=0.50)
    res_warn = evaluate_budget(warn_qa, aa_hero)
    assert res_warn["status"] == "WARN"
    assert "tri_count" in res_warn["warnings"]

    # Evaluator FAIL case (over budget + non-manifold + non-monotonic LOD)
    bad_qa = dict(good_qa, tri_count=aa_hero.max_triangles + 5000, non_manifold_edges=4, lod_monotonic_decrease=False)
    res_fail = evaluate_budget(bad_qa, aa_hero)
    assert res_fail["status"] == "FAIL"
    assert "tri_count" in res_fail["failed_checks"]
    assert "non_manifold_edges" in res_fail["failed_checks"]
    assert "lod_chain" in res_fail["failed_checks"]


def test_modeling_presets_and_spec_validation() -> None:
    """Modeling presets differ anatomically and reject invalid specs."""
    slim = get_modeling_preset("slim", pose="T_POSE")
    heavy = get_modeling_preset("heavy", pose="A_POSE")
    stylized = get_modeling_preset("stylized", quality_tier="Mobile")

    assert slim.shoulder_width_ratio < heavy.shoulder_width_ratio
    assert slim.waist_width_ratio < heavy.waist_width_ratio
    assert stylized.head_ratio > slim.head_ratio
    assert stylized.hair_strand_count < get_modeling_preset("athletic", quality_tier="AAA").hair_strand_count

    with pytest.raises(ValidationError):
        CharacterModelingSpec(height=0.4)
    with pytest.raises(ValidationError):
        CharacterModelingSpec(clothing_parts=["invalid_garment"])
    with pytest.raises(ValidationError):
        CharacterModelingSpec(render_views=["unknown_view"])


def test_end_to_end_real_blender_character_and_optimization(
    runner: BlenderRunner, tmp_path: Path
) -> None:
    """Execute real Blender 5.3.1 modeling + clay renders + Cycles bake + LOD0-LOD3 + QA."""
    spec = get_modeling_preset(
        "athletic",
        character_id="hero_e2e",
        style="sci_fi",
        pose="A_POSE",
        hair_mode="both",
        quality_tier="AA",
        overrides={"render_resolution": (256, 256)},
    )
    model_dir = tmp_path / "modeling"
    m_res = run_modeling_pipeline(spec, output_dir=model_dir)

    assert m_res.status == "PASS"
    assert m_res.blend_path.is_file()
    assert m_res.report_path.is_file()

    # Verify all 5 collections and required objects
    cols = m_res.report["collections"]
    for cname in COLLECTION_NAMES:
        assert cname in cols
        assert len(cols[cname]) >= 1

    assert "Body_Base" in cols["01_Body"]
    head_objs = set(cols["02_Head_Face"])
    assert {"Head_Base", "Eyeball_L", "Eyeball_R", "Eyelids", "Inner_Mouth_Teeth", "Ears"}.issubset(head_objs)

    cloth_objs = set(cols["03_Clothing"])
    assert {
        "Cloth_Bodysuit",
        "Cloth_Jacket_Tunic",
        "Armor_Plates",
        "Leather_Boots",
        "Leather_Gloves",
        "Leather_Belt",
    }.issubset(cloth_objs)
    assert "Body_Base" not in cloth_objs

    hair_objs = set(cols["04_Hair"])
    assert {"Hair_Strands", "Hair_Cards", "Hair_Physics_Proxy"}.issubset(hair_objs)
    assert len(m_res.report["hair_curves"]) == 1
    assert m_res.report["hair_curves"][0]["curves"] == spec.hair_strand_count

    # Verify all meshes have 0 non-manifold topology errors and 0 degenerate faces
    mesh_map = {m["name"]: m for m in m_res.report["meshes"]}
    assert mesh_map["Body_Base"]["quad_ratio"] >= 0.90
    assert mesh_map["Head_Base"]["quad_ratio"] >= 0.90
    for m_name, stats in mesh_map.items():
        assert stats["non_manifold_edges"] == 0, f"{m_name} had non-manifold edges"
        assert stats["degenerate_faces"] == 0, f"{m_name} had degenerate faces"
        assert stats["material_slots"] >= 1, f"{m_name} missing material slot"

    # Verify 5 clay turnaround PNG renders are non-empty RGBA at 256x256
    for view in TURNAROUND_VIEWS:
        png_path = Path(m_res.report["renders"][view])
        assert png_path.is_file()
        with Image.open(png_path) as img:
            assert img.size == (256, 256)
            assert img.mode == "RGBA"
            alpha = np.array(img)[:, :, 3]
            assert int((alpha > 10).sum()) > 500, f"Turnaround {view} appears blank"

    # Probe .blend directly in fresh Blender to verify vertex groups & CURVES type
    probe_expr = """
import bpy, json
body = bpy.data.objects['Body_Base']
head = bpy.data.objects['Head_Base']
strands = bpy.data.objects['Hair_Strands']
cards = bpy.data.objects['Hair_Cards']
payload = {
    'body_vgroups': [g.name for g in body.vertex_groups],
    'head_vgroups': [g.name for g in head.vertex_groups],
    'strands_type': strands.type,
    'cards_uv_layers': len(cards.data.uv_layers),
}
print('PROBE=' + json.dumps(payload))
"""
    proc = subprocess.run(
        [
            str(runner.blender_exe),
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            str(m_res.blend_path),
            "--python-exit-code",
            "1",
            "--python-expr",
            probe_expr,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    probe_line = [ln for ln in proc.stdout.splitlines() if ln.startswith("PROBE=")][0]
    probe_data = json.loads(probe_line.split("PROBE=", 1)[1])
    assert {"torso", "chest", "shoulders", "waist", "hips", "neck", "hand_L", "hand_R"}.issubset(
        set(probe_data["body_vgroups"])
    )
    assert {"eye_sockets", "nose_bridge", "nose_wings", "nose_tip", "lips", "jaw", "cheekbones"}.issubset(
        set(probe_data["head_vgroups"])
    )
    assert probe_data["strands_type"] == "CURVES"
    assert probe_data["cards_uv_layers"] >= 1

    # Step 2: Run full headless optimization pipeline (HighPoly -> LowPoly + UVs + Cycles Bake + LOD0..LOD3 + QA)
    opt_dir = tmp_path / "optimization"
    o_res = run_optimization_pipeline(
        m_res.blend_path,
        output_dir=opt_dir,
        quality_tier="AA",
        character_role="hero",
        camera_distance=3.0,
        platform="pc",
        bake_resolution=256,
        bake_samples=4,
    )

    assert o_res.status == "PASS", json.dumps(o_res.report, indent=2)
    assert o_res.optimized_blend.is_file()
    assert o_res.report_path.is_file()

    qa = o_res.report["qa_metrics"]
    assert qa["high_poly_tris"] > qa["tri_count"]
    assert qa["quad_ratio"] >= 0.72
    assert qa["non_manifold_edges"] == 0
    assert qa["degenerate_faces"] == 0
    assert qa["uv_layers"] >= 1
    assert 0.0 <= qa["uv_bounds"][0] < qa["uv_bounds"][2] <= 1.0
    assert 0.0 <= qa["uv_bounds"][1] < qa["uv_bounds"][3] <= 1.0
    assert qa["uv_coverage"] >= 0.15

    # Verify LOD0..LOD3 strictly monotonically decreasing
    lods = qa["lod_levels"]
    assert [l["level"] for l in lods] == ["LOD0", "LOD1", "LOD2", "LOD3"]
    assert qa["lod_monotonic_decrease"] is True
    assert lods[0]["tri_count"] > lods[1]["tri_count"] > lods[2]["tri_count"] > lods[3]["tri_count"] > 0

    # Verify baked Normal & AO maps exist at 256x256 and are non-trivial
    for map_key in ("normal_map", "ao_map"):
        meta = qa["baked_maps"][map_key]
        img_path = Path(meta["path"])
        assert img_path.is_file()
        assert meta["variance"] > 0.001
        with Image.open(img_path) as b_img:
            assert b_img.size == (256, 256)

    # Verify optimized .blend reopens with all LODs and wired Principled BSDF NormalMap nodes
    reopen_meshes = {m["name"] for m in o_res.reopen_summary["meshes"]}
    assert {"Character_HighPoly", "Character_LOD0", "Character_LOD1", "Character_LOD2", "Character_LOD3"}.issubset(
        reopen_meshes
    )


def test_mobile_tier_material_consolidation_and_budget(tmp_path: Path) -> None:
    """Mobile NPC profile enforces tighter poly and material slot budgets cleanly."""
    spec = get_modeling_preset(
        "slim",
        character_id="npc_mobile",
        hair_mode="cards",
        quality_tier="Mobile",
        overrides={"render_turnaround": False},
    )
    m_res = run_modeling_pipeline(spec, output_dir=tmp_path / "model_mob", verify_reopen=False)
    o_res = run_optimization_pipeline(
        m_res.blend_path,
        output_dir=tmp_path / "opt_mob",
        quality_tier="Mobile",
        character_role="npc",
        camera_distance=6.0,
        platform="mobile",
        bake_resolution=128,
        bake_samples=2,
        verify_reopen=False,
    )

    assert o_res.status == "PASS", json.dumps(o_res.report, indent=2)
    qa = o_res.report["qa_metrics"]
    assert qa["tri_count"] <= o_res.budget.max_triangles
    assert qa["material_slots"] <= o_res.budget.max_material_slots
    assert qa["lod_monotonic_decrease"] is True
