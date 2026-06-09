# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.config import load_flow_config
from orfs.tools.inventory import config_mks, referenced_yosys_tcl_files
from orfs.yosys_direct import direct_python_hook_for_script, direct_stage_for_script, direct_unavailable_reason
from orfs.yosys.direct_synth import (
    EXPANDED_SYNTH_INTENTIONALLY_UNSUPPORTED_OPTIONS,
    EXPANDED_SYNTH_SUPPORTED_OPTIONS,
)


@dataclass
class ScriptCoverage:
    path: str
    wrapper: str
    users: list[str]
    direct_stage: str
    status: str
    note: str


@dataclass
class ConfigCoverage:
    config: str
    platform: str
    design: str
    canonicalize_reason: str
    synth_default_reason: str
    synth_experimental_reason: str


@dataclass
class DirectModuleCoverage:
    path: str
    role: str
    evidence: str
    exists: bool


@dataclass
class ConfigKnobSummary:
    synth_args_configs: list[str]
    synth_operations_args_configs: list[str]
    synth_opt_hier_configs: list[str]
    verific_frontend_configs: list[str]
    canonicalize_tcl_configs: list[str]
    canonicalize_py_configs: list[str]
    unknown_canonicalize_tcl_configs: list[str]


@dataclass
class DirectSynthCapability:
    expanded_supported_options: list[str]
    expanded_intentionally_unsupported_options: list[str]
    native_strategy: str


@dataclass
class CoverageReport:
    scripts: list[ScriptCoverage]
    configs: list[ConfigCoverage]
    direct_modules: list[DirectModuleCoverage]
    knob_summary: ConfigKnobSummary
    direct_synth_capability: DirectSynthCapability


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report direct-pyosys coverage for ORFS-used Yosys Tcl scripts.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail if a referenced Yosys Tcl script has no Python wrapper.",
    )
    args = parser.parse_args(argv)

    configs = _config_coverage()
    report = CoverageReport(
        scripts=_script_coverage(),
        configs=configs,
        direct_modules=_direct_module_coverage(),
        knob_summary=_config_knob_summary(configs),
        direct_synth_capability=_direct_synth_capability(),
    )
    if args.json:
        print(json.dumps(asdict(report), indent=2, sort_keys=True))
    else:
        _print_report(report)

    if args.strict and (
        any(item.status == "missing-wrapper" for item in report.scripts)
        or any(item.status == "tcl-compatible-wrapper" for item in report.scripts)
        or any(not item.exists for item in report.direct_modules)
    ):
        return 1
    return 0


def _script_coverage() -> list[ScriptCoverage]:
    rows: list[ScriptCoverage] = []
    for path, ref in sorted(referenced_yosys_tcl_files().items(), key=lambda item: str(item[0])):
        direct_stage = direct_stage_for_script(path) or ""
        wrapper = path.with_suffix(".py")
        note = ""
        if not wrapper.exists():
            status = "missing-wrapper"
        elif direct_stage:
            status = "direct-stage"
            note = f"standalone direct pyosys stage: {direct_stage}"
        elif _direct_covered_helper(path):
            status = "direct-covered-helper"
            note = _direct_covered_helper_note(path)
        else:
            status = "tcl-compatible-wrapper"
            note = "no direct implementation or direct coverage classification"
        rows.append(
            ScriptCoverage(
                path=_rel(path),
                wrapper=_rel(wrapper),
                users=sorted(ref.users),
                direct_stage=direct_stage,
                status=status,
                note=note,
            )
        )
    return rows


def _direct_covered_helper(path: Path) -> bool:
    return False


def _direct_covered_helper_note(path: Path) -> str:
    if path.name == "synth_preamble.tcl":
        return (
            "Tcl helper/proc file; ORFS-used behavior is internalized in direct "
            "canonicalize/synth, the cached-netlist Python shortcut, or explicit fallback"
        )
    if path.name == "util.tcl":
        return (
            "shared Tcl proc library; ORFS-used env/log helper behavior is represented "
            "by direct runtime helpers and source-level synth audit evidence"
        )
    return "direct-covered helper"


def _config_coverage() -> list[ConfigCoverage]:
    rows: list[ConfigCoverage] = []
    for config_mk in config_mks():
        rel_config = str(config_mk.relative_to(FLOW))
        config = load_flow_config(rel_config)
        experimental = load_flow_config(
            rel_config,
            overrides={"ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1"},
        )
        rows.append(
            ConfigCoverage(
                config=_rel(config_mk),
                platform=config.get("PLATFORM"),
                design=config.get("DESIGN_NAME"),
                canonicalize_reason=direct_unavailable_reason(config, "canonicalize"),
                synth_default_reason=direct_unavailable_reason(config, "synth"),
                synth_experimental_reason=direct_unavailable_reason(experimental, "synth"),
            )
        )
    return rows


def _config_knob_summary(configs: list[ConfigCoverage]) -> ConfigKnobSummary:
    synth_args: list[str] = []
    synth_operations_args: list[str] = []
    synth_opt_hier: list[str] = []
    verific_frontend: list[str] = []
    canonicalize_tcl: list[str] = []
    canonicalize_py: list[str] = []
    unknown_canonicalize_tcl: list[str] = []
    for item in configs:
        rel_config = str(Path(item.config).relative_to("flow"))
        config = load_flow_config(rel_config)
        if config.get("SYNTH_ARGS").strip():
            synth_args.append(item.config)
        if config.get("SYNTH_OPERATIONS_ARGS").strip():
            synth_operations_args.append(item.config)
        if config.get("SYNTH_OPT_HIER").strip():
            synth_opt_hier.append(item.config)
        if config.get("SYNTH_HDL_FRONTEND").strip() == "verific":
            verific_frontend.append(item.config)
        if config.get("SYNTH_CANONICALIZE_TCL").strip():
            canonicalize_tcl.append(item.config)
            hook = config.get("SYNTH_CANONICALIZE_TCL")
            if direct_stage_for_script(hook) is None and direct_python_hook_for_script(hook) is None:
                unknown_canonicalize_tcl.append(item.config)
        if config.get("SYNTH_CANONICALIZE_PY").strip():
            canonicalize_py.append(item.config)
    return ConfigKnobSummary(
        synth_args_configs=synth_args,
        synth_operations_args_configs=synth_operations_args,
        synth_opt_hier_configs=synth_opt_hier,
        verific_frontend_configs=verific_frontend,
        canonicalize_tcl_configs=canonicalize_tcl,
        canonicalize_py_configs=canonicalize_py,
        unknown_canonicalize_tcl_configs=unknown_canonicalize_tcl,
    )


def _direct_module_coverage() -> list[DirectModuleCoverage]:
    modules = [
        (
            PYTHON_DIR / "orfs" / "yosys_direct.py",
            "compatibility facade and selected-stage direct pass implementation",
            "imported by pyosys_direct_runner.py and smoke_test.py",
        ),
        (
            PYTHON_DIR / "orfs" / "pyosys_direct_runner.py",
            "per-stage direct pyosys subprocess entry",
            "runs orfs.yosys_direct.run_stage without Tcl",
        ),
        (
            PYTHON_DIR / "orfs" / "yosys" / "direct_common.py",
            "shared direct-pyosys exception type",
            "facade identity checked by smoke_test.py",
        ),
        (
            PYTHON_DIR / "orfs" / "yosys" / "direct_policy.py",
            "direct stage selection and fallback reasons",
            "covered by yosys_direct_coverage.py --strict and smoke_test.py",
        ),
        (
            PYTHON_DIR / "orfs" / "yosys" / "direct_runtime.py",
            "direct pyosys command/env/log runtime",
            "behavior-checked by smoke_test.py direct pyosys runtime",
        ),
        (
            PYTHON_DIR / "orfs" / "yosys" / "direct_synth.py",
            "parser for ORFS-used synth -run options",
            "option and error parsing checked by smoke_test.py",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_ab_compare.py",
            "direct/Tcl-compatible pyosys A/B harness",
            "used for known-same and known-different regression probes",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_direct_regression.py",
            "curated direct-pyosys regression matrix",
            "lists expected-same and expected-different scenarios",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_direct_outcome.py",
            "no-run classifier for existing direct-pyosys regression outputs",
            "flags fixed/equivalent, unchanged known blockers, and new expected-different shapes",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_direct_observable_gate.py",
            "no-run observable-equivalence gate for byte-different direct-pyosys scenarios",
            "checks top-output equivalence plus same-shape known-commutative/value-multiset residuals",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_final_equiv_check.py",
            "final mapped-netlist equivalence checker for byte-different direct/Tcl-compatible outputs",
            "used by yosys_direct_regression.py to report top-output equivalence evidence",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_verilog_netlist_compare.py",
            "offline final mapped-Verilog structural comparison",
            "summarizes module/cell shape, instance order, port drift, signal contexts, and local signal components with neighborhoods/permutation alignment without rerunning Yosys",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_direct_complex_risk.py",
            "no-run complex direct-synth risk classifier",
            "classifies mapped-netlist structural comparison and optional final-equivalence evidence for complex direct-pyosys probes",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_direct_synth_audit.py",
            "source-level audit of synth Tcl behavior covered by direct pyosys",
            "strict mode checks direct/fallback/Python-stage evidence for key synth.tcl sections",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_direct_branch_coverage.py",
            "combined source-audit and A/B-regression branch coverage report",
            "maps synth audit items to regression scenario coverage tags",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_direct_tcl_mapping.py",
            "detailed synth Tcl line-range to direct-pyosys implementation map",
            "strict mode and smoke_test.py check mapped Python anchors and evidence text",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_direct_readiness.py",
            "unified no-run readiness gate for direct-pyosys coverage, source audits, mappings, outcomes, observable residuals, and complex-risk evidence",
            "aggregates strict checks, optional existing-regression JSON, and optional complex-risk JSON evidence without rerunning Yosys",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_techmap_source_audit.py",
            "source audit for Yosys techmap IdString/order sensitivity",
            "strict mode and smoke_test.py check the source-level root-cause evidence",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_blif_compare.py",
            "BLIF shape/order comparison for ABC input root-cause work",
            "smoke_test.py checks order/name-only BLIF classification",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "yosys_xtrace_state_compare.py",
            "xtrace state comparison for live IdString/order root-cause work",
            "smoke_test.py checks anchor, watch-name, and rank-delta behavior",
        ),
        (
            PYTHON_DIR / "orfs" / "tools" / "smoke_test.py",
            "local light behavior tests for Python ORFS/Yosys migration",
            "covers direct runtime, policy, mock memories, cached netlist, synth audit/branch coverage, and tools",
        ),
    ]
    return [
        DirectModuleCoverage(path=_rel(path), role=role, evidence=evidence, exists=path.exists())
        for path, role, evidence in modules
    ]


def _direct_synth_capability() -> DirectSynthCapability:
    return DirectSynthCapability(
        expanded_supported_options=list(EXPANDED_SYNTH_SUPPORTED_OPTIONS),
        expanded_intentionally_unsupported_options=list(EXPANDED_SYNTH_INTENTIONALLY_UNSUPPORTED_OPTIONS),
        native_strategy="diagnostic pass-through for uncommon Yosys synth arguments",
    )


def _print_report(report: CoverageReport) -> None:
    script_counts = Counter(item.status for item in report.scripts)
    canonicalize_reasons = Counter(_reason_key(item.canonicalize_reason) for item in report.configs)
    synth_default_reasons = Counter(_reason_key(item.synth_default_reason) for item in report.configs)
    synth_experimental_reasons = Counter(_reason_key(item.synth_experimental_reason) for item in report.configs)

    print(f"referenced Yosys Tcl scripts: {len(report.scripts)}")
    for status, count in sorted(script_counts.items()):
        print(f"  {status}: {count}")
    print(f"config.mk files: {len(report.configs)}")
    print("canonicalize direct availability:")
    _print_counter(canonicalize_reasons)
    print("synth direct availability, default policy:")
    _print_counter(synth_default_reasons)
    print("synth direct availability, with ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH=1:")
    _print_counter(synth_experimental_reasons)
    print("config direct-synth knob scan:")
    print(f"  SYNTH_ARGS configs: {len(report.knob_summary.synth_args_configs)}")
    print(f"  SYNTH_OPERATIONS_ARGS configs: {len(report.knob_summary.synth_operations_args_configs)}")
    print(f"  SYNTH_OPT_HIER configs: {len(report.knob_summary.synth_opt_hier_configs)}")
    print(f"  verific frontend configs: {len(report.knob_summary.verific_frontend_configs)}")
    print(f"  SYNTH_CANONICALIZE_TCL configs: {len(report.knob_summary.canonicalize_tcl_configs)}")
    print(f"  unknown SYNTH_CANONICALIZE_TCL configs: {len(report.knob_summary.unknown_canonicalize_tcl_configs)}")
    print("direct synth capability:")
    print(f"  expanded supported options: {' '.join(report.direct_synth_capability.expanded_supported_options)}")
    print(
        "  expanded intentionally unsupported options: "
        f"{' '.join(report.direct_synth_capability.expanded_intentionally_unsupported_options)}"
    )
    print(f"  native strategy: {report.direct_synth_capability.native_strategy}")

    helper_only = [item for item in report.scripts if item.status == "direct-covered-helper"]
    if helper_only:
        print("Yosys direct-covered helper Tcl files:")
        for item in helper_only:
            print(f"  {item.path}")
            print(f"    note: {item.note}")

    wrapper_only = [item for item in report.scripts if item.status == "tcl-compatible-wrapper"]
    if wrapper_only:
        print("Yosys Tcl-compatible wrapper-only scripts:")
        for item in wrapper_only:
            print(f"  {item.path}")

    print("Direct pyosys implementation modules:")
    for item in report.direct_modules:
        status = "present" if item.exists else "missing"
        print(f"  {status}: {item.path}")
        print(f"    role: {item.role}")
        print(f"    evidence: {item.evidence}")


def _print_counter(counter: Counter[str]) -> None:
    for reason, count in sorted(counter.items(), key=lambda item: (item[0] != "direct", item[0])):
        print(f"  {reason}: {count}")


def _reason_key(reason: str) -> str:
    return "direct" if not reason else reason


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO))
    except ValueError:
        return str(path)


if __name__ == "__main__":
    raise SystemExit(main())
