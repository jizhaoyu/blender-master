"""Dynamic quality presets and budget evaluation for game character optimization."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

QualityTier = Literal["Mobile", "Indie", "AA", "AAA"]
CharacterRole = Literal["hero", "npc", "boss", "crowd"]
TargetPlatform = Literal["mobile", "switch", "pc", "console", "vr"]


class BudgetProfile(BaseModel):
    """Dynamic polygon, material, bone, texture, UV, and LOD budget profile."""

    quality_tier: QualityTier = "AA"
    character_role: CharacterRole = "hero"
    camera_distance: float = Field(default=3.0, ge=0.3, le=200.0)
    platform: TargetPlatform = "pc"

    max_triangles: int = Field(..., ge=500)
    warn_triangles: int = Field(..., ge=400)
    max_vertices: int = Field(..., ge=300)
    max_material_slots: int = Field(..., ge=1)
    max_bones: int = Field(..., ge=16)
    max_influences_per_vertex: int = Field(default=4, ge=1, le=8)
    max_texture_res: int = Field(..., ge=128)
    recommended_bake_res: int = Field(..., ge=128)

    lod_count: int = Field(default=4, ge=2, le=6)
    lod_ratios: list[float] = Field(default_factory=lambda: [1.0, 0.55, 0.28, 0.12])
    lod_screen_sizes: list[float] = Field(default_factory=lambda: [1.0, 0.45, 0.20, 0.08])

    min_quad_ratio: float = Field(default=0.70, ge=0.0, le=1.0)
    max_non_manifold_edges: int = Field(default=0, ge=0)
    max_degenerate_faces: int = Field(default=0, ge=0)
    uv_min_coverage: float = Field(default=0.15, ge=0.01, le=1.0)


_BASE_TIER_BUDGETS: dict[QualityTier, dict[str, Any]] = {
    "Mobile": {
        "max_triangles": 12000,
        "max_vertices": 9000,
        "max_material_slots": 8,
        "max_bones": 65,
        "max_influences_per_vertex": 4,
        "max_texture_res": 1024,
        "recommended_bake_res": 512,
        "lod_ratios": [1.0, 0.55, 0.28, 0.12],
        "min_quad_ratio": 0.65,
    },
    "Indie": {
        "max_triangles": 25000,
        "max_vertices": 18000,
        "max_material_slots": 10,
        "max_bones": 90,
        "max_influences_per_vertex": 4,
        "max_texture_res": 2048,
        "recommended_bake_res": 1024,
        "lod_ratios": [1.0, 0.55, 0.28, 0.12],
        "min_quad_ratio": 0.70,
    },
    "AA": {
        "max_triangles": 55000,
        "max_vertices": 38000,
        "max_material_slots": 12,
        "max_bones": 130,
        "max_influences_per_vertex": 4,
        "max_texture_res": 2048,
        "recommended_bake_res": 2048,
        "lod_ratios": [1.0, 0.52, 0.26, 0.10],
        "min_quad_ratio": 0.72,
    },
    "AAA": {
        "max_triangles": 110000,
        "max_vertices": 75000,
        "max_material_slots": 16,
        "max_bones": 200,
        "max_influences_per_vertex": 4,
        "max_texture_res": 4096,
        "recommended_bake_res": 2048,
        "lod_ratios": [1.0, 0.50, 0.25, 0.10],
        "min_quad_ratio": 0.75,
    },
}

_ROLE_SCALE: dict[CharacterRole, float] = {
    "hero": 1.00,
    "boss": 1.15,
    "npc": 0.65,
    "crowd": 0.35,
}

_PLATFORM_SCALE: dict[TargetPlatform, tuple[float, int]] = {
    "mobile": (0.75, 1024),
    "switch": (0.85, 2048),
    "vr": (0.80, 2048),
    "console": (1.00, 4096),
    "pc": (1.05, 4096),
}


def _distance_scale(camera_distance: float) -> float:
    """Scale effective poly/texture budget continuously with camera viewing distance."""
    if camera_distance <= 3.0:
        return 1.0
    if camera_distance >= 25.0:
        return 0.40
    t = (camera_distance - 3.0) / (25.0 - 3.0)
    return 1.0 - 0.60 * t


def resolve_budget_profile(
    quality_tier: QualityTier = "AA",
    *,
    character_role: CharacterRole = "hero",
    camera_distance: float = 3.0,
    platform: TargetPlatform = "pc",
) -> BudgetProfile:
    """Compute a dynamic BudgetProfile from tier, role, viewing distance, and target platform."""
    if quality_tier not in _BASE_TIER_BUDGETS:
        raise ValueError(f"Unknown quality_tier: {quality_tier!r}")
    if character_role not in _ROLE_SCALE:
        raise ValueError(f"Unknown character_role: {character_role!r}")
    if platform not in _PLATFORM_SCALE:
        raise ValueError(f"Unknown platform: {platform!r}")

    base = _BASE_TIER_BUDGETS[quality_tier]
    role_factor = _ROLE_SCALE[character_role]
    plat_factor, plat_max_tex = _PLATFORM_SCALE[platform]
    dist_factor = _distance_scale(camera_distance)
    combined = role_factor * plat_factor * dist_factor

    max_tris = max(1200, int(round(base["max_triangles"] * combined)))
    warn_tris = max(900, int(round(max_tris * 0.85)))
    max_verts = max(800, int(round(base["max_vertices"] * combined)))

    max_tex = min(int(base["max_texture_res"]), plat_max_tex)
    if camera_distance > 12.0 or character_role == "crowd":
        max_tex = max(256, max_tex // 2)

    rec_bake = min(int(base["recommended_bake_res"]), max_tex)
    max_mats = max(2, int(round(base["max_material_slots"] * (0.75 if character_role in ("npc", "crowd") else 1.0))))
    max_bones = max(24, int(round(base["max_bones"] * (0.75 if character_role == "crowd" else 1.0))))

    return BudgetProfile(
        quality_tier=quality_tier,
        character_role=character_role,
        camera_distance=camera_distance,
        platform=platform,
        max_triangles=max_tris,
        warn_triangles=warn_tris,
        max_vertices=max_verts,
        max_material_slots=max_mats,
        max_bones=max_bones,
        max_influences_per_vertex=int(base["max_influences_per_vertex"]),
        max_texture_res=max_tex,
        recommended_bake_res=rec_bake,
        lod_count=len(base["lod_ratios"]),
        lod_ratios=list(base["lod_ratios"]),
        min_quad_ratio=float(base["min_quad_ratio"]),
    )


def evaluate_budget(qa_metrics: dict[str, Any], budget: BudgetProfile) -> dict[str, Any]:
    """Evaluate collected topology/UV/material/LOD QA metrics against a BudgetProfile."""
    checks: list[dict[str, Any]] = []

    def _add(name: str, status: str, actual: Any, limit: Any, detail: str) -> None:
        checks.append(
            {
                "check": name,
                "status": status,
                "actual": actual,
                "limit": limit,
                "detail": detail,
            }
        )

    tri_count = int(qa_metrics.get("tri_count", 0))
    if tri_count <= 0:
        _add("tri_count", "FAIL", tri_count, f"<= {budget.max_triangles}", "Empty mesh (0 triangles)")
    elif tri_count > budget.max_triangles:
        _add("tri_count", "FAIL", tri_count, f"<= {budget.max_triangles}", "Exceeds max triangle budget")
    elif tri_count > budget.warn_triangles:
        _add("tri_count", "WARN", tri_count, f"<= {budget.warn_triangles}", "Above 85% warning threshold")
    else:
        _add("tri_count", "PASS", tri_count, f"<= {budget.max_triangles}", "Within triangle budget")

    vert_count = int(qa_metrics.get("vert_count", 0))
    _add(
        "vert_count",
        "PASS" if 0 < vert_count <= budget.max_vertices else "FAIL",
        vert_count,
        f"<= {budget.max_vertices}",
        "Vertex count check",
    )

    mat_slots = int(qa_metrics.get("material_slots", 0))
    _add(
        "material_slots",
        "PASS" if 1 <= mat_slots <= budget.max_material_slots else "FAIL",
        mat_slots,
        f"1..{budget.max_material_slots}",
        "Material slot count check",
    )

    uv_layers = int(qa_metrics.get("uv_layers", 0))
    _add(
        "uv_layers",
        "PASS" if uv_layers >= 1 else "FAIL",
        uv_layers,
        ">= 1",
        "UV layer presence check",
    )

    uv_bounds = qa_metrics.get("uv_bounds", [0.0, 0.0, 0.0, 0.0])
    in_bounds = (
        len(uv_bounds) == 4
        and uv_bounds[0] >= -1e-4
        and uv_bounds[1] >= -1e-4
        and uv_bounds[2] <= 1.0 + 1e-4
        and uv_bounds[3] <= 1.0 + 1e-4
        and uv_bounds[2] > uv_bounds[0]
        and uv_bounds[3] > uv_bounds[1]
    )
    _add(
        "uv_bounds",
        "PASS" if in_bounds else "FAIL",
        uv_bounds,
        "[0, 1]^2",
        "UV coordinates within normalized [0, 1]^2 bounds",
    )

    uv_cov = float(qa_metrics.get("uv_coverage", 0.0))
    _add(
        "uv_coverage",
        "PASS" if uv_cov >= budget.uv_min_coverage else "FAIL",
        uv_cov,
        f">= {budget.uv_min_coverage}",
        "UV atlas area utilization check",
    )

    quad_ratio = float(qa_metrics.get("quad_ratio", 0.0))
    _add(
        "quad_ratio",
        "PASS" if quad_ratio >= budget.min_quad_ratio else "WARN",
        quad_ratio,
        f">= {budget.min_quad_ratio}",
        "LOD0 quad-dominance check",
    )

    non_manifold = int(qa_metrics.get("non_manifold_edges", 0))
    _add(
        "non_manifold_edges",
        "PASS" if non_manifold <= budget.max_non_manifold_edges else "FAIL",
        non_manifold,
        f"<= {budget.max_non_manifold_edges}",
        "Topological manifold integrity check",
    )

    degen = int(qa_metrics.get("degenerate_faces", 0))
    _add(
        "degenerate_faces",
        "PASS" if degen <= budget.max_degenerate_faces else "FAIL",
        degen,
        f"<= {budget.max_degenerate_faces}",
        "Zero-area / degenerate face check",
    )

    tex_res = int(qa_metrics.get("texture_res", 0))
    _add(
        "texture_res",
        "PASS" if 64 <= tex_res <= budget.max_texture_res else "FAIL",
        tex_res,
        f"64..{budget.max_texture_res}",
        "Baked texture resolution within budget",
    )

    lod_monotonic = bool(qa_metrics.get("lod_monotonic_decrease", False))
    lod_count = len(qa_metrics.get("lod_levels", []))
    _add(
        "lod_chain",
        "PASS" if lod_monotonic and lod_count == budget.lod_count else "FAIL",
        {"count": lod_count, "monotonic": lod_monotonic},
        {"count": budget.lod_count, "monotonic": True},
        "LOD0..LOD3 strictly decreasing triangle count check",
    )

    failed = [c["check"] for c in checks if c["status"] == "FAIL"]
    warnings = [c["check"] for c in checks if c["status"] == "WARN"]
    overall = "FAIL" if failed else ("WARN" if warnings else "PASS")
    return {
        "status": overall,
        "failed_checks": failed,
        "warnings": warnings,
        "checks": checks,
    }
