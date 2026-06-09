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

from orfs.tools import yosys_direct_regression
from orfs.tools.yosys_direct_outcome import _load_summary_json, _scenario_work_home


DEFAULT_SCENARIO = "asap7-mock-cpu-mock-mem"


@dataclass(frozen=True)
class ObservableGateResult:
    name: str
    passed: bool
    status: str
    reasons: list[str]
    direct_yosys_sha256: str
    tcl_compatible_yosys_sha256: str
    direct_area: str
    tcl_compatible_area: str
    observable_output_equivalence: bool
    full_equivalence: bool
    unproven_outputs: int | None
    unproven_internal: int | None
    same_shape: bool
    same_type_order_by_module: bool
    same_port_connections_by_order: bool
    alignment_summary: dict[str, Any]
    refreshed_from_work_home: bool = False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Gate byte-different direct-pyosys scenarios on observable equivalence and "
            "known commutative/value-multiset final-Verilog residuals."
        )
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--summary-json", help="JSON produced by yosys_direct_regression.py --json.")
    source.add_argument(
        "--scenario",
        choices=sorted(yosys_direct_regression.SCENARIOS),
        help="Scenario to summarize from an existing work directory.",
    )
    parser.add_argument(
        "--work-home",
        default="orfs_py_yosys_direct_regression",
        help="Regression work_home base or a single scenario work_home when --scenario is used.",
    )
    parser.add_argument(
        "--select",
        action="append",
        default=[],
        help=f"Scenario name to check from --summary-json. Defaults to {DEFAULT_SCENARIO}. May repeat.",
    )
    parser.add_argument(
        "--refresh-missing-evidence",
        action="store_true",
        help=(
            "When --summary-json contains stale or incomplete final-shape evidence, "
            "recompute the selected scenario summary from its existing work_home without rerunning Yosys."
        ),
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args(argv)

    results = _load_results(args)
    if args.json:
        print(json.dumps([asdict(item) for item in results], indent=2, sort_keys=True))
    else:
        _print_results(results)
    return 0 if results and all(item.passed for item in results) else 1


def _load_results(args: argparse.Namespace) -> list[ObservableGateResult]:
    if args.summary_json:
        selected = set(args.select or [DEFAULT_SCENARIO])
        results = []
        for item in _load_summary_json(Path(args.summary_json)):
            if str(item.get("name", "")) not in selected:
                continue
            results.append(_check_with_optional_refresh(item, args))
        return results

    scenario = yosys_direct_regression.SCENARIOS[args.scenario]
    work_home = _scenario_work_home(Path(args.work_home), scenario.name)
    summary = yosys_direct_regression._summarize_scenario(scenario, str(work_home))
    passed = yosys_direct_regression.yosys_ab_compare._expectation_ok(summary, scenario.expect)
    result = yosys_direct_regression._result_from_summary(
        scenario,
        str(work_home),
        summary,
        passed=passed,
    )
    return [check_observable_result(asdict(result))]


def _check_with_optional_refresh(result: dict[str, Any], args: argparse.Namespace) -> ObservableGateResult:
    checked = check_observable_result(result)
    if checked.passed or not args.refresh_missing_evidence:
        return checked
    if not any("missing signal_component_alignment_summary" in reason for reason in checked.reasons):
        return checked
    refreshed = _refresh_result_from_existing_work_home(result, Path(args.work_home))
    if refreshed is None:
        return checked
    return check_observable_result(refreshed, refreshed_from_work_home=True)


def _refresh_result_from_existing_work_home(
    result: dict[str, Any],
    fallback_work_home: Path,
) -> dict[str, Any] | None:
    name = str(result.get("name", ""))
    scenario = yosys_direct_regression.SCENARIOS.get(name)
    if scenario is None:
        return None
    result_work_home = str(result.get("work_home", "")).strip()
    work_home = Path(result_work_home) if result_work_home else _scenario_work_home(fallback_work_home, name)
    summary = yosys_direct_regression._summarize_scenario(scenario, str(work_home))
    passed = yosys_direct_regression.yosys_ab_compare._expectation_ok(summary, scenario.expect)
    refreshed = yosys_direct_regression._result_from_summary(
        scenario,
        str(work_home),
        summary,
        passed=passed,
    )
    return asdict(refreshed)


def check_observable_result(
    result: dict[str, Any],
    *,
    refreshed_from_work_home: bool = False,
) -> ObservableGateResult:
    name = str(result.get("name", ""))
    direct_sha, tcl_sha = _artifact_sha_pair(result, "1_2_yosys.v")
    final_equivalence = result.get("final_equivalence")
    final_shape = result.get("final_verilog_shape")
    alignment_summary = {}
    if isinstance(final_shape, dict) and isinstance(final_shape.get("signal_component_alignment_summary"), dict):
        alignment_summary = dict(final_shape["signal_component_alignment_summary"])

    reasons: list[str] = []
    equivalent = bool(result.get("equivalent"))
    if equivalent:
        reasons.append("direct and Tcl-compatible artifacts are already byte-identical; observable gate is unnecessary")
    if not direct_sha or not tcl_sha:
        reasons.append("missing 1_2_yosys.v SHA256 artifact pair")
    elif direct_sha == tcl_sha:
        reasons.append("1_2_yosys.v SHA256 pair is byte-identical; no byte-different residual to gate")

    observable = _bool_field(final_equivalence, "observable_output_equivalence")
    full = _bool_field(final_equivalence, "full_equivalence")
    unproven_outputs = _int_field(final_equivalence, "unproven_outputs")
    unproven_internal = _int_field(final_equivalence, "unproven_internal")
    if not isinstance(final_equivalence, dict):
        reasons.append("missing final_equivalence evidence")
    elif not observable or unproven_outputs != 0:
        reasons.append("final mapped-netlist top-output equivalence is not proven")

    direct_area = str(result.get("direct_area", ""))
    tcl_area = str(result.get("tcl_compatible_area", ""))
    if direct_area != tcl_area:
        reasons.append(f"direct/Tcl-compatible top area differs: {direct_area} vs {tcl_area}")

    same_shape = _bool_field(final_shape, "same_shape")
    same_type_order = _bool_field(final_shape, "same_type_order_by_module")
    same_ports = _bool_field(final_shape, "same_port_connections_by_order")
    if not isinstance(final_shape, dict):
        reasons.append("missing final_verilog_shape evidence")
    else:
        if not same_shape:
            reasons.append("final mapped Verilog shape differs")
        if not same_type_order:
            reasons.append("final mapped Verilog cell type order differs")
        if same_ports:
            reasons.append("final mapped Verilog port connections are byte-aligned; residual gate is unnecessary")

    _check_alignment_summary(alignment_summary, reasons)

    passed = not reasons
    status = "observable-equivalent-text-different" if passed else "observable-gate-failed"
    return ObservableGateResult(
        name=name,
        passed=passed,
        status=status,
        reasons=reasons,
        direct_yosys_sha256=direct_sha,
        tcl_compatible_yosys_sha256=tcl_sha,
        direct_area=direct_area,
        tcl_compatible_area=tcl_area,
        observable_output_equivalence=observable,
        full_equivalence=full,
        unproven_outputs=unproven_outputs,
        unproven_internal=unproven_internal,
        same_shape=same_shape,
        same_type_order_by_module=same_type_order,
        same_port_connections_by_order=same_ports,
        alignment_summary=alignment_summary,
        refreshed_from_work_home=refreshed_from_work_home,
    )


def _check_alignment_summary(summary: dict[str, Any], reasons: list[str]) -> None:
    if not summary:
        reasons.append("missing signal_component_alignment_summary evidence")
        return
    component_count = int(summary.get("component_count", -1))
    evaluated = int(summary.get("evaluated_component_count", -1))
    unevaluated = int(summary.get("unevaluated_component_count", -1))
    exact = int(summary.get("exact_mismatched_cells", -1))
    value_multiset = int(summary.get("value_multiset_mismatched_cells", -1))
    known_commutative = int(summary.get("known_commutative_exact_mismatched_cells", -1))
    non_commutative = int(summary.get("non_commutative_exact_mismatched_cells", -1))
    commutative_normalized = int(summary.get("commutative_normalized_mismatched_cells", -1))
    all_commutative = bool(summary.get("all_evaluated_exact_mismatches_known_commutative"))
    all_commutative_normalized = bool(summary.get("all_evaluated_same_after_commutative_normalization"))
    all_multiset = bool(summary.get("all_evaluated_same_by_cell_value_multiset"))

    if component_count <= 0:
        reasons.append("no changed-signal components were evaluated")
    if evaluated != component_count or unevaluated != 0:
        reasons.append(
            f"not all changed-signal components were evaluated: {evaluated}/{component_count}, unevaluated={unevaluated}"
        )
    if value_multiset != 0 or not all_multiset:
        reasons.append(f"value-multiset residual remains: {value_multiset}, all_multiset={all_multiset}")
    if non_commutative != 0 or not all_commutative:
        reasons.append(
            f"non-commutative exact residual remains: {non_commutative}, all_commutative={all_commutative}"
        )
    if exact != known_commutative:
        reasons.append(f"strict exact residual is not fully known-commutative: exact={exact}, known={known_commutative}")
    if commutative_normalized != 0 or not all_commutative_normalized:
        reasons.append(
            "commutative-normalized residual remains: "
            f"{commutative_normalized}, all_commutative_normalized={all_commutative_normalized}"
        )


def _artifact_sha_pair(result: dict[str, Any], artifact_name: str) -> tuple[str, str]:
    for artifact in result.get("artifacts", []):
        if artifact.get("artifact") == artifact_name:
            return str(artifact.get("direct_sha256", "")), str(artifact.get("tcl_compatible_sha256", ""))
    return "", ""


def _bool_field(container: Any, key: str) -> bool:
    return bool(container.get(key)) if isinstance(container, dict) else False


def _int_field(container: Any, key: str) -> int | None:
    if not isinstance(container, dict):
        return None
    value = container.get(key)
    return int(value) if isinstance(value, int) else None


def _print_results(results: list[ObservableGateResult]) -> None:
    print("[orfs-yosys-direct-observable-gate] summary")
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        print(f"  {status} {result.name}: {result.status}")
        if result.refreshed_from_work_home:
            print("    refreshed_from_work_home: true")
        print(f"    direct:         {result.direct_yosys_sha256}")
        print(f"    tcl-compatible: {result.tcl_compatible_yosys_sha256}")
        print(
            "    final equivalence: "
            f"observable={result.observable_output_equivalence} "
            f"full={result.full_equivalence} "
            f"unproven_outputs={result.unproven_outputs} "
            f"unproven_internal={result.unproven_internal}"
        )
        print(
            "    final shape: "
            f"same_shape={result.same_shape} "
            f"type_order={result.same_type_order_by_module} "
            f"port_connections={result.same_port_connections_by_order}"
        )
        if result.alignment_summary:
            print(
                "    alignment: "
                f"components={result.alignment_summary.get('component_count')} "
                f"evaluated={result.alignment_summary.get('evaluated_component_count')} "
                f"exact={result.alignment_summary.get('exact_mismatched_cells')} "
                f"value_multiset={result.alignment_summary.get('value_multiset_mismatched_cells')} "
                f"known_commutative={result.alignment_summary.get('known_commutative_exact_mismatched_cells')} "
                f"non_commutative={result.alignment_summary.get('non_commutative_exact_mismatched_cells')} "
                f"commutative_normalized="
                f"{result.alignment_summary.get('commutative_normalized_mismatched_cells')}"
            )
        for reason in result.reasons:
            print(f"    reason: {reason}")


if __name__ == "__main__":
    raise SystemExit(main())
