"""Texture projection and UV atlas baking subpackage for HRS."""

from __future__ import annotations

from .uv_texture import TextureBakeResult, bake_multiview_uv_atlas, sample_multiview_vertex_colors

__all__ = [
    "TextureBakeResult",
    "bake_multiview_uv_atlas",
    "sample_multiview_vertex_colors",
]
