# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import ast
import json
import sys
import types
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

fake_openroad = types.ModuleType("openroad")
fake_openroad.sta = types.SimpleNamespace()
sys.modules.setdefault("openroad", fake_openroad)

from orfs.runner import STAGES
from orfs.config import load_flow_config
from orfs.stage_entry import STAGE_HOOK_NAMES
from orfs.tools.inventory import (
    config_mks,
    flow_script_tcl_files,
    missing_flow_script_companions,
    missing_openroad_tcl_wrappers,
    missing_platform_design_companions,
    missing_yosys_tcl_wrappers,
    non_direct_yosys_tcl_wrappers,
    platform_design_tcl_files,
    platform_tcl_files,
    referenced_openroad_tcl_files,
    referenced_yosys_tcl_files,
    tcl_bridge_flow_script_companions,
    tcl_bridge_platform_design_companions,
)
from orfs.tools.target_coverage import missing_targets
from orfs.tools.tcl_bridge_audit import audit_bridges


@dataclass
class AuditItem:
    requirement: str
    status: str
    evidence: str


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit local evidence for the Tcl/Python-compatible ORFS flow.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args(argv)

    items = [
        _audit_yosys_python_orchestration(),
        _audit_sdc_tcl_compatibility(),
        _audit_config_wrappers(),
        _audit_platform_and_design_tcl_wrappers(),
        _audit_hooks(),
        _audit_gui_python_bridge(),
        _audit_tcl_bridges(),
        _audit_makefile_free_runner(),
        _audit_subprocess_hygiene(),
        _audit_target_coverage(),
    ]

    if args.json:
        print(json.dumps([asdict(item) for item in items], indent=2, sort_keys=True))
    else:
        width = max(len(item.status) for item in items)
        for item in items:
            print(f"{item.status.upper():<{width}} {item.requirement}: {item.evidence}")
    return 1 if any(item.status == "fail" for item in items) else 0


def _audit_yosys_python_orchestration() -> AuditItem:
    missing = missing_yosys_tcl_wrappers()
    non_direct = non_direct_yosys_tcl_wrappers()
    yosys_stages = [
        STAGES.get("1_1_yosys_canonicalize"),
        STAGES.get("1_2_yosys"),
    ]
    stage_ok = all(stage and stage.python and not stage.openroad for stage in yosys_stages)
    refs = referenced_yosys_tcl_files()
    helper = PYTHON_DIR / "orfs" / "yosys_helpers.py"
    helper_text = helper.read_text()
    helper_ok = "ORFS_YOSYS_MODE" in helper_text and "_run_yosys_script_pyosys" in helper_text
    if missing or non_direct or not stage_ok or not helper_ok:
        return AuditItem(
            "Yosys Python orchestration",
            "fail",
            (
                f"stages_ok={stage_ok}, helper_ok={helper_ok}, "
                f"missing_companions={len(missing)}, non_direct_companions={len(non_direct)}"
            ),
        )
    return AuditItem(
        "Yosys Python orchestration",
        "pass",
        (
            f"2 Python flow stages, {len(refs)} referenced Yosys Tcl files, "
            f"{len(refs)} direct-stage Python companions"
        ),
    )


def _audit_sdc_tcl_compatibility() -> AuditItem:
    helper = PYTHON_DIR / "orfs" / "openroad_helpers.py"
    text = helper.read_text()
    required = (
        'mode not in {"auto", "tcl", "python"}',
        'if mode in {"auto", "tcl"}:',
        "source_tcl_file(ctx, sdc_path)",
        "read_sdc_file(ctx.design, sdc_path)",
    )
    missing = [needle for needle in required if needle not in text]
    if missing:
        return AuditItem("SDC Tcl compatibility", "fail", f"missing source markers: {missing}")
    return AuditItem(
        "SDC Tcl compatibility",
        "pass",
        "auto/tcl source original SDC; python mode uses restricted parser only when requested",
    )


def _audit_config_wrappers() -> AuditItem:
    configs = config_mks()
    sample = load_flow_config("designs/nangate45/gcd/config.mk")
    if sample.get("DESIGN_NAME") != "gcd":
        return AuditItem("config.mk direct load", "fail", "nangate45/gcd config.mk did not load directly")
    return AuditItem(
        "config.mk direct load",
        "pass",
        f"{len(configs)} config.mk files remain loadable directly; config.py wrappers are optional",
    )


def _audit_platform_and_design_tcl_wrappers() -> AuditItem:
    missing = missing_openroad_tcl_wrappers()
    missing_flow_scripts = missing_flow_script_companions()
    missing_platform_design = missing_platform_design_companions()
    tcl_bridge_flow_scripts = tcl_bridge_flow_script_companions()
    tcl_bridge_platform_design = tcl_bridge_platform_design_companions()
    missing_design_scripts = [
        path.with_suffix(".py")
        for path in sorted((FLOW / "designs").rglob("*.tcl"))
        if not path.with_suffix(".py").exists()
    ]
    platform_count = len(platform_tcl_files())
    platform_design_count = len(platform_design_tcl_files())
    flow_script_count = len(flow_script_tcl_files())
    referenced_count = len(referenced_openroad_tcl_files())
    if (
        missing
        or missing_flow_scripts
        or missing_design_scripts
        or missing_platform_design
        or tcl_bridge_flow_scripts
        or tcl_bridge_platform_design
    ):
        return AuditItem(
            "platform/design Tcl Python entries",
            "fail",
            (
                f"{len(missing)} missing OpenROAD Python companions, "
                f"{len(missing_flow_scripts)} missing flow/scripts companions, "
                f"{len(missing_design_scripts)} missing design Tcl companions, "
                f"{len(missing_platform_design)} missing platform/design companions, "
                f"{len(tcl_bridge_flow_scripts)} flow/scripts Tcl-bridge companions, "
                f"{len(tcl_bridge_platform_design)} platform/design Tcl-bridge companions"
            ),
        )
    return AuditItem(
        "platform/design Tcl Python entries",
        "pass",
        (
            f"{platform_count} platform Tcl files, {platform_design_count} platform/design Tcl files, "
            f"{referenced_count} design-config Tcl refs, {flow_script_count} "
            "flow/scripts Tcl files, 0 missing companions, 0 flow/scripts Tcl-bridge companions, "
            "0 platform/design Tcl-bridge companions"
        ),
    )


def _audit_hooks() -> AuditItem:
    compat = PYTHON_DIR / "orfs" / "compat.py"
    text = compat.read_text()
    required = (
        "run_stage_hooks",
        "run_stage_post_hook",
        "run_env_hook",
        "_PY",
        "_TCL",
    )
    missing = [needle for needle in required if needle not in text]
    if missing or not STAGE_HOOK_NAMES:
        return AuditItem("Tcl/Python hooks", "fail", f"missing={missing}, hook_names={len(STAGE_HOOK_NAMES)}")
    return AuditItem(
        "Tcl/Python hooks",
        "pass",
        f"{len(STAGE_HOOK_NAMES)} OpenROAD stage hook names, PRE/POST Tcl and Python dispatch present",
    )


def _audit_gui_python_bridge() -> AuditItem:
    main_cc = REPO / "tools" / "OpenROAD" / "src" / "Main.cc"
    gui_input = REPO / "tools" / "OpenROAD" / "src" / "gui" / "src" / "tclCmdInputWidget.cpp"
    py_i = REPO / "tools" / "OpenROAD" / "src" / "OpenRoad-py.i"
    checks = {
        main_cc: (
            'Tcl_CreateCommand(interp, "python", pythonTclCmd',
            'Tcl_CreateCommand(interp, "py", pythonTclCmd',
            'PyDict_SetItemString(globals, "tcl", tcl_func)',
            "ord.current_design_handle()",
        ),
        gui_input: (
            "pythonCodeForEvaluation",
            'startsWith(command, "py:")',
            'startsWith(command, "python:")',
            'startsWith(command, "%%python")',
            "InputMode::Python",
            'Tcl_NewStringObj("python", -1)',
            "Tcl_EvalObjv(interp_, 2, objv, TCL_EVAL_GLOBAL)",
        ),
        py_i: (
            "current_design_handle_py",
            'Tcl_GetAssocData(interp, "design", nullptr)',
        ),
    }
    missing: list[str] = []
    for path, needles in checks.items():
        text = path.read_text() if path.exists() else ""
        for needle in needles:
            if needle not in text:
                missing.append(f"{path}: {needle}")
    if missing:
        return AuditItem("GUI Python command entry", "fail", "; ".join(missing))
    return AuditItem(
        "GUI Python command entry",
        "pass",
        "source registers python/py Tcl commands, direct GUI Python prefixes, and ord/design/tech/tcl()",
    )


def _audit_tcl_bridges() -> AuditItem:
    report = audit_bridges()
    if report.unknown_count:
        unknown = [f"{use.path}:{use.line}" for use in report.uses if use.status == "unknown"]
        return AuditItem("Tcl bridge audit", "fail", f"unknown Tcl bridge uses: {', '.join(unknown)}")
    categories = sorted({use.category for use in report.uses})
    return AuditItem(
        "Tcl bridge audit",
        "pass",
        f"{len(report.uses)} allowed runtime bridge uses across categories: {', '.join(categories)}",
    )


def _audit_makefile_free_runner() -> AuditItem:
    offenders: list[str] = []
    needles = ("OPENROAD_CMD", "UNSET_AND_MAKE", " make ", "\tmake ")
    skip = {
        Path(__file__).resolve(),
        PYTHON_DIR / "orfs" / "tools" / "smoke_test.py",
    }
    for path in sorted((PYTHON_DIR / "orfs").rglob("*.py")) + [PYTHON_DIR / "orfs_flow.py"]:
        if path in skip:
            continue
        text = path.read_text()
        for needle in needles:
            if needle in text:
                offenders.append(f"{path.relative_to(REPO)}:{needle.strip()}")
    if offenders:
        return AuditItem("Python runner avoids Makefile calls", "fail", "; ".join(offenders))
    return AuditItem("Python runner avoids Makefile calls", "pass", "no Makefile invocation markers in flow/python/orfs")


def _audit_subprocess_hygiene() -> AuditItem:
    offenders: list[str] = []
    for path in _subprocess_runtime_files():
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if _is_shell_true_call(node):
                offenders.append(f"{path.relative_to(REPO)}:{node.lineno}: shell=True")
            if _is_os_popen_call(node):
                offenders.append(f"{path.relative_to(REPO)}:{node.lineno}: os.popen")
    if offenders:
        return AuditItem("Python runtime avoids shell-string subprocess", "fail", "; ".join(offenders))
    return AuditItem(
        "Python runtime avoids shell-string subprocess",
        "pass",
        "no shell=True or os.popen calls in Python ORFS runtime/script/platform/design helpers",
    )


def _subprocess_runtime_files() -> list[Path]:
    files = [
        PYTHON_DIR / "orfs_flow.py",
        *sorted((PYTHON_DIR / "orfs").rglob("*.py")),
        *sorted((FLOW / "scripts").glob("*.py")),
        *sorted((FLOW / "platforms").rglob("*.py")),
        *sorted((FLOW / "designs").rglob("*.py")),
    ]
    skip = {
        Path(__file__).resolve(),
        PYTHON_DIR / "orfs" / "tools" / "smoke_test.py",
    }
    return [path for path in files if path.exists() and path not in skip]


def _is_shell_true_call(node: ast.Call) -> bool:
    return any(
        keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True
        for keyword in node.keywords
    )


def _is_os_popen_call(node: ast.Call) -> bool:
    func = node.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "popen"
        and isinstance(func.value, ast.Name)
        and func.value.id == "os"
    )


def _audit_target_coverage() -> AuditItem:
    missing = missing_targets()
    if missing:
        return AuditItem("Makefile target compatibility", "fail", f"{len(missing)} unexpected missing targets")
    return AuditItem("Makefile target compatibility", "pass", "explicit target coverage audit has no unexpected gaps")


if __name__ == "__main__":
    raise SystemExit(main())
