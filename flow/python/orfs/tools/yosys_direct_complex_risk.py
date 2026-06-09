# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class CountSample:
    name: str
    count: int


@dataclass(frozen=True)
class ComplexRiskSummary:
    name: str
    comparison_json: str
    final_equivalence_json: str
    final_equivalence_log: str
    status: str
    risk: bool
    reasons: list[str]
    same_sha256: bool
    same_shape: bool
    same_port_connections_by_order: bool
    left_sha256: str
    right_sha256: str
    left_instances: int
    right_instances: int
    instance_delta: int
    left_modules: int
    right_modules: int
    changed_connections: int
    changed_cells: int
    different_value_multiset_changed_cells: int
    left_cell_type_extra_top: list[CountSample]
    right_cell_type_extra_top: list[CountSample]
    final_equivalence_return_code: int | None
    final_equivalence_timed_out: bool
    final_full_equivalence: bool | None
    final_observable_output_equivalence: bool | None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Classify complex direct-pyosys mapped-netlist evidence from an "
            "offline Verilog comparison and optional final-equivalence result."
        )
    )
    parser.add_argument("--name", default="", help="Scenario name for the report.")
    parser.add_argument("--comparison-json", required=True, help="JSON from yosys_verilog_netlist_compare.py.")
    parser.add_argument("--final-equivalence-json", help="Optional JSON from yosys_final_equiv_check.py.")
    parser.add_argument("--final-equivalence-log", help="Optional log from yosys_final_equiv_check.py.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--expect",
        choices=("any", "risk", "no-risk", "byte-identical"),
        default="any",
        help="Optional exit expectation. no-risk and byte-identical require byte-identical netlists.",
    )
    args = parser.parse_args(argv)

    summary = assess_complex_risk(
        comparison_json=Path(args.comparison_json),
        final_equivalence_json=Path(args.final_equivalence_json) if args.final_equivalence_json else None,
        final_equivalence_log=Path(args.final_equivalence_log) if args.final_equivalence_log else None,
        name=args.name,
    )
    if args.json:
        print(json.dumps(asdict(summary), indent=2, sort_keys=True))
    else:
        print_summary(summary)
    return 0 if _expectation_ok(summary, args.expect) else 1


def assess_complex_risk(
    *,
    comparison_json: Path,
    final_equivalence_json: Path | None = None,
    final_equivalence_log: Path | None = None,
    name: str = "",
) -> ComplexRiskSummary:
    comparison = _load_json(comparison_json)
    equivalence = _load_json(final_equivalence_json) if final_equivalence_json else {}
    log_timed_out = _log_timed_out(final_equivalence_log) if final_equivalence_log else False

    same_sha256 = bool(comparison.get("same_sha256"))
    same_shape = _same_shape(comparison)
    same_ports = bool(comparison.get("same_port_connections_by_order"))
    final_timed_out = bool(equivalence.get("timed_out", False)) or log_timed_out
    final_full = _optional_bool(equivalence.get("full_equivalence"))
    final_observable = _optional_bool(equivalence.get("observable_output_equivalence"))
    status = _status(
        same_sha256=same_sha256,
        same_shape=same_shape,
        same_ports=same_ports,
        final_timed_out=final_timed_out,
        final_full=final_full,
        final_observable=final_observable,
    )
    risk = status != "byte-identical"

    left = comparison.get("left", {})
    right = comparison.get("right", {})
    signal_rename = comparison.get("signal_rename", {})
    cell_port_drift = comparison.get("cell_port_drift", {})
    reasons = _reasons(
        status=status,
        comparison=comparison,
        final_timed_out=final_timed_out,
        final_full=final_full,
        final_observable=final_observable,
    )
    return ComplexRiskSummary(
        name=name,
        comparison_json=str(comparison_json),
        final_equivalence_json=str(final_equivalence_json or ""),
        final_equivalence_log=str(final_equivalence_log or ""),
        status=status,
        risk=risk,
        reasons=reasons,
        same_sha256=same_sha256,
        same_shape=same_shape,
        same_port_connections_by_order=same_ports,
        left_sha256=str(left.get("sha256", "")),
        right_sha256=str(right.get("sha256", "")),
        left_instances=int(left.get("total_instances", 0)),
        right_instances=int(right.get("total_instances", 0)),
        instance_delta=int(left.get("total_instances", 0)) - int(right.get("total_instances", 0)),
        left_modules=int(left.get("module_count", 0)),
        right_modules=int(right.get("module_count", 0)),
        changed_connections=int(signal_rename.get("changed_connections", 0)),
        changed_cells=int(cell_port_drift.get("changed_cells", 0)),
        different_value_multiset_changed_cells=int(cell_port_drift.get("different_value_multiset_changed_cells", 0)),
        left_cell_type_extra_top=_top_counts(comparison.get("left_cell_type_extra", {})),
        right_cell_type_extra_top=_top_counts(comparison.get("right_cell_type_extra", {})),
        final_equivalence_return_code=_optional_int(equivalence.get("return_code")),
        final_equivalence_timed_out=final_timed_out,
        final_full_equivalence=final_full,
        final_observable_output_equivalence=final_observable,
    )


def print_summary(summary: ComplexRiskSummary) -> None:
    label = f" {summary.name}" if summary.name else ""
    print(f"[orfs-yosys-complex-risk]{label} {summary.status}")
    print(f"  risk: {summary.risk}")
    print(f"  same_sha256: {summary.same_sha256}")
    print(f"  same_shape: {summary.same_shape}")
    print(f"  same_port_connections_by_order: {summary.same_port_connections_by_order}")
    print(f"  instances: {summary.left_instances} vs {summary.right_instances} (delta {summary.instance_delta})")
    print(f"  changed_connections: {summary.changed_connections}")
    print(f"  changed_cells: {summary.changed_cells}")
    print(f"  different_value_multiset_changed_cells: {summary.different_value_multiset_changed_cells}")
    if summary.final_equivalence_log or summary.final_equivalence_json:
        print(f"  final_equivalence_timed_out: {summary.final_equivalence_timed_out}")
        print(f"  final_observable_output_equivalence: {summary.final_observable_output_equivalence}")
    for reason in summary.reasons:
        print(f"  reason: {reason}")


def _status(
    *,
    same_sha256: bool,
    same_shape: bool,
    same_ports: bool,
    final_timed_out: bool,
    final_full: bool | None,
    final_observable: bool | None,
) -> str:
    if same_sha256:
        return "byte-identical"
    if final_timed_out:
        return "equivalence-timeout"
    if final_full:
        return "full-equivalent-text-different"
    if final_observable:
        return "observable-equivalent-text-different"
    if same_shape and same_ports:
        return "same-shape-port-equivalent-text-different"
    if same_shape:
        return "same-shape-connection-different"
    return "structural-different"


def _same_shape(comparison: dict[str, Any]) -> bool:
    return all(
        bool(comparison.get(key))
        for key in (
            "same_module_names",
            "same_total_instances",
            "same_cell_type_counts",
            "same_module_cell_type_counts",
        )
    )


def _reasons(
    *,
    status: str,
    comparison: dict[str, Any],
    final_timed_out: bool,
    final_full: bool | None,
    final_observable: bool | None,
) -> list[str]:
    reasons: list[str] = []
    if status == "byte-identical":
        return ["mapped netlists are byte-identical"]
    if not _same_shape(comparison):
        left = comparison.get("left", {})
        right = comparison.get("right", {})
        reasons.append(
            "mapped netlists differ structurally: "
            f"instances {left.get('total_instances', 0)} vs {right.get('total_instances', 0)}"
        )
    elif not comparison.get("same_port_connections_by_order"):
        reasons.append("mapped netlists have the same cell shape but different ordered port connections")
    if final_timed_out:
        reasons.append("final equivalence attempt timed out")
    elif final_full is False or final_observable is False:
        reasons.append("final equivalence result did not prove observable output equivalence")
    changed = comparison.get("signal_rename", {}).get("changed_connections", 0)
    if changed:
        reasons.append(f"changed ordered cell-port connections: {changed}")
    return reasons


def _top_counts(values: dict[str, int], limit: int = 10) -> list[CountSample]:
    return [
        CountSample(name=name, count=int(count))
        for name, count in sorted(values.items(), key=lambda item: (-int(item[1]), item[0]))[:limit]
    ]


def _log_timed_out(path: Path | None) -> bool:
    if path is None or not path.exists():
        return False
    return "[orfs-yosys-final-equiv] timed out" in path.read_text(errors="replace")


def _load_json(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    return json.loads(path.read_text())


def _optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    return int(value)


def _expectation_ok(summary: ComplexRiskSummary, expect: str) -> bool:
    if expect == "any":
        return True
    if expect == "risk":
        return summary.risk
    if expect in {"no-risk", "byte-identical"}:
        return not summary.risk and summary.status == "byte-identical"
    raise AssertionError(f"unknown expectation {expect}")


if __name__ == "__main__":
    raise SystemExit(main())
