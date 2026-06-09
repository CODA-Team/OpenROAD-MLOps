# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import ast
import shlex
from pathlib import Path

from .direct_common import YosysDirectUnavailable
from .direct_synth import SynthOptions


DIRECT_STAGE_BY_SCRIPT = {
    "util.tcl": "util",
    "synth_preamble.tcl": "synth_preamble",
    "yosys_load.tcl": "yosys_load",
    "yosys_keep.tcl": "yosys_keep",
    "synth_canonicalize.tcl": "canonicalize",
    "synth_stdcells.tcl": "synth_stdcells",
    "synth_wrap_operators.tcl": "synth_wrap_operators",
    "synth.tcl": "synth",
}

EXTRA_DIRECT_STAGES = {
    "asap7_cva6_canonicalize",
}


def direct_stage_names() -> tuple[str, ...]:
    return tuple(sorted(set(DIRECT_STAGE_BY_SCRIPT.values()) | EXTRA_DIRECT_STAGES))


def direct_stage_for_script(script: str | Path) -> str | None:
    path = Path(script)
    if path.as_posix().endswith("designs/asap7/cva6/canonicalize.tcl") or path.as_posix().endswith(
        "designs/asap7/cva6/canonicalize.py"
    ):
        return "asap7_cva6_canonicalize"
    name = path.with_suffix(".tcl").name if path.suffix == ".py" else path.name
    return DIRECT_STAGE_BY_SCRIPT.get(name)


def direct_python_hook_for_script(script: str | Path) -> Path | None:
    """Return a same-path Python pyosys hook if it declares run_pyosys(runner)."""
    path = Path(script).with_suffix(".py")
    if not path.exists():
        return None
    try:
        text = path.read_text()
        tree = ast.parse(text, filename=str(path))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "run_pyosys":
            return path
    return None


def direct_unavailable_reason(config, stage: str) -> str:
    if _exists(config, "SYNTH_NETLIST_FILES"):
        return "SYNTH_NETLIST_FILES is handled by the Python cached-netlist stage, not direct pyosys"
    if stage in {"util", "synth_preamble"}:
        return ""

    if stage in {"canonicalize", "synth", "yosys_load", "yosys_keep", "synth_stdcells"} and not _words(
        config, "LIB_FILES"
    ):
        return "LIB_FILES is empty; direct pyosys standard-cell loading requires at least one Liberty file"

    if stage == "canonicalize":
        if _exists(config, "SYNTH_CANONICALIZE_PY"):
            if not direct_python_hook_for_script(config.get("SYNTH_CANONICALIZE_PY")):
                return "SYNTH_CANONICALIZE_PY must point to a Python hook defining run_pyosys(runner)"
            return ""
        if _exists(config, "SYNTH_CANONICALIZE_TCL"):
            hook_stage = direct_stage_for_script(config.get("SYNTH_CANONICALIZE_TCL"))
            hook_py = direct_python_hook_for_script(config.get("SYNTH_CANONICALIZE_TCL"))
            if not hook_stage and hook_py is None:
                return "SYNTH_CANONICALIZE_TCL is a Tcl hook and is kept on Tcl-compatible Yosys"
        if config.get("SYNTH_HDL_FRONTEND") == "verific":
            return "verific frontend is kept on Tcl-compatible Yosys"
        return ""

    if stage == "synth":
        if not _bool(config, "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH"):
            return "direct synth is experimental; set ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH=1 to run it"
        if config.get("SYNTH_HDL_FRONTEND") == "verific":
            return "verific frontend is kept on Tcl-compatible Yosys"
        synth_args_reason = _expanded_synth_args_unavailable_reason(config)
        if synth_args_reason:
            return synth_args_reason
        return ""

    if stage in {"yosys_load", "yosys_keep", "synth_stdcells", "synth_wrap_operators"}:
        return ""

    if stage == "asap7_cva6_canonicalize":
        return ""

    return f"no direct pyosys implementation for {stage}"


def _exists(config, key: str) -> bool:
    return bool(config.get(key).strip())


def _bool(config, key: str) -> bool:
    return config.get(key).strip().lower() not in {"", "0", "false", "no", "off"}


def _expanded_synth_args_unavailable_reason(config) -> str:
    strategy = config.get("ORFS_YOSYS_DIRECT_SYNTH_STRATEGY", "expanded").strip().lower() or "expanded"
    if strategy not in {"expanded", "native"}:
        return "ORFS_YOSYS_DIRECT_SYNTH_STRATEGY must be one of expanded or native"
    if strategy == "native":
        return ""

    args = _words(config, "SYNTH_ARGS")
    if _exists(config, "SYNTH_OPERATIONS_ARGS"):
        args.extend(_words(config, "SYNTH_OPERATIONS_ARGS"))
    else:
        args.extend(["-extra-map", str(Path(config.get("FLOW_HOME")) / "platforms" / "common" / "lcu_kogge_stone.v")])
    if _exists(config, "SYNTH_OPT_HIER"):
        args.append("-hieropt")

    try:
        SynthOptions.from_args(args)
    except YosysDirectUnavailable as exc:
        return (
            f"direct pyosys expanded synth args unsupported: {exc}; "
            "set ORFS_YOSYS_DIRECT_SYNTH_STRATEGY=native for a direct native-synth diagnostic run, "
            "or use Tcl-compatible Yosys"
        )
    return ""


def _words(config, key: str) -> list[str]:
    value = config.get(key)
    return shlex.split(value) if value else []
