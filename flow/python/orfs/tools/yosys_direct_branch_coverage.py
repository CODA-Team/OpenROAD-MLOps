# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.tools.yosys_direct_regression import SCENARIOS
from orfs.tools.yosys_direct_synth_audit import audit_synth_coverage, missing_evidence_items


@dataclass
class BranchCoverageItem:
    name: str
    source_status: str
    regression_status: str
    scenarios: list[str]
    note: str


@dataclass
class BranchCoverageReport:
    items: list[BranchCoverageItem]
    unknown_regression_tags: list[str]
    missing_source_evidence: list[str]
    direct_source_without_regression: list[str]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Combine synth Tcl/direct source audit with direct-pyosys A/B regression coverage tags."
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help=(
            "Fail if regression tags do not match audit items, source evidence is missing, "
            "or a direct source item lacks A/B regression coverage."
        ),
    )
    args = parser.parse_args(argv)

    report = branch_coverage()
    if args.json:
        print(json.dumps(asdict(report), indent=2, sort_keys=True))
    else:
        _print_report(report)

    if args.strict and (
        report.unknown_regression_tags
        or report.missing_source_evidence
        or report.direct_source_without_regression
    ):
        return 1
    return 0


def branch_coverage() -> BranchCoverageReport:
    audit = audit_synth_coverage()
    audit_by_name = {item.name: item for item in audit.items}
    scenarios_by_tag: dict[str, list[str]] = {name: [] for name in audit_by_name}
    unknown_tags: set[str] = set()

    for scenario in SCENARIOS.values():
        for tag in scenario.coverage_tags:
            if tag not in audit_by_name:
                unknown_tags.add(tag)
                continue
            scenarios_by_tag[tag].append(scenario.name)

    items = []
    for audit_item in audit.items:
        scenarios = sorted(scenarios_by_tag[audit_item.name])
        regression_status = "a/b-covered" if scenarios else "source-only"
        if audit_item.status in {"python-stage", "tcl-compatible-fallback"} and not scenarios:
            regression_status = "not-direct-a/b"
        items.append(
            BranchCoverageItem(
                name=audit_item.name,
                source_status=audit_item.status,
                regression_status=regression_status,
                scenarios=scenarios,
                note=audit_item.note,
            )
        )

    return BranchCoverageReport(
        items=items,
        unknown_regression_tags=sorted(unknown_tags),
        missing_source_evidence=sorted(item.name for item in missing_evidence_items(audit)),
        direct_source_without_regression=sorted(
            item.name for item in items if item.source_status == "direct" and item.regression_status != "a/b-covered"
        ),
    )


def _print_report(report: BranchCoverageReport) -> None:
    print(f"synth branch coverage items: {len(report.items)}")
    for item in report.items:
        print(f"  {item.regression_status}: {item.name}")
        print(f"    source:    {item.source_status}")
        print(f"    scenarios: {', '.join(item.scenarios) or 'none'}")
        print(f"    note:      {item.note}")
    if report.unknown_regression_tags:
        print("unknown regression tags:")
        for tag in report.unknown_regression_tags:
            print(f"  {tag}")
    if report.missing_source_evidence:
        print("missing source evidence:")
        for name in report.missing_source_evidence:
            print(f"  {name}")
    if report.direct_source_without_regression:
        print("direct source items without A/B regression coverage:")
        for name in report.direct_source_without_regression:
            print(f"  {name}")


if __name__ == "__main__":
    raise SystemExit(main())
