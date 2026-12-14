"""Security, path confinement, AST builder inspection, and MANIFEST verification."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
from typing import Any, Sequence

from .environment import LEGACY_SKILL_ROOT

FORBIDDEN_BUILDER_IMPORTS: frozenset[str] = frozenset(
    {
        "subprocess",
        "shutil",
        "socket",
        "urllib",
        "http",
        "ftplib",
        "ctypes",
        "multiprocessing",
        "webbrowser",
    }
)

FORBIDDEN_BUILDER_CALLS: frozenset[str] = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "__import__",
        "system",
        "popen",
        "rmtree",
        "remove",
        "unlink",
    }
)

MCP_ALLOWED_MODULES: frozenset[str] = frozenset(
    {
        "bpy",
        "bmesh",
        "mathutils",
        "math",
        "cmath",
        "random",
        "colorsys",
        "json",
        "itertools",
        "functools",
        "collections",
        "statistics",
        "string",
        "re",
        "enum",
        "dataclasses",
        "typing",
        "decimal",
        "fractions",
        "textwrap",
        "unicodedata",
        "uuid",
        "copy",
        "heapq",
        "bisect",
        "array",
    }
)


class SecurityViolationError(ValueError):
    """Raised when a path escape, manifest mismatch, or unsafe builder AST construct is detected."""


def validate_safe_path(target: Path, allowed_root: Path) -> Path:
    """Resolve `target` and guarantee it remains inside `allowed_root`."""
    resolved_root = allowed_root.resolve()
    resolved_target = target.resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"Path {resolved_target} escapes allowed root {resolved_root}")
    return resolved_target


def verify_manifest(skill_root: Path | None = None) -> dict[str, Any]:
    """Verify SHA256 and byte counts of all files listed in blender-precision-control/MANIFEST.json."""
    root = (skill_root or LEGACY_SKILL_ROOT).resolve()
    manifest_path = root / "MANIFEST.json"
    if not manifest_path.is_file():
        return {
            "status": "FAIL",
            "checked_count": 0,
            "mismatches": [],
            "missing": [str(manifest_path)],
        }

    entries = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    mismatches: list[str] = []
    missing: list[str] = []
    checked = 0
    parent_root = root.parent.resolve()

    for entry in entries:
        rel_path = entry["path"]
        target = validate_safe_path(parent_root / rel_path, root)
        if not target.is_file():
            missing.append(rel_path)
            continue
        data = target.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != entry["sha256"] or len(data) != entry["bytes"]:
            mismatches.append(rel_path)
        checked += 1

    status = "PASS" if not mismatches and not missing and checked == len(entries) else "FAIL"
    return {
        "status": status,
        "checked_count": checked,
        "expected_count": len(entries),
        "mismatches": mismatches,
        "missing": missing,
    }


def _check_build_signature(parsed: ast.Module) -> str | None:
    """Verify the AST defines exactly one top-level `build(scene, collection, params)` function."""
    defs = [n for n in parsed.body if isinstance(n, ast.FunctionDef) and n.name == "build"]
    if len(defs) != 1:
        return "Builder must define exactly one top-level build(scene, collection, params) function"
    args = defs[0].args
    positional = len(args.posonlyargs) + len(args.args)
    required = positional - len(args.defaults)
    required_kw = any(default is None for default in args.kw_defaults)
    if required > 3 or (positional < 3 and args.vararg is None) or required_kw:
        return "build() must accept 3 positional arguments without extra required arguments"
    return None


def inspect_builder_script(
    builder_path: Path,
    trusted_roots: Sequence[Path] | None = None,
    strict_mcp_safe: bool = False,
) -> dict[str, Any]:
    """Statically inspect a Blender builder script before execution."""
    resolved = builder_path.resolve()
    violations: list[str] = []

    if not resolved.is_file():
        return {
            "safe": False,
            "violations": [f"Builder script does not exist: {resolved}"],
            "sha256": None,
            "path": str(resolved),
        }

    if trusted_roots:
        in_trusted = False
        for root in trusted_roots:
            try:
                validate_safe_path(resolved, root)
                in_trusted = True
                break
            except ValueError:
                continue
        if not in_trusted:
            violations.append(f"Builder path {resolved} is outside trusted roots")

    raw_bytes = resolved.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    source = raw_bytes.decode("utf-8-sig")

    try:
        parsed = ast.parse(source, filename=str(resolved))
    except SyntaxError as exc:
        return {
            "safe": False,
            "violations": [f"SyntaxError at line {exc.lineno}: {exc.msg}"],
            "sha256": sha256,
            "path": str(resolved),
        }

    sig_err = _check_build_signature(parsed)
    if sig_err:
        violations.append(sig_err)

    for node in ast.walk(parsed):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in FORBIDDEN_BUILDER_IMPORTS:
                    violations.append(f"line {node.lineno}: forbidden import {alias.name!r}")
                if strict_mcp_safe and root_mod not in MCP_ALLOWED_MODULES:
                    violations.append(f"line {node.lineno}: non-MCP-allowlisted import {alias.name!r}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root_mod = mod.split(".")[0]
            if root_mod in FORBIDDEN_BUILDER_IMPORTS:
                violations.append(f"line {node.lineno}: forbidden from-import {mod!r}")
            if strict_mcp_safe and root_mod not in MCP_ALLOWED_MODULES:
                violations.append(f"line {node.lineno}: non-MCP-allowlisted from-import {mod!r}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_BUILDER_CALLS:
                violations.append(f"line {node.lineno}: forbidden call {node.func.id}()")
            elif isinstance(node.func, ast.Attribute) and node.func.attr in FORBIDDEN_BUILDER_CALLS:
                violations.append(f"line {node.lineno}: forbidden method call .{node.func.attr}()")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
            violations.append(f"line {node.lineno}: dunder attribute access {node.attr!r} is forbidden")
        elif strict_mcp_safe and isinstance(node, (ast.ClassDef, ast.Lambda, ast.Global, ast.Nonlocal)):
            violations.append(f"line {node.lineno}: {type(node).__name__} is disallowed in strict MCP safe mode")

    return {
        "safe": len(violations) == 0,
        "violations": violations,
        "sha256": sha256,
        "path": str(resolved),
    }


def assert_builder_safe(
    builder_path: Path,
    trusted_roots: Sequence[Path] | None = None,
    strict_mcp_safe: bool = False,
) -> dict[str, Any]:
    """Inspect a builder script and raise SecurityViolationError if any rule is violated."""
    report = inspect_builder_script(
        builder_path,
        trusted_roots=trusted_roots,
        strict_mcp_safe=strict_mcp_safe,
    )
    if not report["safe"]:
        raise SecurityViolationError("; ".join(report["violations"]))
    return report
