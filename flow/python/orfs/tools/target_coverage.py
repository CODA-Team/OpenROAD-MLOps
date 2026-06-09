# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"


@dataclass(frozen=True)
class TargetCoverage:
    target: str
    status: str
    python_entry: str
    note: str


COVERED: dict[str, str] = {
    "all": "target: all",
    "all_defs": "--write-all-defs",
    "all_verilog": "--write-all-verilog",
    "bash": "--bash-shell",
    "build_macros": "--build-macros / target: build_macros",
    "check-klayout": "runtime_preflight.py / --gds tool invocation",
    "check-openroad": "runtime_preflight.py",
    "check-yosys": "runtime_preflight.py",
    "clean": "--clean",
    "clean_all": "--clean all",
    "clean_abstract": "--clean abstract",
    "clean_cts": "--clean cts",
    "clean_finish": "--clean finish",
    "clean_floorplan": "--clean floorplan",
    "clean_metadata": "--clean metadata",
    "clean_place": "--clean place",
    "clean_resize": "--clean place",
    "clean_route": "--clean route",
    "clean_synth": "--clean synth",
    "command": "--command-shell",
    "convert_rve": "--convert-rve",
    "correlate_rc": "--correlate-rc",
    "cts": "target: cts",
    "do-cts": "--no-deps cts",
    "do-final": "--no-deps final",
    "do-finish": "--no-deps finish",
    "do-floorplan": "--no-deps floorplan",
    "do-gds": "--gds",
    "do-gds-merged": "--gds",
    "do-generate_abstract": "--no-deps abstract",
    "do-grt": "--no-deps grt",
    "do-klayout": "--klayout-tech flow",
    "do-klayout_tech": "--klayout-tech-copy",
    "do-klayout_wrap": "--klayout-tech wrap",
    "do-place": "--no-deps place",
    "do-route": "--no-deps route",
    "do-synth-report": "--no-deps synth_report",
    "do-yosys": "--no-deps 1_2_yosys",
    "do-yosys-canonicalize": "--no-deps 1_1_yosys_canonicalize",
    "drc": "--drc",
    "elapsed": "--elapsed",
    "elapsed-all": "--elapsed-all",
    "final": "target: final",
    "finish": "target: finish",
    "floorplan": "target: floorplan",
    "floorplan_to_place": "target: floorplan_to_place",
    "gallery": "--gds plus --run-script / KLayout gallery command",
    "gds": "--gds",
    "generate_abstract": "target: abstract",
    "globalroute": "target: globalroute",
    "grt": "target: grt",
    "handoff": "--handoff",
    "klayout": "--klayout-view FILE",
    "klayout_guides": "--klayout-guides",
    "klayout_tr_rpt": "--klayout-tr-rpt",
    "lvs": "--lvs",
    "memory": "--memory-report",
    "metadata": "--metadata",
    "metadata-check": "--metadata-check",
    "metadata-generate": "--metadata-generate",
    "nuke": "--clean nuke",
    "place": "target: place",
    "place_repair_timing": "target: place_repair_timing",
    "route": "target: route",
    "run": "--run-script FILE",
    "run-yosys": "--run-yosys",
    "synth": "target: synth",
    "synth-report": "target: synth-report",
    "update_metadata": "--update-metadata",
    "update_metadata_autotuner": "--update-metadata-autotuner",
    "update_ok": "--update-rules",
    "update_rules": "--update-rules",
    "update_rules_force": "--update-rules-force",
    "update_sdc_clocks": "--update-sdc-clocks",
    "view_cells": "--view-cells gui",
    "view_cells_web": "--view-cells web",
    "write_net_rc": "--write-net-rc",
    "write_segment_rc": "--write-segment-rc",
    "yosys": "--run-yosys",
    "yosys-dependencies": "config loader and tool invocation prerequisites",
}


INTENTIONAL_GAPS: dict[str, str] = {
    "clean_issues": "issue archive cleanup is repository maintenance, not ORFS design flow execution",
    "clean_test": "distributed test cleanup is repository maintenance, not ORFS design flow execution",
    "correlate_platform_rc": "cross-design platform batch loop is repository maintenance; single-design --correlate-rc is covered",
    "do-copy_update_rules": "internal helper folded into --update-rules / --update-rules-force",
    "do-update_rules": "internal helper folded into --update-rules",
    "do-update_rules_force": "internal helper folded into --update-rules-force",
    "run_test": "distributed regression runner is outside the single-design Python runner",
    "test-unset-and-make-%": "legacy shell environment self-test is not part of the Python flow",
}


def phony_targets() -> set[str]:
    targets: set[str] = set()
    for path in (FLOW / "Makefile", FLOW / "util" / "utils.mk"):
        for line in path.read_text().splitlines():
            match = re.match(r"^\.(?:PHONY|phony):\s*(.*)$", line)
            if not match:
                continue
            for token in match.group(1).split():
                if "$" in token or token.startswith("%"):
                    continue
                targets.add(token.strip())
    return targets


def coverage() -> list[TargetCoverage]:
    rows: list[TargetCoverage] = []
    for target in sorted(phony_targets()):
        if target in COVERED:
            rows.append(TargetCoverage(target, "covered", COVERED[target], ""))
        elif target in INTENTIONAL_GAPS:
            rows.append(TargetCoverage(target, "intentional-gap", "", INTENTIONAL_GAPS[target]))
        else:
            rows.append(TargetCoverage(target, "missing", "", "no Python entry recorded"))
    return rows


def missing_targets() -> list[TargetCoverage]:
    return [row for row in coverage() if row.status == "missing"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit Python coverage for explicit ORFS phony targets.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return nonzero if any explicit phony target has no Python entry or intentional-gap record.",
    )
    args = parser.parse_args(argv)

    rows = coverage()
    if args.json:
        print(json.dumps([asdict(row) for row in rows], indent=2, sort_keys=True))
    else:
        for row in rows:
            detail = row.python_entry or row.note
            print(f"{row.status:15} {row.target:32} {detail}")

    return 1 if args.strict and missing_targets() else 0


if __name__ == "__main__":
    raise SystemExit(main())
