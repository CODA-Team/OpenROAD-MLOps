# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path


def eval_tcl(ctx, script: str) -> str:
    """Evaluate Tcl in the current OpenROAD design context."""
    if not hasattr(ctx.design, "evalTclString"):
        raise RuntimeError("This OpenROAD Python build does not expose Design.evalTclString")
    return ctx.design.evalTclString(script)


def source_tcl_file(ctx, filename: str | Path) -> str:
    path = Path(filename)
    return eval_tcl(ctx, f"source {_tcl_quote(str(path))}")


def run_python_file(ctx, filename: str | Path) -> None:
    path = Path(filename)
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load Python hook {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    hook = getattr(module, "run", None)
    if hook is None:
        raise RuntimeError(f"Python hook {path} must define run(ctx)")
    if not callable(hook):
        raise RuntimeError(f"Python hook {path} run must be callable")
    if inspect.iscoroutinefunction(hook):
        raise RuntimeError(f"Python hook {path} run must be a synchronous function")
    hook(ctx)


def run_env_hook(ctx, key: str) -> None:
    value = ctx.env.get(key, "").strip()
    if not value:
        return
    if key.endswith("_PY"):
        run_python_file(ctx, value)
    elif key.endswith("_TCL"):
        py_key = _default_py_key(key)
        if ctx.env.get(py_key, "").strip():
            source_tcl_file(ctx, value)
        else:
            run_env_script_pair(ctx, key, py_key=py_key)
    else:
        raise ValueError(f"Unsupported hook key {key}")


def run_stage_hooks(ctx, hook_type: str, step_name: str) -> None:
    run_env_hook(ctx, f"{hook_type}_{step_name}_TCL")
    run_env_hook(ctx, f"{hook_type}_{step_name}_PY")


def run_stage_post_hook(ctx) -> None:
    hook_name = getattr(ctx, "stage_hook_name", "")
    if not hook_name or getattr(ctx, "stage_post_hook_ran", False):
        return
    run_stage_hooks(ctx, "POST", hook_name)
    ctx.stage_post_hook_ran = True


def skip_stage_post_hook(ctx) -> None:
    ctx.stage_post_hook_ran = True


def run_env_script_pair(ctx, tcl_key: str, py_key: str | None = None) -> bool:
    """Run a Tcl/Python-compatible script variable.

    In auto mode, an explicit *_PY script wins. If only the legacy Tcl variable
    is set and a same-path .py wrapper exists, run the wrapper; otherwise source
    the Tcl script for compatibility.
    """
    py_key = py_key or _default_py_key(tcl_key)
    mode = ctx.env.get("ORFS_SCRIPT_MODE", "auto").strip().lower()
    if mode not in {"auto", "tcl", "python"}:
        raise ValueError("ORFS_SCRIPT_MODE must be one of auto, tcl, python")

    tcl_value = ctx.env.get(tcl_key, "").strip()
    py_value = ctx.env.get(py_key, "").strip() if py_key else ""

    if mode != "tcl" and py_value:
        run_python_file(ctx, py_value)
        return True

    if not tcl_value:
        return False

    if mode != "tcl":
        py_path = _python_sibling(tcl_value)
        if py_path.exists():
            run_python_file(ctx, py_path)
            return True
        if mode == "python":
            raise FileNotFoundError(
                f"{tcl_key}={tcl_value} has no Python wrapper {py_path}"
            )

    source_tcl_file(ctx, tcl_value)
    return True


def run_script_path_pair(ctx, tcl_path: str | Path) -> bool:
    mode = ctx.env.get("ORFS_SCRIPT_MODE", "auto").strip().lower()
    if mode not in {"auto", "tcl", "python"}:
        raise ValueError("ORFS_SCRIPT_MODE must be one of auto, tcl, python")
    path = Path(tcl_path)
    if mode != "tcl":
        py_path = path.with_suffix(".py")
        if py_path.exists():
            run_python_file(ctx, py_path)
            return True
        if mode == "python":
            raise FileNotFoundError(f"{path} has no Python wrapper {py_path}")
    source_tcl_file(ctx, path)
    return True


def _default_py_key(tcl_key: str) -> str:
    if tcl_key.endswith("_TCL"):
        return tcl_key[:-4] + "_PY"
    return tcl_key + "_PY"


def _python_sibling(filename: str | Path) -> Path:
    return Path(filename).with_suffix(".py")


def _tcl_quote(value: str) -> str:
    return "{" + value.replace("\\", "\\\\").replace("}", "\\}") + "}"
