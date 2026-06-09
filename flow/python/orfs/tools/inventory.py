# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.config import load_flow_config


OPENROAD_TCL_KEYS = (
    "PLATFORM_TCL",
    "LAYER_PARASITICS_FILE",
    "SET_RC_TCL",
    "RC_FILE",
    "MAKE_TRACKS",
    "FASTROUTE_TCL",
    "FOOTPRINT_TCL",
    "IO_CONSTRAINTS",
    "MACRO_WRAPPERS",
    "MACRO_PLACEMENT_TCL",
    "TAPCELL_TCL",
    "PDN_TCL",
)

YOSYS_TCL_KEYS = (
    "SYNTH_SCRIPT",
    "SYNTH_CANONICALIZE_TCL",
)

TCL_BRIDGE_MARKERS = (
    "run_tcl_compatible",
    "source_tcl_file",
    "eval_tcl",
    "evalTclString",
)

YOSYS_DIRECT_STAGE_MARKERS = (
    ("DIRECT_STAGE =", "run_yosys_stage_entry("),
    ("run_yosys_direct_stage(", "run_pyosys("),
)


@dataclass
class TclReference:
    path: Path
    users: set[str] = field(default_factory=set)


def config_mks() -> list[Path]:
    return sorted(FLOW.rglob("config.mk"))


def platform_tcl_files() -> list[Path]:
    return sorted((FLOW / "platforms").rglob("*.tcl"))


def flow_script_tcl_files() -> list[Path]:
    return sorted((FLOW / "scripts").glob("*.tcl"))


def platform_design_tcl_files() -> list[Path]:
    return sorted([*platform_tcl_files(), *sorted((FLOW / "designs").rglob("*.tcl"))])


def referenced_openroad_tcl_files() -> dict[Path, TclReference]:
    refs: dict[Path, TclReference] = {}
    for config_mk in sorted((FLOW / "designs").rglob("config.mk")):
        config = load_flow_config(config_mk.relative_to(FLOW))
        for key in OPENROAD_TCL_KEYS:
            for value in config.words(key):
                path = Path(value)
                if path.suffix != ".tcl" or not path.exists():
                    continue
                path = path.resolve()
                ref = refs.setdefault(path, TclReference(path=path))
                ref.users.add(f"{_rel(config_mk)}:{key}")
    return refs


def referenced_yosys_tcl_files() -> dict[Path, TclReference]:
    refs: dict[Path, TclReference] = {}
    canonicalize = FLOW / "scripts" / "synth_canonicalize.tcl"
    _add_ref(refs, canonicalize, "python-stage:1_1_yosys_canonicalize")
    _add_ref(refs, FLOW / "scripts" / "synth.tcl", "default:SYNTH_SCRIPT")
    _add_ref(refs, FLOW / "scripts" / "yosys_keep.tcl", "python-cli:--run-yosys default")

    for config_mk in sorted((FLOW / "designs").rglob("config.mk")):
        config = load_flow_config(config_mk.relative_to(FLOW))
        for key in YOSYS_TCL_KEYS:
            for value in config.words(key):
                path = Path(value)
                if path.suffix != ".tcl" or not path.exists():
                    continue
                _add_ref(refs, path, f"{_rel(config_mk)}:{key}")

    pending = list(refs)
    seen: set[Path] = set()
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        for sourced in _sourced_tcl_files(path):
            if not sourced.exists():
                continue
            before = set(refs)
            _add_ref(refs, sourced, f"{_rel(path)}:source")
            if sourced.resolve() not in before:
                pending.append(sourced.resolve())
    return refs


def openroad_tcl_companion_sources() -> set[Path]:
    sources = {path.resolve() for path in platform_tcl_files()}
    sources.update(referenced_openroad_tcl_files())
    return sources


def openroad_tcl_wrapper_sources() -> set[Path]:
    return openroad_tcl_companion_sources()


def yosys_tcl_companion_sources() -> set[Path]:
    return set(referenced_yosys_tcl_files())


def yosys_tcl_wrapper_sources() -> set[Path]:
    return yosys_tcl_companion_sources()


def missing_config_wrappers() -> list[Path]:
    return [path.parent / "config.py" for path in config_mks() if not (path.parent / "config.py").exists()]


def missing_openroad_tcl_wrappers() -> list[Path]:
    return [path.with_suffix(".py") for path in sorted(openroad_tcl_companion_sources()) if not path.with_suffix(".py").exists()]


def missing_platform_design_companions() -> list[Path]:
    return [path.with_suffix(".py") for path in platform_design_tcl_files() if not path.with_suffix(".py").exists()]


def wrapper_only_platform_design_companions() -> list[Path]:
    return tcl_bridge_platform_design_companions()


def tcl_bridge_platform_design_companions() -> list[Path]:
    return _tcl_bridge_companions(platform_design_tcl_files())


def missing_flow_script_companions() -> list[Path]:
    return [path.with_suffix(".py") for path in flow_script_tcl_files() if not path.with_suffix(".py").exists()]


def wrapper_only_flow_script_companions() -> list[Path]:
    return tcl_bridge_flow_script_companions()


def tcl_bridge_flow_script_companions() -> list[Path]:
    return _tcl_bridge_companions(flow_script_tcl_files())


def missing_yosys_tcl_wrappers() -> list[Path]:
    return [path.with_suffix(".py") for path in sorted(yosys_tcl_companion_sources()) if not path.with_suffix(".py").exists()]


def yosys_direct_stage_companions() -> list[Path]:
    companions = []
    for tcl_file in sorted(yosys_tcl_companion_sources()):
        py_file = tcl_file.with_suffix(".py")
        if py_file.exists() and _has_yosys_direct_stage_marker(py_file):
            companions.append(py_file)
    return companions


def non_direct_yosys_tcl_wrappers() -> list[Path]:
    wrappers = []
    for tcl_file in sorted(yosys_tcl_companion_sources()):
        py_file = tcl_file.with_suffix(".py")
        if py_file.exists() and not _has_yosys_direct_stage_marker(py_file):
            wrappers.append(py_file)
    return wrappers


def summary() -> dict[str, object]:
    refs = referenced_openroad_tcl_files()
    yosys_refs = referenced_yosys_tcl_files()
    direct_yosys = yosys_direct_stage_companions()
    non_direct_yosys = non_direct_yosys_tcl_wrappers()
    return {
        "config_mk_count": len(config_mks()),
        "config_wrapper_count": len([path for path in config_mks() if (path.parent / "config.py").exists()]),
        "platform_tcl_count": len(platform_tcl_files()),
        "flow_script_tcl_count": len(flow_script_tcl_files()),
        "flow_script_companion_count": len(
            [path for path in flow_script_tcl_files() if path.with_suffix(".py").exists()]
        ),
        "flow_script_wrapper_only_count": len(wrapper_only_flow_script_companions()),
        "flow_script_tcl_bridge_count": len(tcl_bridge_flow_script_companions()),
        "platform_design_tcl_count": len(platform_design_tcl_files()),
        "platform_design_companion_count": len(
            [path for path in platform_design_tcl_files() if path.with_suffix(".py").exists()]
        ),
        "platform_design_wrapper_only_count": len(wrapper_only_platform_design_companions()),
        "platform_design_tcl_bridge_count": len(tcl_bridge_platform_design_companions()),
        "referenced_openroad_tcl_count": len(refs),
        "openroad_tcl_companion_source_count": len(openroad_tcl_companion_sources()),
        "openroad_tcl_wrapper_source_count": len(openroad_tcl_companion_sources()),
        "referenced_yosys_tcl_count": len(yosys_refs),
        "yosys_tcl_companion_source_count": len(yosys_tcl_companion_sources()),
        "yosys_tcl_wrapper_source_count": len(yosys_tcl_companion_sources()),
        "yosys_direct_stage_companion_count": len(direct_yosys),
        "non_direct_yosys_tcl_wrapper_count": len(non_direct_yosys),
        "missing_config_wrappers": [_rel(path) for path in missing_config_wrappers()],
        "missing_flow_script_companions": [_rel(path) for path in missing_flow_script_companions()],
        "wrapper_only_flow_script_companions": [
            _rel(path) for path in wrapper_only_flow_script_companions()
        ],
        "tcl_bridge_flow_script_companions": [
            _rel(path) for path in tcl_bridge_flow_script_companions()
        ],
        "missing_openroad_tcl_wrappers": [_rel(path) for path in missing_openroad_tcl_wrappers()],
        "missing_platform_design_companions": [_rel(path) for path in missing_platform_design_companions()],
        "wrapper_only_platform_design_companions": [
            _rel(path) for path in wrapper_only_platform_design_companions()
        ],
        "tcl_bridge_platform_design_companions": [
            _rel(path) for path in tcl_bridge_platform_design_companions()
        ],
        "missing_yosys_tcl_wrappers": [_rel(path) for path in missing_yosys_tcl_wrappers()],
        "yosys_direct_stage_companions": [_rel(path) for path in direct_yosys],
        "non_direct_yosys_tcl_wrappers": [_rel(path) for path in non_direct_yosys],
        "referenced_openroad_tcl": {
            _rel(path): sorted(ref.users) for path, ref in sorted(refs.items(), key=lambda item: str(item[0]))
        },
        "referenced_yosys_tcl": {
            _rel(path): sorted(ref.users) for path, ref in sorted(yosys_refs.items(), key=lambda item: str(item[0]))
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report Python ORFS compatibility wrapper coverage.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args(argv)

    data = summary()
    if args.json:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        print(f"config.mk files: {data['config_mk_count']}")
        print(f"config.py wrappers: {data['config_wrapper_count']}")
        print(f"flow/scripts Tcl files: {data['flow_script_tcl_count']}")
        print(f"flow/scripts Python companions: {data['flow_script_companion_count']}")
        print(f"flow/scripts wrapper-only companions: {data['flow_script_wrapper_only_count']}")
        print(f"flow/scripts Tcl-bridge companions: {data['flow_script_tcl_bridge_count']}")
        print(f"platform Tcl files: {data['platform_tcl_count']}")
        print(f"platform/design Tcl files: {data['platform_design_tcl_count']}")
        print(f"platform/design Python companions: {data['platform_design_companion_count']}")
        print(f"platform/design wrapper-only companions: {data['platform_design_wrapper_only_count']}")
        print(f"platform/design Tcl-bridge companions: {data['platform_design_tcl_bridge_count']}")
        print(f"design-config referenced OpenROAD Tcl files: {data['referenced_openroad_tcl_count']}")
        print(f"OpenROAD Tcl Python companion source set: {data['openroad_tcl_companion_source_count']}")
        print(f"Python-flow referenced Yosys Tcl files: {data['referenced_yosys_tcl_count']}")
        print(f"Yosys Tcl Python companion source set: {data['yosys_tcl_companion_source_count']}")
        print(f"Yosys direct-stage Python companions: {data['yosys_direct_stage_companion_count']}")
        print(f"non-direct Yosys Tcl wrappers: {data['non_direct_yosys_tcl_wrapper_count']}")
        print(f"missing config wrappers: {len(data['missing_config_wrappers'])}")
        print(f"missing flow/scripts companions: {len(data['missing_flow_script_companions'])}")
        print(f"wrapper-only flow/scripts companions: {len(data['wrapper_only_flow_script_companions'])}")
        print(f"Tcl-bridge flow/scripts companions: {len(data['tcl_bridge_flow_script_companions'])}")
        print(f"missing OpenROAD Tcl wrappers: {len(data['missing_openroad_tcl_wrappers'])}")
        print(f"missing platform/design companions: {len(data['missing_platform_design_companions'])}")
        print(f"wrapper-only platform/design companions: {len(data['wrapper_only_platform_design_companions'])}")
        print(f"Tcl-bridge platform/design companions: {len(data['tcl_bridge_platform_design_companions'])}")
        print(f"missing Yosys Tcl wrappers: {len(data['missing_yosys_tcl_wrappers'])}")
    return 0


def _add_ref(refs: dict[Path, TclReference], path: Path, user: str) -> None:
    resolved = path.resolve()
    ref = refs.setdefault(resolved, TclReference(path=resolved))
    ref.users.add(user)


def _tcl_bridge_companions(tcl_files: list[Path]) -> list[Path]:
    companions = []
    for tcl_file in tcl_files:
        py_file = tcl_file.with_suffix(".py")
        if py_file.exists() and _has_tcl_bridge_marker(py_file):
            companions.append(py_file)
    return companions


def _has_tcl_bridge_marker(py_file: Path) -> bool:
    text = py_file.read_text()
    return any(marker in text for marker in TCL_BRIDGE_MARKERS)


def _has_yosys_direct_stage_marker(py_file: Path) -> bool:
    text = py_file.read_text()
    return any(all(marker in text for marker in markers) for markers in YOSYS_DIRECT_STAGE_MARKERS)


def _sourced_tcl_files(path: Path) -> list[Path]:
    if not path.exists():
        return []
    sourced: list[Path] = []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped.startswith("source "):
            continue
        token = stripped.split(None, 1)[1].split()[0]
        token = token.strip("{}\"'")
        token = token.replace("$::env(SCRIPTS_DIR)", str(FLOW / "scripts"))
        token = token.replace("${SCRIPTS_DIR}", str(FLOW / "scripts"))
        if "$" in token:
            continue
        sourced.append(Path(token))
    return sourced


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO))
    except ValueError:
        return str(path)


if __name__ == "__main__":
    raise SystemExit(main())
