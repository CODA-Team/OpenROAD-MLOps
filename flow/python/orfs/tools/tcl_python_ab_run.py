# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import sys
from contextlib import redirect_stdout
from dataclasses import asdict
from pathlib import Path

from orfs.config import load_flow_config
from orfs.runner import run_stages
from orfs.tools.tcl_python_ab_summary import build_summary_from_work_home


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Tcl-script-mode vs Python-script-mode ORFS A/B and summarize artifacts."
    )
    parser.add_argument(
        "targets",
        nargs="*",
        default=["finish"],
        help="Python ORFS targets to run. Default: finish.",
    )
    parser.add_argument(
        "--design-config",
        default="designs/nangate45/gcd/config.mk",
        help="Design config.mk path, relative to flow/ unless absolute.",
    )
    parser.add_argument(
        "--work-home",
        default="orfs_tcl_vs_python_ab_run",
        help="A/B work root. Tcl and Python runs are stored under left/right labels.",
    )
    parser.add_argument("--variant", default="base", help="FLOW_VARIANT for both runs. Default: base.")
    parser.add_argument("--left-label", default="tcl", help="Tcl run subdirectory label. Default: tcl.")
    parser.add_argument("--right-label", default="py", help="Python run subdirectory label. Default: py.")
    parser.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Override one flow variable for both runs. May be passed multiple times.",
    )
    parser.add_argument(
        "--yosys-mode",
        choices=("auto", "subprocess", "pyosys"),
        help="Set ORFS_YOSYS_MODE for both runs.",
    )
    parser.add_argument(
        "--experimental-direct-synth",
        action="store_true",
        help="Set ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH=1 for both runs.",
    )
    parser.add_argument("--no-deps", action="store_true", help="Run only the requested targets.")
    parser.add_argument("--dry-run", action="store_true", help="Print commands without executing OpenROAD.")
    parser.add_argument("--normalize-spef-date", action="store_true", help="Ignore SPEF *DATE lines in comparisons.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON summary.")
    parser.add_argument(
        "--summary-json-out",
        help="Write the machine-readable summary to this file. Default: <work-home>/ab_summary.json.",
    )
    parser.add_argument("--no-summary-file", action="store_true", help="Do not write an ab_summary.json file.")
    parser.add_argument("--fail-on-log-errors", action="store_true", help="Return nonzero on error-like log lines.")
    parser.add_argument(
        "--fail-on-unshared-errors",
        action="store_true",
        help="Return nonzero on Tcl-only or Python-only error-like log lines.",
    )
    parser.add_argument("--fail-on-diff", action="store_true", help="Return nonzero if result or report files differ.")
    parser.add_argument("--fail-on-results-diff", action="store_true", help="Return nonzero if result files differ or are missing.")
    parser.add_argument("--fail-on-reports-diff", action="store_true", help="Return nonzero if report files differ or are missing.")
    parser.add_argument(
        "--fail-on-final-artifacts-diff",
        action="store_true",
        help="Return nonzero unless all final 6_final.* artifacts exist and match.",
    )
    args = parser.parse_args(argv)

    common_overrides = _parse_overrides(args.overrides)
    common_overrides["FLOW_VARIANT"] = args.variant
    if args.yosys_mode:
        common_overrides["ORFS_YOSYS_MODE"] = args.yosys_mode
    if args.experimental_direct_synth:
        common_overrides["ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH"] = "1"

    work_home = Path(args.work_home).resolve()
    tcl_config = load_flow_config(
        args.design_config,
        overrides={
            **common_overrides,
            "WORK_HOME": str(work_home / args.left_label),
            "ORFS_SCRIPT_MODE": "tcl",
        },
    )
    py_config = load_flow_config(
        args.design_config,
        overrides={
            **common_overrides,
            "WORK_HOME": str(work_home / args.right_label),
            "ORFS_SCRIPT_MODE": "python",
        },
    )

    with _json_stdout_guard(args.json):
        print(f"[orfs-tcl-python-ab] running Tcl script-mode targets: {' '.join(args.targets)}")
        run_stages(tcl_config, args.targets, dry_run=args.dry_run, include_deps=not args.no_deps)
        print(f"[orfs-tcl-python-ab] running Python script-mode targets: {' '.join(args.targets)}")
        run_stages(py_config, args.targets, dry_run=args.dry_run, include_deps=not args.no_deps)

    summary = build_summary_from_work_home(
        work_home,
        platform=tcl_config.get("PLATFORM"),
        design=tcl_config.get("DESIGN_NICKNAME"),
        variant=args.variant,
        left_label=args.left_label,
        right_label=args.right_label,
        normalize_spef_date=args.normalize_spef_date,
    )
    if not args.no_summary_file:
        summary_path = Path(args.summary_json_out) if args.summary_json_out else work_home / "ab_summary.json"
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(json.dumps(asdict(summary), indent=2, sort_keys=True) + "\n")
    if args.json:
        print(json.dumps(asdict(summary), indent=2, sort_keys=True))
    else:
        from orfs.tools.tcl_python_ab_summary import _print_summary

        _print_summary(summary)

    if args.fail_on_log_errors and not summary.pass_like:
        return 1
    if args.fail_on_unshared_errors and (
        summary.log_error_comparison.left_only or summary.log_error_comparison.right_only
    ):
        return 1
    if args.fail_on_diff and (not summary.results_match or not summary.reports_match):
        return 1
    if args.fail_on_results_diff and not summary.results_match:
        return 1
    if args.fail_on_reports_diff and not summary.reports_match:
        return 1
    if args.fail_on_final_artifacts_diff and not summary.final_artifacts_match:
        return 1
    return 0


def _parse_overrides(items: list[str]) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise SystemExit(f"--set expects KEY=VALUE, got {item!r}")
        key, value = item.split("=", 1)
        overrides[key] = value
    return overrides


class _json_stdout_guard:
    def __init__(self, enabled: bool):
        self._enabled = enabled
        self._manager = redirect_stdout(sys.stderr) if enabled else None

    def __enter__(self):
        if self._manager is not None:
            return self._manager.__enter__()
        return None

    def __exit__(self, exc_type, exc, tb):
        if self._manager is not None:
            return self._manager.__exit__(exc_type, exc, tb)
        return False


if __name__ == "__main__":
    raise SystemExit(main())
