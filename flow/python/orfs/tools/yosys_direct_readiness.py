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

from orfs.tools import yosys_direct_observable_gate
from orfs.tools.yosys_direct_branch_coverage import branch_coverage
from orfs.tools.yosys_direct_coverage import (
    _config_coverage,
    _config_knob_summary,
    _direct_module_coverage,
    _direct_synth_capability,
    _script_coverage,
)
from orfs.tools.yosys_direct_outcome import (
    _default_ready_outcome_ok,
    _expectation_ok,
    _load_summary_json,
    classify_result,
)
from orfs.tools.yosys_direct_regression import SCENARIOS
from orfs.tools.yosys_direct_synth_audit import audit_synth_coverage, missing_evidence_items
from orfs.tools.yosys_direct_tcl_mapping import MAPPINGS, missing_mapping_evidence


@dataclass(frozen=True)
class ReadinessCheck:
    name: str
    passed: bool
    status: str
    details: list[str]


@dataclass(frozen=True)
class ReadinessBlocker:
    category: str
    name: str
    status: str
    message: str
    next_step: str


@dataclass(frozen=True)
class ReadinessReport:
    passed: bool
    checks: list[ReadinessCheck]
    blockers: list[ReadinessBlocker]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run the no-Yosys source/evidence readiness gate for direct pyosys, "
            "optionally including existing regression JSON outcomes."
        )
    )
    parser.add_argument(
        "--summary-json",
        help="Optional JSON produced by yosys_direct_regression.py --json for outcome and observable gates.",
    )
    parser.add_argument(
        "--outcome-expect",
        choices=("any", "stable", "observable-ready", "default-ready", "no-regression", "fixed"),
        default="stable",
        help="Expectation to apply when --summary-json is provided.",
    )
    parser.add_argument(
        "--observable-select",
        action="append",
        default=[],
        help=(
            "Byte-different scenario to check with the observable gate when --summary-json is provided. "
            "Defaults to asap7-mock-cpu-mock-mem. May repeat."
        ),
    )
    parser.add_argument(
        "--observable-refresh-missing-evidence",
        action="store_true",
        help=(
            "If selected observable evidence is stale, recompute it from the existing work_home. "
            "This still does not rerun Yosys."
        ),
    )
    parser.add_argument(
        "--allow-partial-summary",
        action="store_true",
        help=(
            "Allow --summary-json to contain only a subset of the curated regression matrix. "
            "By default readiness requires all scenarios."
        ),
    )
    parser.add_argument(
        "--complex-risk-json",
        action="append",
        default=[],
        help=(
            "Optional JSON produced by yosys_direct_complex_risk.py. May repeat. "
            "By default these complex-design probes are reported without changing the stable readiness result."
        ),
    )
    parser.add_argument(
        "--auto-complex-risk",
        action="store_true",
        help="Also include local orfs_pyosys_ab_*/complex_risk.json evidence files when present.",
    )
    parser.add_argument(
        "--complex-risk-policy",
        choices=("auto", "report", "no-risk"),
        default="auto",
        help=(
            "With report, complex-risk evidence is informational; with no-risk, any risk=True fails. "
            "auto uses report for stable/observable gates and no-risk for default-ready/fixed gates."
        ),
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args(argv)

    report = readiness_report(args)
    if args.json:
        print(json.dumps(asdict(report), indent=2, sort_keys=True))
    else:
        _print_report(report)
    return 0 if report.passed else 1


def readiness_report(args: argparse.Namespace) -> ReadinessReport:
    blockers: list[ReadinessBlocker] = []
    checks = [
        _coverage_check(),
        _synth_audit_check(),
        _branch_coverage_check(),
        _tcl_mapping_check(),
    ]
    if args.summary_json:
        summary_items = _load_summary_json(Path(args.summary_json))
        blockers.extend(_default_ready_blockers(summary_items))
        checks.append(
            _outcome_check(
                summary_items,
                args.outcome_expect,
                allow_partial_summary=args.allow_partial_summary,
            )
        )
        checks.append(
            _observable_check(
                summary_items,
                selected=args.observable_select or [yosys_direct_observable_gate.DEFAULT_SCENARIO],
                refresh_missing_evidence=args.observable_refresh_missing_evidence,
                summary_json=Path(args.summary_json),
            )
        )
    else:
        checks.append(
            ReadinessCheck(
                name="existing regression outcome",
                passed=True,
                status="skipped",
                details=["pass --summary-json to gate existing direct/Tcl-compatible pyosys A/B results"],
            )
        )
        checks.append(
            ReadinessCheck(
                name="observable byte-different gate",
                passed=True,
                status="skipped",
                details=["pass --summary-json to check the known byte-different mock-memory residual"],
            )
        )
    complex_risk_paths = _complex_risk_paths(args)
    checks.append(
        _complex_risk_check(
            complex_risk_paths,
            policy=_effective_complex_risk_policy(args),
        )
    )
    blockers.extend(_complex_risk_blockers(complex_risk_paths))

    return ReadinessReport(passed=all(item.passed for item in checks), checks=checks, blockers=blockers)


def _coverage_check() -> ReadinessCheck:
    scripts = _script_coverage()
    configs = _config_coverage()
    knobs = _config_knob_summary(configs)
    modules = _direct_module_coverage()
    bad_scripts = [item for item in scripts if item.status in {"missing-wrapper", "tcl-compatible-wrapper"}]
    missing_modules = [item for item in modules if not item.exists]
    direct_stage_count = sum(1 for item in scripts if item.status == "direct-stage")
    helper_count = sum(1 for item in scripts if item.status == "direct-covered-helper")
    cached_count = sum(1 for item in configs if "SYNTH_NETLIST_FILES" in item.synth_experimental_reason)
    details = [
        f"referenced_yosys_tcl={len(scripts)} direct_stage={direct_stage_count} direct_covered_helper={helper_count}",
        f"config_mk={len(configs)} cached_netlist_shortcuts={cached_count}",
        f"direct_validation_modules={len(modules)}",
        (
            "expanded_synth_supported_options="
            + " ".join(_direct_synth_capability().expanded_supported_options)
        ),
        (
            "expanded_synth_intentionally_unsupported_options="
            + " ".join(_direct_synth_capability().expanded_intentionally_unsupported_options)
        ),
        (
            "config_knobs="
            f"SYNTH_ARGS={len(knobs.synth_args_configs)}, "
            f"SYNTH_OPERATIONS_ARGS={len(knobs.synth_operations_args_configs)}, "
            f"SYNTH_OPT_HIER={len(knobs.synth_opt_hier_configs)}, "
            f"verific={len(knobs.verific_frontend_configs)}, "
            f"SYNTH_CANONICALIZE_TCL={len(knobs.canonicalize_tcl_configs)}, "
            f"unknown_hooks={len(knobs.unknown_canonicalize_tcl_configs)}"
        ),
    ]
    details.extend(f"script not direct-ready: {item.path} ({item.status})" for item in bad_scripts)
    details.extend(f"missing module: {item.path}" for item in missing_modules)
    details.extend(f"unknown canonicalize Tcl hook config: {item}" for item in knobs.unknown_canonicalize_tcl_configs)
    passed = not bad_scripts and not missing_modules and not knobs.unknown_canonicalize_tcl_configs
    return ReadinessCheck(
        name="direct pyosys coverage",
        passed=passed,
        status="pass" if passed else "fail",
        details=details,
    )


def _synth_audit_check() -> ReadinessCheck:
    report = audit_synth_coverage()
    missing = missing_evidence_items(report)
    details = [f"synth_audit_items={len(report.items)}"]
    details.extend(
        f"missing evidence: {item.name} Tcl={item.tcl_missing} Python={item.python_missing}" for item in missing
    )
    passed = not missing
    return ReadinessCheck(
        name="synth Tcl source audit",
        passed=passed,
        status="pass" if passed else "fail",
        details=details,
    )


def _branch_coverage_check() -> ReadinessCheck:
    report = branch_coverage()
    ab_covered = sum(1 for item in report.items if item.regression_status == "a/b-covered")
    details = [f"branch_items={len(report.items)} a_b_covered={ab_covered}"]
    details.extend(f"unknown regression tag: {tag}" for tag in report.unknown_regression_tags)
    details.extend(f"missing source evidence: {name}" for name in report.missing_source_evidence)
    details.extend(f"direct item lacks A/B coverage: {name}" for name in report.direct_source_without_regression)
    passed = (
        not report.unknown_regression_tags
        and not report.missing_source_evidence
        and not report.direct_source_without_regression
    )
    return ReadinessCheck(
        name="synth branch coverage",
        passed=passed,
        status="pass" if passed else "fail",
        details=details,
    )


def _tcl_mapping_check() -> ReadinessCheck:
    missing = missing_mapping_evidence()
    details = [f"tcl_to_python_mappings={len(MAPPINGS)}"]
    details.extend(missing)
    passed = not missing
    return ReadinessCheck(
        name="synth Tcl-to-Python mapping",
        passed=passed,
        status="pass" if passed else "fail",
        details=details,
    )


def _outcome_check(
    summary_items: list[dict[str, Any]],
    expectation: str,
    *,
    allow_partial_summary: bool = False,
) -> ReadinessCheck:
    outcomes = [classify_result(item) for item in summary_items]
    present = {item.name for item in outcomes}
    expected = set(SCENARIOS)
    missing = sorted(expected - present)
    extra = sorted(present - expected)
    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome.outcome] = counts.get(outcome.outcome, 0) + 1
    details = [
        f"summary_items={len(outcomes)} expectation={expectation}",
        f"curated_scenarios={len(expected)} allow_partial={allow_partial_summary}",
        "outcomes=" + ", ".join(f"{name}={count}" for name, count in sorted(counts.items())),
    ]
    details.extend(f"missing scenario: {name}" for name in missing)
    details.extend(f"unknown scenario in summary: {name}" for name in extra)
    details.extend(f"{item.name}: {item.outcome}; {item.message}" for item in outcomes if item.outcome == "regression")
    if expectation == "fixed":
        details.extend(
            f"not fixed: {item.name}: {item.outcome}; {item.message}"
            for item in outcomes
            if not item.equivalent
        )
    if expectation == "default-ready":
        details.extend(
            f"default-ready blocker: {item.name}: {item.outcome}; {item.message}"
            for item in outcomes
            if not _default_ready_outcome_ok(item)
        )
    if expectation == "observable-ready":
        details.append("observable-ready also requires the observable byte-different gate below to pass")
    complete = not missing and not extra
    passed = _expectation_ok(outcomes, expectation) and not extra and (allow_partial_summary or complete)
    return ReadinessCheck(
        name="existing regression outcome",
        passed=passed,
        status="pass" if passed else "fail",
        details=details,
    )


def _default_ready_blockers(summary_items: list[dict[str, Any]]) -> list[ReadinessBlocker]:
    blockers = []
    for outcome in [classify_result(item) for item in summary_items]:
        if _default_ready_outcome_ok(outcome):
            continue
        blockers.append(
            ReadinessBlocker(
                category="direct-pyosys-default-ready",
                name=outcome.name,
                status=outcome.outcome,
                message=_short_message(outcome.message),
                next_step=_default_ready_next_step(outcome.name, outcome.outcome),
            )
        )
    return blockers


def _default_ready_next_step(name: str, status: str) -> str:
    if name == "asap7-mock-cpu-mock-mem":
        return (
            "Resolve or formally waive the final mapped-Verilog byte difference. "
            "Current evidence proves top-output equivalence but not byte identity."
        )
    return (
        "Rerun or extend the direct/Tcl-compatible regression evidence until this scenario is "
        f"default-ready instead of {status}."
    )


def _observable_check(
    summary_items: list[dict[str, Any]],
    *,
    selected: list[str],
    refresh_missing_evidence: bool,
    summary_json: Path,
) -> ReadinessCheck:
    selected_set = set(selected)
    results = []
    fallback_work_home = _summary_fallback_work_home(summary_json)
    for item in summary_items:
        if str(item.get("name", "")) not in selected_set:
            continue
        result = yosys_direct_observable_gate.check_observable_result(item)
        if (
            not result.passed
            and refresh_missing_evidence
            and any("missing signal_component_alignment_summary" in reason for reason in result.reasons)
        ):
            refreshed = yosys_direct_observable_gate._refresh_result_from_existing_work_home(item, fallback_work_home)
            if refreshed is not None:
                result = yosys_direct_observable_gate.check_observable_result(refreshed, refreshed_from_work_home=True)
        results.append(result)

    missing = sorted(selected_set - {item.name for item in results})
    details = [f"selected={','.join(sorted(selected_set))}"]
    details.extend(f"missing selected scenario in summary: {name}" for name in missing)
    for item in results:
        details.append(
            f"{item.name}: {item.status} observable={item.observable_output_equivalence} "
            f"unproven_outputs={item.unproven_outputs} refreshed={item.refreshed_from_work_home}"
        )
        details.extend(f"{item.name} reason: {reason}" for reason in item.reasons)
    passed = not missing and bool(results) and all(item.passed for item in results)
    return ReadinessCheck(
        name="observable byte-different gate",
        passed=passed,
        status="pass" if passed else "fail",
        details=details,
    )


def _summary_fallback_work_home(summary_json: Path) -> Path:
    """Best-effort base work_home for old summaries that lack per-item work_home."""
    stem = summary_json.name
    for suffix in (".summary.json", ".json"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    candidate = summary_json.with_name(stem)
    if candidate.exists():
        return candidate
    return summary_json.parent


def _complex_risk_paths(args: argparse.Namespace) -> list[Path]:
    paths = [Path(path) for path in getattr(args, "complex_risk_json", [])]
    if getattr(args, "auto_complex_risk", False):
        seen = {path.resolve() for path in paths if path.exists()}
        for path in _auto_complex_risk_paths():
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            paths.append(path)
    return paths


def _auto_complex_risk_paths(root: Path = REPO) -> list[Path]:
    return sorted(root.glob("orfs_pyosys_ab_*/complex_risk.json"))


def _effective_complex_risk_policy(args: argparse.Namespace) -> str:
    policy = getattr(args, "complex_risk_policy", "auto")
    if policy != "auto":
        return policy
    expectation = getattr(args, "outcome_expect", "stable")
    if expectation in {"default-ready", "fixed"}:
        return "no-risk"
    return "report"


def _complex_risk_check(paths: list[Path], *, policy: str) -> ReadinessCheck:
    if not paths:
        return ReadinessCheck(
            name="complex direct-synth risk evidence",
            passed=True,
            status="skipped",
            details=["pass --complex-risk-json to report complex direct-pyosys mapped-netlist risk probes"],
        )

    details = [f"policy={policy} evidence={len(paths)}"]
    risky = 0
    missing = 0
    malformed = 0
    for path in paths:
        if not path.exists():
            missing += 1
            details.append(f"missing complex-risk evidence: {path}")
            continue
        try:
            item = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            malformed += 1
            details.append(f"malformed complex-risk evidence: {path}: {exc}")
            continue
        name = str(item.get("name") or path.parent.name or path.name)
        status = str(item.get("status", "unknown"))
        risk = bool(item.get("risk", False))
        changed = int(item.get("changed_connections", 0) or 0)
        left_instances = int(item.get("left_instances", 0) or 0)
        right_instances = int(item.get("right_instances", 0) or 0)
        if risk:
            risky += 1
        details.append(
            f"{name}: {status} risk={risk} instances={left_instances}/{right_instances} "
            f"changed_connections={changed}"
        )
        for reason in item.get("reasons", [])[:3]:
            details.append(f"{name} reason: {reason}")

    passed = missing == 0 and malformed == 0 and (policy == "report" or risky == 0)
    status = "pass" if passed else "fail"
    if policy == "report" and risky and not missing and not malformed:
        status = "reported-risk"
    return ReadinessCheck(
        name="complex direct-synth risk evidence",
        passed=passed,
        status=status,
        details=details,
    )


def _complex_risk_blockers(paths: list[Path]) -> list[ReadinessBlocker]:
    blockers = []
    for path in paths:
        if not path.exists():
            blockers.append(
                ReadinessBlocker(
                    category="complex-risk-evidence",
                    name=str(path),
                    status="missing",
                    message="complex-risk evidence file is missing",
                    next_step="Regenerate this complex-risk JSON or remove the stale reference from the readiness inputs.",
                )
            )
            continue
        try:
            item = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            blockers.append(
                ReadinessBlocker(
                    category="complex-risk-evidence",
                    name=str(path),
                    status="malformed",
                    message=str(exc),
                    next_step="Regenerate this complex-risk JSON; malformed evidence cannot support default-ready gating.",
                )
            )
            continue
        if not bool(item.get("risk", False)):
            continue
        reasons = list(item.get("reasons", []))
        message = "; ".join(str(reason) for reason in reasons[:3]) or "complex direct-synth risk=True"
        blockers.append(
            ReadinessBlocker(
                category="complex-direct-synth-risk",
                name=str(item.get("name") or path.parent.name or path.name),
                status=str(item.get("status", "unknown")),
                message=_short_message(message),
                next_step=_complex_risk_next_step(item),
            )
        )
    return blockers


def _complex_risk_next_step(item: dict[str, Any]) -> str:
    status = str(item.get("status", "unknown"))
    name = str(item.get("name", "complex direct-synth probe"))
    if status == "equivalence-timeout":
        return (
            f"Reduce or rerun final equivalence for {name}, or add stronger observable-equivalence evidence "
            "before treating this direct-synth branch as default-ready."
        )
    if status == "structural-different":
        return (
            f"Investigate mapped-netlist structural drift for {name}; byte identity or a proven safe "
            "normalization/waiver is required before default-ready."
        )
    return (
        f"Resolve the complex direct-synth risk status {status} for {name} before default-ready gating."
    )


def _short_message(message: str, *, limit: int = 320) -> str:
    text = " ".join(str(message).split())
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _print_report(report: ReadinessReport) -> None:
    print("[orfs-yosys-direct-readiness] summary")
    print(f"overall: {'PASS' if report.passed else 'FAIL'}")
    if report.blockers:
        print("blockers:")
        for blocker in report.blockers:
            print(f"  {blocker.category}: {blocker.name}: {blocker.status}; {blocker.message}")
            print(f"    next: {blocker.next_step}")
    for check in report.checks:
        status = "PASS" if check.passed else "FAIL"
        print(f"  {status} {check.name}: {check.status}")
        for detail in check.details:
            print(f"    {detail}")


if __name__ == "__main__":
    raise SystemExit(main())
