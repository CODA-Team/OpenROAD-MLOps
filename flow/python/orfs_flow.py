# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
from pathlib import Path

from orfs.config import load_flow_config
from orfs.runner import (
    ALIASES,
    BLOCK_TARGETS,
    STAGES,
    run_bash_shell,
    run_build_macros,
    clean,
    run_command_shell,
    run_concat_cdl,
    run_convert_rve,
    run_correlate_rc,
    run_drc,
    run_elapsed,
    run_gds,
    run_handoff,
    run_klayout_report,
    run_klayout_tech,
    run_klayout_tech_copy,
    run_klayout_view,
    run_lvs,
    run_metadata,
    run_metadata_check,
    run_metadata_generate,
    run_memory_report,
    run_open,
    run_openroad_script,
    run_rc_csv,
    run_stages,
    run_update_rules,
    run_view_cells,
    run_yosys_command,
    run_write_all_results,
    run_write_result,
    stage_order,
    update_metadata,
    update_sdc_clocks,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the ORFS OpenROAD flow with Python stage orchestration."
    )
    parser.add_argument(
        "targets",
        nargs="*",
        default=["all"],
        help="Stage or alias to run. Common aliases: " + ", ".join(sorted(ALIASES)),
    )
    parser.add_argument(
        "--design-config",
        default="designs/nangate45/gcd/config.mk",
        help="Design config.mk path, relative to flow/ unless absolute.",
    )
    parser.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Override one flow variable. May be passed multiple times.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the OpenROAD invocations and copy actions without running them.",
    )
    parser.add_argument(
        "--no-deps",
        action="store_true",
        help="Run only the requested stage or alias expansion, similar to ORFS Makefile do-* targets.",
    )
    parser.add_argument(
        "--yosys-mode",
        choices=("auto", "subprocess", "pyosys"),
        help=(
            "Yosys execution mode. Default is subprocess, which runs the "
            "legacy Tcl Yosys scripts. auto/pyosys keep the experimental "
            "pyosys paths available for opt-in testing."
        ),
    )
    parser.add_argument(
        "--script-mode",
        choices=("auto", "tcl", "python"),
        help="Tcl/Python script compatibility mode for platform, design, and customization scripts.",
    )
    parser.add_argument(
        "--list-stages",
        action="store_true",
        help="List known Python stages and aliases.",
    )
    parser.add_argument(
        "--open",
        metavar="FILE",
        help="Open an existing .odb, .def, or .v result with scripts/open.tcl.",
    )
    parser.add_argument(
        "--open-mode",
        choices=("open", "gui", "web"),
        default="open",
        help="OpenROAD mode for --open. open keeps OpenROAD interactive; gui/web match ORFS gui_* and web_* targets.",
    )
    write_group = parser.add_mutually_exclusive_group()
    write_group.add_argument(
        "--write-def-from",
        metavar="ODB",
        help="Write DEF from an existing ODB, matching the old ORFS *.odb.def helper target.",
    )
    write_group.add_argument(
        "--write-verilog-from",
        metavar="ODB",
        help="Write Verilog from an existing ODB, matching the old ORFS *.odb.v helper target.",
    )
    write_group.add_argument(
        "--write-all-defs",
        action="store_true",
        help="Write DEF for every .odb in RESULTS_DIR, matching the old ORFS all_defs target.",
    )
    write_group.add_argument(
        "--write-all-verilog",
        action="store_true",
        help="Write Verilog for every .odb in RESULTS_DIR, matching the old ORFS all_verilog target.",
    )
    write_group.add_argument(
        "--handoff",
        action="store_true",
        help="Run --write-all-defs and --write-all-verilog, matching the old ORFS handoff target.",
    )
    utility_group = parser.add_mutually_exclusive_group()
    utility_group.add_argument(
        "--memory-report",
        action="store_true",
        help="Run mem_dump.py on synthesis memory reports, matching the old ORFS memory target.",
    )
    utility_group.add_argument(
        "--elapsed",
        action="store_true",
        help="Run genElapsedTime.py for this design, matching the old ORFS elapsed target.",
    )
    utility_group.add_argument(
        "--elapsed-all",
        action="store_true",
        help="Run genElapsedTime.py for all log directories under WORK_HOME/logs/PLATFORM, matching old elapsed-all.",
    )
    auxiliary_group = parser.add_mutually_exclusive_group()
    auxiliary_group.add_argument(
        "--klayout-tech-copy",
        action="store_true",
        help="Copy TECH_LEF into OBJECTS_DIR/klayout_tech.lef, matching old do-klayout_tech.",
    )
    auxiliary_group.add_argument(
        "--klayout-tech",
        choices=("flow", "wrap", "all"),
        help="Generate KLayout .lyt files, matching old do-klayout/do-klayout_wrap.",
    )
    auxiliary_group.add_argument(
        "--klayout-view",
        metavar="FILE",
        help="Open a DEF/GDS/OAS result with KLayout, matching old klayout_* viewer shortcuts.",
    )
    auxiliary_group.add_argument(
        "--klayout-tr-rpt",
        action="store_true",
        help="View TritonRoute DRC report in KLayout, matching old klayout_tr_rpt.",
    )
    auxiliary_group.add_argument(
        "--klayout-guides",
        action="store_true",
        help="View route guides in KLayout, matching old klayout_guides.",
    )
    auxiliary_group.add_argument(
        "--gds",
        action="store_true",
        help="Generate final stream output with KLayout def2stream, matching old gds/do-gds.",
    )
    auxiliary_group.add_argument(
        "--drc",
        action="store_true",
        help="Run KLayout DRC, matching old drc.",
    )
    auxiliary_group.add_argument(
        "--concat-cdl",
        action="store_true",
        help="Concatenate design CDL and platform CDL, matching old 6_final_concat.cdl rule.",
    )
    auxiliary_group.add_argument(
        "--lvs",
        action="store_true",
        help="Run KLayout LVS, matching old lvs.",
    )
    auxiliary_group.add_argument(
        "--metadata",
        action="store_true",
        help="Run finish, metadata generation, and metadata check.",
    )
    auxiliary_group.add_argument(
        "--build-macros",
        action="store_true",
        help="Build BLOCKS as hardened macro abstracts with the Python flow, matching old build_macros.",
    )
    auxiliary_group.add_argument(
        "--metadata-generate",
        action="store_true",
        help="Generate reports/metadata.json.",
    )
    auxiliary_group.add_argument(
        "--metadata-check",
        action="store_true",
        help="Check reports/metadata.json against RULES_JSON.",
    )
    auxiliary_group.add_argument(
        "--update-metadata",
        action="store_true",
        help="Copy reports/metadata.json into the design metadata ok file.",
    )
    auxiliary_group.add_argument(
        "--update-metadata-autotuner",
        action="store_true",
        help="Generate autotuner metadata in the design directory.",
    )
    auxiliary_group.add_argument(
        "--update-rules",
        action="store_true",
        help="Regenerate rules.json from metadata and copy it to RULES_JSON.",
    )
    auxiliary_group.add_argument(
        "--update-rules-force",
        action="store_true",
        help="Force-update rules.json from metadata and copy it to RULES_JSON.",
    )
    auxiliary_group.add_argument(
        "--write-net-rc",
        action="store_true",
        help="Write 6_net_rc.csv using the direct Python OpenROAD stage; set ORFS_WRITE_NET_RC_MODE=tcl for the legacy Tcl script.",
    )
    auxiliary_group.add_argument(
        "--write-segment-rc",
        action="store_true",
        help="Write 6_segment_rc.csv using the direct Python OpenROAD stage.",
    )
    auxiliary_group.add_argument(
        "--correlate-rc",
        nargs="*",
        metavar="CSV",
        help="Run correlateRC.py on one or more RC CSV files. Defaults to current 6_net_rc.csv.",
    )
    auxiliary_group.add_argument(
        "--view-cells",
        choices=("gui", "web"),
        help="Open the standard-cell viewer in GUI or web mode.",
    )
    auxiliary_group.add_argument(
        "--command-shell",
        action="store_true",
        help="Start OpenROAD without a script, matching the old command target.",
    )
    auxiliary_group.add_argument(
        "--bash-shell",
        action="store_true",
        help="Start a bash shell with Python ORFS environment variables.",
    )
    auxiliary_group.add_argument(
        "--convert-rve",
        action="store_true",
        help="Convert DRC_FILE RVE database to reports/drc.json.",
    )
    auxiliary_group.add_argument(
        "--update-sdc-clocks",
        action="store_true",
        help="Copy RESULTS_DIR/updated_clks.sdc to SDC_FILE.",
    )
    auxiliary_group.add_argument(
        "--run-script",
        metavar="FILE",
        help="Run an arbitrary OpenROAD Tcl/Python script, matching the old run target.",
    )
    auxiliary_group.add_argument(
        "--run-yosys",
        nargs="?",
        const="",
        metavar="ARGS",
        help="Run Yosys with ARGS, matching old run-yosys. Defaults to -c scripts/yosys_keep.tcl.",
    )
    auxiliary_group.add_argument(
        "--clean",
        nargs="*",
        metavar="TARGET",
        help="Clean generated files. Targets: synth, floorplan, place, cts, route, finish, abstract, metadata, all, nuke.",
    )
    parser.add_argument(
        "--output",
        help="Output path for --write-def-from or --write-verilog-from. Defaults to ODB.def or ODB.v.",
    )
    args = parser.parse_args()

    if args.list_stages:
        print("Stages:")
        for name in sorted(STAGES):
            print(f"  {name}")
        print("Aliases:")
        for alias, targets in sorted(ALIASES.items()):
            print(f"  {alias}: {' '.join(targets)}")
        print("Block targets:")
        for target in sorted(BLOCK_TARGETS):
            print(f"  {target}")
        return 0

    overrides = _parse_overrides(args.overrides)
    if args.yosys_mode:
        overrides["ORFS_YOSYS_MODE"] = args.yosys_mode
    if args.script_mode:
        overrides["ORFS_SCRIPT_MODE"] = args.script_mode
    config = load_flow_config(Path(args.design_config), overrides=overrides)
    if args.open:
        run_open(config, args.open, mode=args.open_mode, dry_run=args.dry_run)
        return 0
    if args.write_def_from:
        output = args.output or f"{args.write_def_from}.def"
        run_write_result(config, args.write_def_from, output, "def", dry_run=args.dry_run)
        return 0
    if args.write_verilog_from:
        output = args.output or f"{args.write_verilog_from}.v"
        run_write_result(config, args.write_verilog_from, output, "verilog", dry_run=args.dry_run)
        return 0
    if args.write_all_defs:
        run_write_all_results(config, "def", dry_run=args.dry_run)
        return 0
    if args.write_all_verilog:
        run_write_all_results(config, "verilog", dry_run=args.dry_run)
        return 0
    if args.handoff:
        run_handoff(config, dry_run=args.dry_run)
        return 0
    if args.output:
        raise SystemExit("--output requires --write-def-from or --write-verilog-from")
    if args.memory_report:
        run_memory_report(config, dry_run=args.dry_run)
        return 0
    if args.elapsed:
        run_elapsed(config, dry_run=args.dry_run)
        return 0
    if args.elapsed_all:
        run_elapsed(config, all_designs=True, dry_run=args.dry_run)
        return 0
    if args.klayout_tech_copy:
        run_klayout_tech_copy(config, dry_run=args.dry_run)
        return 0
    if args.klayout_tech:
        if args.klayout_tech in {"flow", "all"}:
            run_klayout_tech(config, dry_run=args.dry_run)
        if args.klayout_tech in {"wrap", "all"}:
            run_klayout_tech(config, wrap=True, dry_run=args.dry_run)
        return 0
    if args.klayout_view:
        run_klayout_view(config, args.klayout_view, dry_run=args.dry_run)
        return 0
    if args.klayout_tr_rpt:
        run_klayout_report(config, "tr", dry_run=args.dry_run)
        return 0
    if args.klayout_guides:
        run_klayout_report(config, "guides", dry_run=args.dry_run)
        return 0
    if args.gds:
        run_gds(config, dry_run=args.dry_run)
        return 0
    if args.drc:
        run_drc(config, dry_run=args.dry_run)
        return 0
    if args.concat_cdl:
        run_concat_cdl(config, dry_run=args.dry_run)
        return 0
    if args.lvs:
        run_lvs(config, dry_run=args.dry_run)
        return 0
    if args.metadata:
        run_metadata(config, dry_run=args.dry_run)
        return 0
    if args.build_macros:
        run_build_macros(config, dry_run=args.dry_run)
        return 0
    if args.metadata_generate:
        run_metadata_generate(config, dry_run=args.dry_run)
        return 0
    if args.metadata_check:
        run_metadata_check(config, dry_run=args.dry_run)
        return 0
    if args.update_metadata:
        update_metadata(config, dry_run=args.dry_run)
        return 0
    if args.update_metadata_autotuner:
        run_metadata_generate(config, autotuner=True, dry_run=args.dry_run)
        return 0
    if args.update_rules:
        run_update_rules(config, dry_run=args.dry_run)
        return 0
    if args.update_rules_force:
        run_update_rules(config, force=True, dry_run=args.dry_run)
        return 0
    if args.write_net_rc:
        run_rc_csv(config, "net", dry_run=args.dry_run)
        return 0
    if args.write_segment_rc:
        run_rc_csv(config, "segment", dry_run=args.dry_run)
        return 0
    if args.correlate_rc is not None:
        run_correlate_rc(config, args.correlate_rc or None, dry_run=args.dry_run)
        return 0
    if args.view_cells:
        run_view_cells(config, mode=args.view_cells, dry_run=args.dry_run)
        return 0
    if args.command_shell:
        run_command_shell(config, dry_run=args.dry_run)
        return 0
    if args.bash_shell:
        run_bash_shell(config, dry_run=args.dry_run)
        return 0
    if args.convert_rve:
        run_convert_rve(config, dry_run=args.dry_run)
        return 0
    if args.update_sdc_clocks:
        update_sdc_clocks(config, dry_run=args.dry_run)
        return 0
    if args.run_script:
        run_openroad_script(config, args.run_script, dry_run=args.dry_run)
        return 0
    if args.run_yosys is not None:
        run_yosys_command(config, args.run_yosys or None, dry_run=args.dry_run)
        return 0
    if args.clean is not None:
        clean(config, args.clean, dry_run=args.dry_run)
        return 0
    if len(args.targets) == 1 and args.targets[0] in BLOCK_TARGETS:
        run_build_macros(config, dry_run=args.dry_run)
        return 0

    print("[orfs-python] stage order:")
    include_deps = not args.no_deps
    for stage in stage_order(args.targets, include_deps=include_deps):
        print(f"  {stage.name}")
    run_stages(config, args.targets, dry_run=args.dry_run, include_deps=include_deps)
    return 0


def _parse_overrides(items: list[str]) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise SystemExit(f"--set requires KEY=VALUE, got {item!r}")
        key, value = item.split("=", 1)
        if not key:
            raise SystemExit("--set requires a non-empty KEY")
        overrides[key] = value
    return overrides


if __name__ == "__main__":
    raise SystemExit(main())
