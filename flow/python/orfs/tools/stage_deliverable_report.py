# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.tools import inventory, workflow_audit
from orfs.tools.tcl_bridge_audit import audit_bridges
from orfs.tools.tcl_python_ab_matrix import (
    build_matrix,
    discover_summary_specs,
    read_summary_list,
)
from orfs.tools.yosys_direct_branch_coverage import branch_coverage
from orfs.tools.yosys_direct_readiness import readiness_report


DEFAULT_CURATED_SUMMARIES = ""
DEFAULT_DIRECT_SUMMARY = ""


@dataclass(frozen=True)
class DeliverableGate:
    name: str
    passed: bool
    status: str
    details: list[str]


@dataclass(frozen=True)
class DeliverableReport:
    inventory: dict[str, Any]
    workflow_audit: list[dict[str, str]]
    tcl_bridge_audit: dict[str, Any]
    curated_ab_matrix: dict[str, Any]
    auto_discovered_ab_matrix: dict[str, Any]
    direct_pyosys_branch_coverage: dict[str, Any]
    direct_pyosys_readiness: dict[str, Any]
    gates: list[DeliverableGate]
    hard_pass: bool
    default_ready: bool


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build a one-command local deliverable report for the Python ORFS workflow: "
            "coverage inventory, Tcl bridge audit, Tcl/Python A/B evidence, and direct-pyosys readiness."
        )
    )
    parser.add_argument(
        "--curated-summary-list",
        default=DEFAULT_CURATED_SUMMARIES,
        help="Optional text manifest of formal Tcl-vs-Python A/B summaries.",
    )
    parser.add_argument(
        "--direct-summary-json",
        default=DEFAULT_DIRECT_SUMMARY,
        help="Optional JSON summary from yosys_direct_regression.py for direct-pyosys readiness.",
    )
    parser.add_argument(
        "--direct-outcome-expect",
        choices=("stable", "observable-ready", "default-ready", "no-regression", "fixed"),
        default="observable-ready",
        help="Readiness outcome expectation to apply to --direct-summary-json.",
    )
    parser.add_argument(
        "--allow-partial-direct-summary",
        action="store_true",
        help="Pass --allow-partial-summary semantics through to direct-pyosys readiness.",
    )
    parser.add_argument(
        "--skip-auto-discover",
        action="store_true",
        help="Skip broad historical Tcl/Python A/B auto-discovery inventory.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help=(
            "Return nonzero if hard evidence gates fail. Known direct-pyosys default-ready blockers "
            "are reported separately and do not fail strict mode unless the selected readiness gate fails."
        ),
    )
    parser.add_argument(
        "--require-default-ready",
        action="store_true",
        help=(
            "Also return nonzero if direct pyosys still has default-ready blockers. "
            "This is stricter than the phase-deliverable hard_pass gate."
        ),
    )
    args = parser.parse_args(argv)

    report = build_report(args)
    if args.json:
        print(json.dumps(asdict(report), indent=2, sort_keys=True))
    else:
        _print_report(report)
    if args.strict and not report.hard_pass:
        return 1
    if args.require_default_ready and not report.default_ready:
        return 1
    return 0


def build_report(args: argparse.Namespace) -> DeliverableReport:
    inv = inventory.summary()
    workflow_items = _workflow_items()
    bridge = audit_bridges()
    bridge_categories = _bridge_categories(bridge)
    curated = _matrix_from_summary_list(args.curated_summary_list)
    auto = _auto_discovered_matrix(skip=args.skip_auto_discover)
    branch = asdict(branch_coverage())
    readiness = _direct_readiness(args)

    gates = [
        _inventory_gate(inv),
        _workflow_gate(workflow_items),
        _bridge_gate(bridge),
        _curated_ab_gate(curated),
        _direct_branch_gate(branch),
        _direct_readiness_gate(readiness),
    ]
    default_ready = readiness.get("status") == "pass" and not readiness.get("blockers")
    return DeliverableReport(
        inventory=inv,
        workflow_audit=[asdict(item) for item in workflow_items],
        tcl_bridge_audit={
            "uses": len(bridge.uses),
            "unknown": bridge.unknown_count,
            "categories": bridge_categories,
        },
        curated_ab_matrix=curated,
        auto_discovered_ab_matrix=auto,
        direct_pyosys_branch_coverage=branch,
        direct_pyosys_readiness=readiness,
        gates=gates,
        hard_pass=all(gate.passed for gate in gates),
        default_ready=default_ready,
    )


def _workflow_items() -> list[workflow_audit.AuditItem]:
    return [
        workflow_audit._audit_yosys_python_orchestration(),
        workflow_audit._audit_sdc_tcl_compatibility(),
        workflow_audit._audit_config_wrappers(),
        workflow_audit._audit_platform_and_design_tcl_wrappers(),
        workflow_audit._audit_hooks(),
        workflow_audit._audit_gui_python_bridge(),
        workflow_audit._audit_tcl_bridges(),
        workflow_audit._audit_makefile_free_runner(),
        workflow_audit._audit_subprocess_hygiene(),
        workflow_audit._audit_target_coverage(),
    ]


def _matrix_from_summary_list(path_arg: str) -> dict[str, Any]:
    if not path_arg:
        return {"status": "skipped", "path": "", "rows": [], "total": 0}
    path = Path(path_arg)
    if not path.exists():
        return {"status": "missing", "path": str(path), "rows": [], "total": 0}
    matrix = build_matrix(read_summary_list(path))
    data = asdict(matrix)
    data["status"] = "pass"
    data["path"] = str(path)
    return data


def _auto_discovered_matrix(*, skip: bool) -> dict[str, Any]:
    if skip:
        return {"status": "skipped", "rows": [], "total": 0}
    specs = discover_summary_specs(REPO)
    if not specs:
        return {"status": "missing", "rows": [], "total": 0}
    matrix = build_matrix(specs)
    data = asdict(matrix)
    data["status"] = "inventory"
    return data


def _direct_readiness(args: argparse.Namespace) -> dict[str, Any]:
    if not args.direct_summary_json:
        return {
            "status": "skipped",
            "summary_json": "",
            "passed": True,
            "checks": [],
            "blockers": [],
        }
    summary_json = Path(args.direct_summary_json)
    if not summary_json.exists():
        return {
            "status": "missing",
            "summary_json": str(summary_json),
            "passed": False,
            "checks": [],
            "blockers": [
                {
                    "category": "direct-pyosys-evidence",
                    "name": str(summary_json),
                    "status": "missing",
                    "message": "direct-pyosys regression summary is missing",
                    "next_step": "Run or point to a full yosys_direct_regression.py summary before gating direct-pyosys readiness.",
                }
            ],
        }
    readiness_args = argparse.Namespace(
        summary_json=str(summary_json),
        outcome_expect=args.direct_outcome_expect,
        observable_select=[],
        observable_refresh_missing_evidence=True,
        allow_partial_summary=args.allow_partial_direct_summary,
        complex_risk_json=[],
        auto_complex_risk=True,
        complex_risk_policy="auto",
    )
    data = asdict(readiness_report(readiness_args))
    data["status"] = "pass" if data["passed"] else "fail"
    data["summary_json"] = str(summary_json)
    data["outcome_expect"] = args.direct_outcome_expect
    return data


def _inventory_gate(inv: dict[str, Any]) -> DeliverableGate:
    missing = []
    for key in (
        "missing_config_wrappers",
        "missing_flow_script_companions",
        "missing_platform_design_companions",
        "missing_yosys_tcl_wrappers",
        "non_direct_yosys_tcl_wrappers",
        "tcl_bridge_flow_script_companions",
        "tcl_bridge_platform_design_companions",
    ):
        missing.extend(f"{key}: {item}" for item in inv.get(key, []))
    return DeliverableGate(
        name="Python companion/direct inventory",
        passed=not missing,
        status="pass" if not missing else "fail",
        details=missing
        or [
            f"config.py {inv['config_wrapper_count']}/{inv['config_mk_count']}",
            f"flow/scripts companions {inv['flow_script_companion_count']}/{inv['flow_script_tcl_count']}",
            f"platform/design companions {inv['platform_design_companion_count']}/{inv['platform_design_tcl_count']}",
            f"Yosys direct-stage companions {inv['yosys_direct_stage_companion_count']}/{inv['referenced_yosys_tcl_count']}",
        ],
    )


def _workflow_gate(items: list[workflow_audit.AuditItem]) -> DeliverableGate:
    failed = [item for item in items if item.status == "fail"]
    return DeliverableGate(
        name="Python workflow audit",
        passed=not failed,
        status="pass" if not failed else "fail",
        details=[f"{item.requirement}: {item.evidence}" for item in failed]
        or [f"{len(items)} workflow audit checks passed"],
    )


def _bridge_gate(bridge) -> DeliverableGate:
    return DeliverableGate(
        name="Tcl bridge audit",
        passed=bridge.unknown_count == 0,
        status="pass" if bridge.unknown_count == 0 else "fail",
        details=[
            f"uses={len(bridge.uses)} unknown={bridge.unknown_count}",
            "categories=" + ", ".join(f"{name}={count}" for name, count in sorted(_bridge_categories(bridge).items())),
        ],
    )


def _curated_ab_gate(matrix: dict[str, Any]) -> DeliverableGate:
    if matrix.get("status") == "skipped":
        return DeliverableGate(
            name="Curated Tcl/Python A/B matrix",
            passed=True,
            status="skipped",
            details=["pass --curated-summary-list to gate local Tcl/Python A/B evidence"],
        )
    if matrix.get("status") == "missing":
        return DeliverableGate(
            name="Curated Tcl/Python A/B matrix",
            passed=False,
            status="missing",
            details=[f"missing {matrix.get('path', 'summary list')}"],
        )
    total = int(matrix.get("total", 0))
    unshared = int(matrix.get("unshared_error_count", 0))
    results = int(matrix.get("results_match", 0))
    reports = int(matrix.get("reports_match", 0))
    passed = total > 0 and unshared == 0 and results == total and reports == total
    return DeliverableGate(
        name="Curated Tcl/Python A/B matrix",
        passed=passed,
        status="pass" if passed else "fail",
        details=[
            f"cases={total}",
            f"pass_like={matrix.get('pass_like', 0)}/{total}",
            f"results_match={results}/{total}",
            f"reports_match={reports}/{total}",
            f"final_match={matrix.get('final_artifacts_match', 0)}/{total}",
            f"unshared_errors={unshared}",
        ],
    )


def _direct_readiness_gate(readiness: dict[str, Any]) -> DeliverableGate:
    if readiness.get("status") == "skipped":
        return DeliverableGate(
            name="Direct pyosys readiness",
            passed=True,
            status="skipped",
            details=["pass --direct-summary-json to gate direct-pyosys readiness evidence"],
        )
    blockers = readiness.get("blockers", [])
    details = [
        f"status={readiness.get('status', 'unknown')}",
        f"outcome_expect={readiness.get('outcome_expect', 'unknown')}",
        f"blockers={len(blockers)}",
    ]
    details.extend(
        f"{item.get('category')}: {item.get('name')} ({item.get('status')}): {item.get('message')}"
        + (f"; next={item.get('next_step')}" if item.get("next_step") else "")
        for item in blockers[:8]
    )
    return DeliverableGate(
        name="Direct pyosys readiness",
        passed=bool(readiness.get("passed", False)),
        status=str(readiness.get("status", "unknown")),
        details=details,
    )


def _direct_branch_gate(branch: dict[str, Any]) -> DeliverableGate:
    items = branch.get("items", [])
    ab_covered = sum(1 for item in items if item.get("regression_status") == "a/b-covered")
    direct_items = [item for item in items if item.get("source_status") == "direct"]
    boundary_items = [
        item
        for item in items
        if item.get("source_status") in {"python-stage", "tcl-compatible-fallback"}
        and item.get("regression_status") == "not-direct-a/b"
    ]
    failures = []
    failures.extend(f"unknown regression tag: {tag}" for tag in branch.get("unknown_regression_tags", []))
    failures.extend(f"missing source evidence: {name}" for name in branch.get("missing_source_evidence", []))
    failures.extend(
        f"direct item lacks A/B coverage: {name}"
        for name in branch.get("direct_source_without_regression", [])
    )
    return DeliverableGate(
        name="Direct pyosys branch coverage",
        passed=not failures,
        status="pass" if not failures else "fail",
        details=failures
        or [
            f"items={len(items)} direct={len(direct_items)} a_b_covered={ab_covered}",
            f"intentional_non_direct_boundaries={len(boundary_items)}",
        ],
    )


def _bridge_categories(bridge) -> dict[str, int]:
    categories: dict[str, int] = {}
    for use in bridge.uses:
        category = use.category or "unknown"
        categories[category] = categories.get(category, 0) + 1
    return categories


def _print_report(report: DeliverableReport) -> None:
    inv = report.inventory
    print("[orfs-stage-deliverable] Python ORFS local report")
    print(f"hard_pass={report.hard_pass} default_ready={report.default_ready}")
    print(
        "inventory: "
        f"config.py {inv['config_wrapper_count']}/{inv['config_mk_count']}, "
        f"flow/scripts {inv['flow_script_companion_count']}/{inv['flow_script_tcl_count']}, "
        f"platform/design {inv['platform_design_companion_count']}/{inv['platform_design_tcl_count']}, "
        f"Yosys direct {inv['yosys_direct_stage_companion_count']}/{inv['referenced_yosys_tcl_count']}"
    )
    curated = report.curated_ab_matrix
    print(
        "curated A/B: "
        f"cases={curated.get('total', 0)} "
        f"pass_like={curated.get('pass_like', 0)}/{curated.get('total', 0)} "
        f"results={curated.get('results_match', 0)}/{curated.get('total', 0)} "
        f"reports={curated.get('reports_match', 0)}/{curated.get('total', 0)} "
        f"unshared_errors={curated.get('unshared_error_count', 0)}"
    )
    auto = report.auto_discovered_ab_matrix
    print(
        "auto-discovered A/B: "
        f"status={auto.get('status')} cases={auto.get('total', 0)} "
        f"results={auto.get('results_match', 0)}/{auto.get('total', 0)} "
        f"reports={auto.get('reports_match', 0)}/{auto.get('total', 0)} "
        f"unshared_errors={auto.get('unshared_error_count', 0)}"
    )
    readiness = report.direct_pyosys_readiness
    branch = report.direct_pyosys_branch_coverage
    branch_items = branch.get("items", [])
    branch_ab = sum(1 for item in branch_items if item.get("regression_status") == "a/b-covered")
    branch_direct = sum(1 for item in branch_items if item.get("source_status") == "direct")
    branch_boundaries = sum(
        1
        for item in branch_items
        if item.get("source_status") in {"python-stage", "tcl-compatible-fallback"}
        and item.get("regression_status") == "not-direct-a/b"
    )
    print(
        "direct pyosys branch coverage: "
        f"items={len(branch_items)} direct={branch_direct} "
        f"a_b_covered={branch_ab} intentional_non_direct_boundaries={branch_boundaries}"
    )
    print(
        "direct pyosys: "
        f"status={readiness.get('status')} "
        f"expect={readiness.get('outcome_expect', 'unknown')} "
        f"blockers={len(readiness.get('blockers', []))}"
    )
    print("gates:")
    for gate in report.gates:
        print(f"  {gate.status.upper()} {gate.name}")
        for detail in gate.details[:5]:
            print(f"    {detail}")


if __name__ == "__main__":
    raise SystemExit(main())
