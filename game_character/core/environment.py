"""Environment discovery and capability probing for Windows 11 & Blender 5.x."""

from __future__ import annotations

import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT: Path = Path(__file__).resolve().parents[2]
LEGACY_SKILL_ROOT: Path = REPO_ROOT / "blender-precision-control"

_BLENDER_PROBE_EXPR = """
import addon_utils, bpy, json, sys
p = bpy.context.preferences.addons['cycles'].preferences
gpu_backends = []
for b in ('OPTIX', 'CUDA', 'HIP', 'ONEAPI'):
    try:
        p.compute_device_type = b
        p.get_devices()
        devices = [d.name for d in p.devices if d.type == b]
        if devices:
            gpu_backends.append({'backend': b, 'devices': devices})
    except Exception:
        pass
addons = {}
for m in addon_utils.modules():
    name = m.__name__
    if any(k in name.lower() for k in ('rigify', 'fbx', 'gltf', 'usd')):
        loaded_default, loaded_state = addon_utils.check(name)
        addons[name] = {'default': bool(loaded_default), 'enabled': bool(loaded_state)}
payload = {
    'version_string': bpy.app.version_string,
    'version': list(bpy.app.version),
    'blender_python': sys.version.split()[0],
    'cycles_gpu': gpu_backends,
    'addons': addons,
    'ops': {
        'fbx_export': hasattr(bpy.ops.export_scene, 'fbx'),
        'fbx_import': hasattr(bpy.ops.import_scene, 'fbx'),
        'gltf_export': hasattr(bpy.ops.export_scene, 'gltf'),
        'gltf_import': hasattr(bpy.ops.import_scene, 'gltf'),
        'usd_export': hasattr(bpy.ops.wm, 'usd_export'),
        'usd_import': hasattr(bpy.ops.wm, 'usd_import'),
    },
    'cloth_modifier': 'CLOTH' in [i.identifier for i in bpy.types.Modifier.bl_rna.properties['type'].enum_items],
}
print('BMC_PROBE_JSON=' + json.dumps(payload, ensure_ascii=True))
""".strip()


def _candidate_blender_paths() -> list[Path]:
    """Return ordered candidate Blender paths for Windows / Steam / Blender Foundation."""
    candidates: list[Path] = []
    env_exe = os.environ.get("BLENDER_EXE", "").strip()
    if env_exe:
        candidates.append(Path(env_exe))
    which_exe = shutil.which("blender")
    if which_exe:
        candidates.append(Path(which_exe))

    steam_candidates = [
        Path(r"D:\soft\Steam\steamapps\common\Blender\blender.exe"),
        Path(r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe"),
        Path(r"C:\Program Files\Steam\steamapps\common\Blender\blender.exe"),
    ]
    candidates.extend(steam_candidates)

    for base in (Path(r"C:\Program Files\Blender Foundation"), Path(r"D:\soft")):
        if base.is_dir():
            for match in sorted(base.glob("Blender*"), reverse=True):
                exe = match / "blender.exe"
                candidates.append(exe)
    return candidates


def discover_blender(explicit_path: str | Path | None = None) -> Path:
    """Locate a working Blender executable, checking explicit path, env, PATH, and standard Windows dirs."""
    if explicit_path is not None:
        candidate = Path(explicit_path)
        if candidate.is_file():
            return candidate.resolve()
        resolved = shutil.which(str(explicit_path))
        if resolved:
            return Path(resolved).resolve()
        raise FileNotFoundError(f"Explicit Blender executable not found: {explicit_path}")

    seen: set[Path] = set()
    for candidate in _candidate_blender_paths():
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.is_file():
            return resolved

    raise FileNotFoundError(
        "Blender executable not found. Install Blender 5.x or set BLENDER_EXE to blender.exe."
    )


def probe_blender(blender_exe: Path, timeout_seconds: float = 30.0) -> dict[str, Any]:
    """Run a read-only headless Blender probe and parse structured runtime capabilities."""
    cmd = [
        str(blender_exe),
        "--background",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "1",
        "--python-expr",
        _BLENDER_PROBE_EXPR,
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Blender probe exited with {proc.returncode}: {proc.stderr.strip() or proc.stdout.strip()}"
        )
    for line in proc.stdout.splitlines():
        if line.startswith("BMC_PROBE_JSON="):
            data = json.loads(line.split("BMC_PROBE_JSON=", 1)[1])
            data["executable"] = str(blender_exe)
            return data
    raise RuntimeError("Blender probe completed without BMC_PROBE_JSON output")


def _probe_python_packages() -> dict[str, bool]:
    """Check availability of core and optional ML/vision/MCP packages without importing heavy libs."""
    names = [
        "PIL",
        "numpy",
        "cv2",
        "scipy",
        "sklearn",
        "pydantic",
        "yaml",
        "pytest",
        "torch",
        "torchvision",
        "onnxruntime",
        "mcp",
        "mediapipe",
        "ultralytics",
        "rembg",
        "trimesh",
        "smplx",
        "open3d",
    ]
    return {name: importlib.util.find_spec(name) is not None for name in names}


def _probe_torch_cuda() -> dict[str, Any]:
    """Inspect PyTorch CUDA availability safely if torch is installed."""
    if importlib.util.find_spec("torch") is None:
        return {"installed": False, "cuda_available": False, "device_name": None}
    try:
        import torch

        cuda_ok = bool(torch.cuda.is_available())
        device_name = torch.cuda.get_device_name(0) if cuda_ok else None
        return {
            "installed": True,
            "version": str(torch.__version__),
            "cuda_available": cuda_ok,
            "device_name": device_name,
        }
    except Exception as exc:  # pragma: no cover - defensive fallback
        return {"installed": True, "cuda_available": False, "error": f"{type(exc).__name__}: {exc}"}


def probe_environment(blender_path: str | Path | None = None) -> dict[str, Any]:
    """Aggregate host OS, Python, GPU, Blender, MCP safe-mode, and legacy MANIFEST status."""
    from .security import verify_manifest

    blender_info: dict[str, Any]
    try:
        blender_exe = discover_blender(blender_path)
        blender_info = probe_blender(blender_exe)
    except Exception as exc:
        blender_info = {"available": False, "error": f"{type(exc).__name__}: {exc}"}
    else:
        blender_info["available"] = True

    return {
        "os": platform.platform(),
        "python_executable": sys.executable,
        "python_version": platform.python_version(),
        "packages": _probe_python_packages(),
        "torch_cuda": _probe_torch_cuda(),
        "blender_mcp_safe_mode": os.environ.get("BLENDER_MCP_SAFE_MODE", ""),
        "blender": blender_info,
        "legacy_manifest": verify_manifest(),
    }
