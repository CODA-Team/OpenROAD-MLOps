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
PYTHON_DIR = REPO / "flow" / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.tools.tcl_python_ab_summary import _compare_log_errors


@dataclass(frozen=True)
class TclPythonAbMatrixRow:
    name: str
    path: str
    left_label: str
    right_label: str
    pass_like: bool
    results_match: bool
    reports_match: bool
    final_artifacts_match: bool
    final_artifacts_present: bool
    result_total: int
    result_same: int
    result_different: int
    result_missing: int
    result_first_difference: str
    report_total: int
    report_same: int
    report_different: int
    report_missing: int
    report_first_difference: str
    final_same: int
    final_total: int
    final_missing: list[str]
    error_line_count: int
    shared_error_like: bool
    shared_error_count: int
    left_only_error_count: int
    right_only_error_count: int


@dataclass(frozen=True)
class TclPythonAbMatrix:
    rows: list[TclPythonAbMatrixRow]
    total: int
    pass_like: int
    results_match: int
    reports_match: int
    final_artifacts_match: int
    final_artifacts_present: int
    floorplan_or_partial: int
    error_line_count: int
    shared_error_like: int
    shared_error_count: int
    unshared_error_count: int


def build_matrix(summary_specs: list[str]) -> TclPythonAbMatrix:
    rows = [_load_row(spec) for spec in summary_specs]
    return TclPythonAbMatrix(
        rows=rows,
        total=len(rows),
        pass_like=sum(row.pass_like for row in rows),
        results_match=sum(row.results_match for row in rows),
        reports_match=sum(row.reports_match for row in rows),
        final_artifacts_match=sum(row.final_artifacts_match for row in rows),
        final_artifacts_present=sum(row.final_artifacts_present for row in rows),
        floorplan_or_partial=sum(not row.final_artifacts_present for row in rows),
        error_line_count=sum(row.error_line_count for row in rows),
        shared_error_like=sum(row.shared_error_like for row in rows),
        shared_error_count=sum(row.shared_error_count for row in rows),
        unshared_error_count=sum(row.left_only_error_count + row.right_only_error_count for row in rows),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize multiple Tcl-vs-Python ORFS A/B summaries.")
    parser.add_argument(
        "summaries",
        nargs="*",
        help="Path to an ab_summary.json, or name=path to choose a stable row name.",
    )
    parser.add_argument(
        "--summary",
        action="append",
        default=[],
        help="Additional summary path or name=path. May be repeated.",
    )
    parser.add_argument(
        "--summary-list",
        action="append",
        default=[],
        help="Text file containing summary specs, one path or name=path per line. Blank lines and # comments are ignored.",
    )
    parser.add_argument(
        "--auto-discover",
        action="store_true",
        help="Also include repo-local orfs_tcl_vs_python*/ab_summary.json summaries.",
    )
    parser.add_argument(
        "--discover-root",
        default=str(REPO),
        help="Root directory for --auto-discover. Defaults to the repository root.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument("--fail-on-errors", action="store_true", help="Return nonzero if any summary has log errors.")
    parser.add_argument(
        "--fail-on-unshared-errors",
        action="store_true",
        help="Return nonzero if any summary has left-only or right-only log errors after normalization.",
    )
    parser.add_argument(
        "--fail-on-results-diff",
        action="store_true",
        help="Return nonzero if any summary has result differences or missing result files.",
    )
    parser.add_argument(
        "--fail-on-reports-diff",
        action="store_true",
        help="Return nonzero if any summary has report differences or missing report files.",
    )
    parser.add_argument(
        "--fail-on-final-artifacts-diff",
        action="store_true",
        help="Return nonzero unless every summary has all 6_final.* artifacts present and matching.",
    )
    args = parser.parse_args(argv)

    specs = [*args.summaries, *args.summary]
    for summary_list in args.summary_list:
        specs.extend(read_summary_list(Path(summary_list)))
    if args.auto_discover:
        specs = _merge_specs(specs, discover_summary_specs(Path(args.discover_root)))
    if not specs:
        parser.error("provide at least one ab_summary.json, --summary-list, or pass --auto-discover")

    matrix = build_matrix(specs)
    if args.json:
        print(json.dumps(asdict(matrix), indent=2, sort_keys=True))
    else:
        _print_matrix(matrix)

    if args.fail_on_errors and matrix.error_line_count:
        return 1
    if args.fail_on_unshared_errors and matrix.unshared_error_count:
        return 1
    if args.fail_on_results_diff and matrix.results_match != matrix.total:
        return 1
    if args.fail_on_reports_diff and matrix.reports_match != matrix.total:
        return 1
    if args.fail_on_final_artifacts_diff and matrix.final_artifacts_match != matrix.total:
        return 1
    return 0


def discover_summary_specs(root: Path = REPO) -> list[str]:
    return [str(path) for path in sorted(root.glob("orfs_tcl_vs_python*/ab_summary.json"))]


def read_summary_list(path: Path) -> list[str]:
    specs = []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        specs.append(stripped)
    return specs


def _merge_specs(explicit_specs: list[str], discovered_specs: list[str]) -> list[str]:
    merged = list(explicit_specs)
    seen = {_spec_path(spec).resolve() for spec in explicit_specs}
    for spec in discovered_specs:
        path = _spec_path(spec).resolve()
        if path in seen:
            continue
        seen.add(path)
        merged.append(spec)
    return merged


def _load_row(spec: str) -> TclPythonAbMatrixRow:
    name, path = _parse_spec(spec)
    data = json.loads(path.read_text())
    results = _dict(data, "results")
    reports = _dict(data, "reports")
    final_artifacts = list(data.get("final_artifacts", []))
    final_missing = [
        str(item.get("name", ""))
        for item in final_artifacts
        if not item.get("left_exists") or not item.get("right_exists")
    ]
    final_same = sum(bool(item.get("same")) for item in final_artifacts)
    left_errors = _dict(data, "left_logs").get("error_lines", [])
    right_errors = _dict(data, "right_logs").get("error_lines", [])
    error_line_count = len(left_errors) + len(right_errors)
    log_error_comparison = data.get("log_error_comparison")
    if isinstance(log_error_comparison, dict):
        shared_errors = list(log_error_comparison.get("shared", []))
        left_only_errors = list(log_error_comparison.get("left_only", []))
        right_only_errors = list(log_error_comparison.get("right_only", []))
        shared_error_like = bool(data.get("shared_error_like", False))
    else:
        comparison = _compare_log_errors([str(line) for line in left_errors], [str(line) for line in right_errors])
        shared_errors = list(comparison.shared)
        left_only_errors = list(comparison.left_only)
        right_only_errors = list(comparison.right_only)
        shared_error_like = bool(shared_errors) and not left_only_errors and not right_only_errors
    final_artifacts_present = bool(final_artifacts) and not final_missing
    inferred_results_match = int(results.get("different", 0)) == 0 and int(results.get("missing", 0)) == 0
    inferred_reports_match = int(reports.get("different", 0)) == 0 and int(reports.get("missing", 0)) == 0
    inferred_final_match = final_artifacts_present and final_same == len(final_artifacts)
    return TclPythonAbMatrixRow(
        name=name,
        path=str(path),
        left_label=str(data.get("left_label", "")),
        right_label=str(data.get("right_label", "")),
        pass_like=bool(data.get("pass_like", error_line_count == 0)),
        results_match=bool(data.get("results_match", inferred_results_match)),
        reports_match=bool(data.get("reports_match", inferred_reports_match)),
        final_artifacts_match=bool(data.get("final_artifacts_match", inferred_final_match)),
        final_artifacts_present=final_artifacts_present,
        result_total=int(results.get("total", 0)),
        result_same=int(results.get("same", 0)),
        result_different=int(results.get("different", 0)),
        result_missing=int(results.get("missing", 0)),
        result_first_difference=str(results.get("first_difference", "")),
        report_total=int(reports.get("total", 0)),
        report_same=int(reports.get("same", 0)),
        report_different=int(reports.get("different", 0)),
        report_missing=int(reports.get("missing", 0)),
        report_first_difference=str(reports.get("first_difference", "")),
        final_same=final_same,
        final_total=len(final_artifacts),
        final_missing=final_missing,
        error_line_count=error_line_count,
        shared_error_like=shared_error_like,
        shared_error_count=len(shared_errors),
        left_only_error_count=len(left_only_errors),
        right_only_error_count=len(right_only_errors),
    )


def _parse_spec(spec: str) -> tuple[str, Path]:
    if "=" in spec:
        name, raw_path = spec.split("=", 1)
        path = Path(raw_path)
        if not name:
            raise ValueError(f"empty matrix row name in {spec!r}")
    else:
        path = Path(spec)
        name = path.parent.name or path.stem
    if not path.exists():
        raise FileNotFoundError(path)
    return name, path


def _spec_path(spec: str) -> Path:
    if "=" in spec:
        return Path(spec.split("=", 1)[1])
    return Path(spec)


def _dict(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    if not isinstance(value, dict):
        raise ValueError(f"summary is missing object field {key!r}")
    return value


def _print_matrix(matrix: TclPythonAbMatrix) -> None:
    print(
        "totals: "
        f"cases={matrix.total} "
        f"pass_like={matrix.pass_like}/{matrix.total} "
        f"results_match={matrix.results_match}/{matrix.total} "
        f"reports_match={matrix.reports_match}/{matrix.total} "
        f"final_match={matrix.final_artifacts_match}/{matrix.total} "
        f"final_present={matrix.final_artifacts_present}/{matrix.total} "
        f"floorplan_or_partial={matrix.floorplan_or_partial} "
        f"shared_error_like={matrix.shared_error_like}/{matrix.total} "
        f"unshared_errors={matrix.unshared_error_count}"
    )
    print(
        f"{'case':44} {'pass':5} {'results':16} {'reports':16} "
        f"{'final':9} {'errors':6} {'shared':6} {'unshr':5} first_difference"
    )
    for row in matrix.rows:
        result_cell = _count_cell(row.result_same, row.result_total, row.result_different, row.result_missing)
        report_cell = _count_cell(row.report_same, row.report_total, row.report_different, row.report_missing)
        final_cell = f"{row.final_same}/{row.final_total}"
        first_difference = row.result_first_difference or row.report_first_difference
        if not row.final_artifacts_present and row.final_missing:
            first_difference = first_difference or f"missing {row.final_missing[0]}"
        print(
            f"{row.name[:44]:44} "
            f"{str(row.pass_like):5} "
            f"{result_cell:16} "
            f"{report_cell:16} "
            f"{final_cell:9} "
            f"{row.error_line_count:<6} "
            f"{row.shared_error_count:<6} "
            f"{row.left_only_error_count + row.right_only_error_count:<5} "
            f"{first_difference}"
        )


def _count_cell(same: int, total: int, different: int, missing: int) -> str:
    if different or missing:
        return f"{same}/{total} d{different} m{missing}"
    return f"{same}/{total}"


if __name__ == "__main__":
    raise SystemExit(main())
