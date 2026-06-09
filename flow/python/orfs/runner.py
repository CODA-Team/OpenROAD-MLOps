# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import subprocess
import sys
import importlib
import importlib.util
import shlex
import shutil
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from shutil import copy2

from .config import FlowConfig, load_flow_config
from .yosys_helpers import run_yosys_script


@dataclass(frozen=True)
class Stage:
    name: str
    module: str = ""
    deps: tuple[str, ...] = field(default_factory=tuple)
    openroad: bool = True
    python: bool = False
    copies: tuple[tuple[str, str], ...] = field(default_factory=tuple)


STAGES: dict[str, Stage] = {
    "noop": Stage("noop", "noop", ()),
    "1_1_yosys_canonicalize": Stage("1_1_yosys_canonicalize", "yosys_canonicalize", (), openroad=False, python=True),
    "1_2_yosys": Stage("1_2_yosys", "yosys", ("1_1_yosys_canonicalize",), openroad=False, python=True),
    "1_synth": Stage("1_synth", "synth_odb", ("1_2_yosys",)),
    "synth_report": Stage("synth_report", "synth_metrics", ("1_synth",)),
    "2_1_floorplan": Stage("2_1_floorplan", "floorplan", ("1_synth",)),
    "2_2_floorplan_macro": Stage("2_2_floorplan_macro", "macro_place", ("2_1_floorplan",)),
    "2_3_floorplan_tapcell": Stage("2_3_floorplan_tapcell", "tapcell", ("2_2_floorplan_macro",)),
    "2_4_floorplan_pdn": Stage("2_4_floorplan_pdn", "pdn", ("2_3_floorplan_tapcell",)),
    "2_floorplan": Stage(
        "2_floorplan",
        deps=("2_4_floorplan_pdn",),
        openroad=False,
        copies=(("2_4_floorplan_pdn.odb", "2_floorplan.odb"), ("2_1_floorplan.sdc", "2_floorplan.sdc")),
    ),
    "3_1_place_gp_skip_io": Stage("3_1_place_gp_skip_io", "global_place_skip_io", ("2_floorplan",)),
    "3_2_place_iop": Stage("3_2_place_iop", "io_placement", ("3_1_place_gp_skip_io",)),
    "3_3_place_gp": Stage("3_3_place_gp", "global_place", ("3_2_place_iop",)),
    "3_4_place_resized": Stage("3_4_place_resized", "resize", ("3_3_place_gp",)),
    "3_5_place_dp": Stage("3_5_place_dp", "detail_place", ("3_4_place_resized",)),
    "3_place": Stage(
        "3_place",
        deps=("3_5_place_dp",),
        openroad=False,
        copies=(("3_5_place_dp.odb", "3_place.odb"), ("2_floorplan.sdc", "3_place.sdc")),
    ),
    "3_6_place_repair_timing": Stage("3_6_place_repair_timing", "repair_timing_post_place", ("3_place",)),
    "4_1_cts": Stage("4_1_cts", "cts", ("3_place",)),
    "4_cts": Stage(
        "4_cts",
        deps=("4_1_cts",),
        openroad=False,
        copies=(("4_1_cts.odb", "4_cts.odb"),),
    ),
    "5_1_grt": Stage("5_1_grt", "global_route", ("4_cts",)),
    "5_2_route": Stage("5_2_route", "detail_route", ("5_1_grt",)),
    "5_3_fillcell": Stage("5_3_fillcell", "fillcell", ("5_2_route",)),
    "5_route": Stage(
        "5_route",
        deps=("5_3_fillcell",),
        openroad=False,
        copies=(("5_3_fillcell.odb", "5_route.odb"), ("5_1_grt.sdc", "5_route.sdc")),
    ),
    "6_1_fill": Stage("6_1_fill", "density_fill", ("5_route",)),
    "6_1_fill_sdc": Stage(
        "6_1_fill_sdc",
        deps=("6_1_fill",),
        openroad=False,
        copies=(("5_route.sdc", "6_1_fill.sdc"),),
    ),
    "6_final_sdc": Stage(
        "6_final_sdc",
        deps=("6_1_fill_sdc",),
        openroad=False,
        copies=(("5_route.sdc", "6_final.sdc"),),
    ),
    "6_report": Stage("6_report", "final_report", ("6_final_sdc",)),
    "cdl": Stage("cdl", "cdl", ("6_report",)),
    "generate_abstract": Stage("generate_abstract", "generate_abstract", ("6_report",)),
    "write_def": Stage("write_def", "write_def", ()),
    "write_verilog": Stage("write_verilog", "write_verilog", ()),
}

ALIASES: dict[str, tuple[str, ...]] = {
    "synth": ("1_synth",),
    "synth-report": ("synth_report",),
    "synth_report": ("synth_report",),
    "floorplan": ("2_floorplan",),
    "place": ("3_place",),
    "place_repair_timing": ("3_6_place_repair_timing",),
    "floorplan_to_place": ("3_6_place_repair_timing",),
    "1_3_floorplan_to_place": ("3_6_place_repair_timing",),
    "cts": ("4_cts",),
    "grt": ("5_1_grt",),
    "globalroute": ("5_1_grt",),
    "route": ("5_route",),
    "finish": ("6_report",),
    "final": ("6_report",),
    "all": ("6_report",),
    "abstract": ("generate_abstract",),
    "cdl": ("cdl",),
}

BLOCK_TARGETS = {"build_macros", "build-macros", "build_blocks", "build-blocks"}


def stage_order(targets: list[str], *, include_deps: bool = True) -> list[Stage]:
    seen: set[str] = set()
    ordered: list[Stage] = []

    def visit(name: str) -> None:
        if name in seen:
            return
        if name not in STAGES:
            raise KeyError(f"Unknown Python ORFS stage '{name}'. Known stages: {', '.join(sorted(STAGES))}")
        seen.add(name)
        stage = STAGES[name]
        if include_deps:
            for dep in stage.deps:
                visit(dep)
        ordered.append(stage)

    for target in _expand_targets(targets):
        visit(target)
    return ordered


def run_stages(config: FlowConfig, targets: list[str], *, dry_run: bool = False, include_deps: bool = True) -> None:
    _ensure_dirs(config)
    for stage in stage_order(targets, include_deps=include_deps):
        run_stage(config, stage, dry_run=dry_run)


def run_stage(config: FlowConfig, stage: Stage, *, dry_run: bool = False) -> None:
    if not stage.openroad:
        if stage.python:
            _run_python_stage(config, stage, dry_run=dry_run)
            return
        _copy_stage(config, stage, dry_run=dry_run)
        return
    script = config.flow_home / "python" / "orfs" / "stage_entry.py"
    openroad = config.get("OPENROAD_EXE")
    args = [openroad, "-exit", *shlex.split(config.get("OPENROAD_ARGS")), "-python", str(script), stage.module]
    log_path = Path(config.get("LOG_DIR")) / f"py_{stage.name}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"[orfs-python] running {stage.name}: {shlex.join(args)}")
    if dry_run:
        return
    with log_path.open("w") as log:
        proc = subprocess.Popen(args, env=config.export_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            log.write(line)
        rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, args)


def open_command(config: FlowConfig, filename: str, mode: str = "open") -> tuple[list[str], str, str]:
    if mode not in {"open", "gui", "web"}:
        raise ValueError("open mode must be one of open, gui, or web")
    path = Path(filename)
    if not path.is_absolute():
        path = Path(config.get("RESULTS_DIR")) / path
    suffix = path.suffix.lower()
    if suffix == ".odb":
        env_key = "ODB_FILE"
    elif suffix == ".def":
        env_key = "DEF_FILE"
    elif suffix == ".v":
        env_key = "V_FILE"
    else:
        raise ValueError(f"open target must be .odb, .def, or .v, got {path}")

    openroad = config.get("OPENROAD_EXE")
    or_args = shlex.split(config.get("OR_ARGS", ""))
    if mode == "gui":
        args = [openroad, "-gui", *or_args]
    elif mode == "web":
        args = [openroad, "-web", *or_args]
    else:
        args = [openroad, *shlex.split(config.get("OPENROAD_ARGS"))]
    script = _script_pair_path(config, config.flow_home / "scripts" / "open.tcl")
    if script.suffix == ".py":
        args.extend(["-python", str(config.flow_home / "python" / "orfs" / "script_entry.py"), str(script)])
    else:
        args.append(str(script))
    return args, env_key, str(path)


def run_open(config: FlowConfig, filename: str, *, mode: str = "open", dry_run: bool = False) -> None:
    args, env_key, env_value = open_command(config, filename, mode)
    print(f"[orfs-python] {mode} {env_key}={env_value}: {shlex.join(args)}")
    if dry_run:
        return
    env = config.export_env()
    env[env_key] = env_value
    log_path = Path(config.get("LOG_DIR")) / f"py_open_{Path(env_value).stem}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as log:
        proc = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            log.write(line)
        rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, args)


def write_result_command(config: FlowConfig, odb_file: str, output_file: str, output_type: str) -> tuple[list[str], str, str]:
    if output_type not in {"def", "verilog"}:
        raise ValueError("output type must be one of def or verilog")
    odb_path = _result_path(config, odb_file)
    output_path = _result_path(config, output_file)
    env_key = "DEF_FILE" if output_type == "def" else "VERILOG_FILE"
    stage = "write_def" if output_type == "def" else "write_verilog"
    script = config.flow_home / "python" / "orfs" / "stage_entry.py"
    args = [
        config.get("OPENROAD_EXE"),
        "-exit",
        *shlex.split(config.get("OPENROAD_ARGS")),
        "-python",
        str(script),
        stage,
    ]
    return args, str(odb_path), f"{env_key}={output_path}"


def run_write_result(
    config: FlowConfig,
    odb_file: str,
    output_file: str,
    output_type: str,
    *,
    dry_run: bool = False,
) -> None:
    args, odb_path, output_assignment = write_result_command(config, odb_file, output_file, output_type)
    print(f"[orfs-python] write {output_type} ODB_FILE={odb_path} {output_assignment}: {shlex.join(args)}")
    if dry_run:
        return
    output_key, output_path = output_assignment.split("=", 1)
    env = config.export_env()
    env["ODB_FILE"] = odb_path
    env[output_key] = output_path
    log_path = Path(config.get("LOG_DIR")) / f"py_write_{Path(output_path).stem}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as log:
        proc = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            log.write(line)
        rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, args)


def result_odb_files(config: FlowConfig) -> list[Path]:
    return sorted(Path(config.get("RESULTS_DIR")).glob("*.odb"))


def run_write_all_results(config: FlowConfig, output_type: str, *, dry_run: bool = False) -> None:
    odb_files = result_odb_files(config)
    if not odb_files:
        print(f"[orfs-python] write all {output_type}: no ODB files found in {config.get('RESULTS_DIR')}")
        return
    for odb_file in odb_files:
        suffix = ".def" if output_type == "def" else ".v"
        run_write_result(config, str(odb_file), str(odb_file) + suffix, output_type, dry_run=dry_run)


def run_handoff(config: FlowConfig, *, dry_run: bool = False) -> None:
    run_write_all_results(config, "def", dry_run=dry_run)
    run_write_all_results(config, "verilog", dry_run=dry_run)


def memory_report_commands(config: FlowConfig) -> list[list[str]]:
    results_dir = Path(config.get("RESULTS_DIR"))
    commands: list[list[str]] = []
    hierarchical = results_dir / "mem_hierarchical.json"
    if hierarchical.exists():
        commands.append([config.get("PYTHON_EXE"), str(config.flow_home / "scripts" / "mem_dump.py"), str(hierarchical)])
    commands.append([config.get("PYTHON_EXE"), str(config.flow_home / "scripts" / "mem_dump.py"), str(results_dir / "mem.json")])
    return commands


def run_memory_report(config: FlowConfig, *, dry_run: bool = False) -> None:
    for args in memory_report_commands(config):
        print(f"[orfs-python] memory: {shlex.join(args)}")
        if dry_run:
            continue
        subprocess.run(args, env=config.export_env(), check=True)


def elapsed_commands(config: FlowConfig, *, all_designs: bool = False) -> list[list[str]]:
    script = config.flow_home / "util" / "genElapsedTime.py"
    if all_designs:
        root = Path(config.get("WORK_HOME")) / "logs" / config.get("PLATFORM")
        log_dirs = [str(path) for path in sorted(root.glob("*/*/")) if path.is_dir()]
    else:
        log_dirs = [*shlex.split(config.get("BLOCK_LOG_FOLDERS", "")), config.get("LOG_DIR")]
    return [[config.get("PYTHON_EXE"), str(script), "-d", *log_dirs]]


def run_elapsed(config: FlowConfig, *, all_designs: bool = False, dry_run: bool = False) -> None:
    for args in elapsed_commands(config, all_designs=all_designs):
        print(f"[orfs-python] elapsed: {shlex.join(args)}")
        if dry_run:
            continue
        subprocess.run(args, env=config.export_env(), check=True)


def klayout_tech_commands(config: FlowConfig, *, wrap: bool = False) -> list[list[str]]:
    output = Path(config.get("OBJECTS_DIR")) / ("klayout_wrap.lyt" if wrap else "klayout.lyt")
    lef_files = [Path(config.get("OBJECTS_DIR")) / "klayout_tech.lef"]
    if wrap:
        lef_files.extend(_split_paths(config.get("WRAP_LEFS", "")))
        reference_dir = Path(config.get("OBJECTS_DIR")) / "def"
    else:
        lef_files.extend(_split_paths(config.get("SC_LEF", "")))
        lef_files.extend(_split_paths(config.get("ADDITIONAL_LEFS", "")))
        reference_dir = Path(config.get("RESULTS_DIR"))

    map_files = sorted((config.flow_home / "platforms" / config.get("PLATFORM")).glob("*map"))
    return [
        [
            config.get("PYTHON_EXE"),
            str(config.flow_home / "util" / "generate_klayout_tech.py"),
            "--template",
            config.get("KLAYOUT_TECH_FILE"),
            "--output",
            str(output),
            "--lef-files",
            *[str(path) for path in lef_files if str(path)],
            "--reference-dir",
            str(reference_dir),
            "--map-files",
            *[str(path) for path in map_files],
        ]
    ]


def run_klayout_tech_copy(config: FlowConfig, *, dry_run: bool = False) -> None:
    src = Path(config.get("TECH_LEF"))
    dst = Path(config.get("OBJECTS_DIR")) / "klayout_tech.lef"
    print(f"[orfs-python] klayout tech copy: {src} -> {dst}")
    if dry_run:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    copy2(src, dst)


def run_klayout_tech(config: FlowConfig, *, wrap: bool = False, dry_run: bool = False) -> None:
    for args in klayout_tech_commands(config, wrap=wrap):
        print(f"[orfs-python] klayout tech: {shlex.join(args)}")
        if dry_run:
            continue
        Path(config.get("OBJECTS_DIR")).mkdir(parents=True, exist_ok=True)
        subprocess.run(args, env=config.export_env(), check=True)


def klayout_view_command(config: FlowConfig, filename: str) -> list[str]:
    path = Path(filename)
    if not path.is_absolute():
        path = Path(config.get("RESULTS_DIR")) / path
    return [
        *_klayout_cmd(config),
        "-nn",
        str(Path(config.get("OBJECTS_DIR")) / "klayout.lyt"),
        str(path),
    ]


def run_klayout_view(config: FlowConfig, filename: str, *, dry_run: bool = False) -> None:
    args = klayout_view_command(config, filename)
    print(f"[orfs-python] klayout view: {shlex.join(args)}")
    if dry_run:
        return
    subprocess.run(args, env=config.export_env(), check=True)


def klayout_report_command(config: FlowConfig, report_type: str) -> list[str]:
    if report_type == "tr":
        return [
            *_klayout_cmd(config),
            "-rd",
            f"in_drc={Path(config.get('REPORTS_DIR')) / '5_route_drc.rpt'}",
            "-rd",
            f"in_def={Path(config.get('RESULTS_DIR')) / '5_route.def'}",
            "-rd",
            f"tech_file={Path(config.get('OBJECTS_DIR')) / 'klayout.lyt'}",
            "-rm",
            str(config.flow_home / "util" / "viewDrc.py"),
        ]
    if report_type == "guides":
        return [
            *_klayout_cmd(config),
            "-rd",
            f"in_guide={Path(config.get('RESULTS_DIR')) / 'route.guide'}",
            "-rd",
            f"in_def={Path(config.get('RESULTS_DIR')) / '5_route.def'}",
            "-rd",
            f"net_name={config.get('GUIDE_NET', '')}",
            "-rd",
            f"tech_file={Path(config.get('OBJECTS_DIR')) / 'klayout.lyt'}",
            "-rm",
            str(config.flow_home / "util" / "viewGuide.py"),
        ]
    raise ValueError("report_type must be one of tr or guides")


def run_klayout_report(config: FlowConfig, report_type: str, *, dry_run: bool = False) -> None:
    args = klayout_report_command(config, report_type)
    print(f"[orfs-python] klayout {report_type}: {shlex.join(args)}")
    if dry_run:
        return
    subprocess.run(args, env=config.export_env(), check=True)


def wrapped_gdsoas_commands(config: FlowConfig) -> list[tuple[list[str], Path]]:
    commands: list[tuple[list[str], Path]] = []
    for output in _split_paths(config.get("WRAPPED_GDSOAS", "")):
        stem = output.stem
        stream_ext = config.get("STREAM_SYSTEM_EXT", "gds") or output.suffix.lstrip(".")
        if stem.endswith("_mod"):
            design_name = stem[:-4]
        else:
            design_name = stem
        in_def = Path(config.get("OBJECTS_DIR")) / "def" / f"{stem}.def"
        args = _klayout_def2stream_base(config, log_name=f"6_merge_{stem}.log") + [
            "-rd",
            f"design_name={design_name}",
            "-rd",
            f"in_def={in_def}",
            "-rd",
            f"in_files={config.get('ADDITIONAL_GDSOAS', '')}",
            "-rd",
            f"config_file={config.get('FILL_CONFIG', '')}",
            "-rd",
            "seal_file=",
            "-rd",
            f"out_file={output}",
            "-rd",
            f"tech_file={Path(config.get('OBJECTS_DIR')) / 'klayout_wrap.lyt'}",
            "-rd",
            f"layer_map={config.get('GDS_LAYER_MAP', '')}",
            "-r",
            str(config.flow_home / "util" / "def2stream.py"),
        ]
        if output.suffix.lstrip(".") != stream_ext:
            raise ValueError(f"wrapped stream output {output} does not match STREAM_SYSTEM_EXT={stream_ext}")
        commands.append((args, output))
    return commands


def gds_merge_command(config: FlowConfig) -> list[str]:
    return _klayout_def2stream_base(config, log_name="6_1_merge.log") + [
        "-rd",
        f"design_name={config.get('DESIGN_NAME')}",
        "-rd",
        f"in_def={Path(config.get('RESULTS_DIR')) / '6_final.def'}",
        "-rd",
        f"in_files={' '.join(_stream_inputs(config))}",
        "-rd",
        f"seal_file={config.get('SEAL_GDSOAS', '')}",
        "-rd",
        f"out_file={config.get('GDS_MERGED_FILE')}",
        "-rd",
        f"tech_file={Path(config.get('OBJECTS_DIR')) / 'klayout.lyt'}",
        "-rd",
        f"layer_map={config.get('GDS_LAYER_MAP', '')}",
        "-r",
        str(config.flow_home / "util" / "def2stream.py"),
    ]


def run_gds(config: FlowConfig, *, dry_run: bool = False) -> None:
    run_klayout_tech_copy(config, dry_run=dry_run)
    run_klayout_tech(config, dry_run=dry_run)
    run_klayout_tech(config, wrap=True, dry_run=dry_run)
    for args, output in wrapped_gdsoas_commands(config):
        print(f"[orfs-python] wrapped stream {output}: {shlex.join(args)}")
        if not dry_run:
            _run_command(args, env=config.export_env())
    args = gds_merge_command(config)
    print(f"[orfs-python] gds merge: {shlex.join(args)}")
    if dry_run:
        print(f"[orfs-python] copy gds: {config.get('GDS_MERGED_FILE')} -> {config.get('GDS_FINAL_FILE')}")
        return
    _run_command(args, env=config.export_env())
    final = Path(config.get("GDS_FINAL_FILE"))
    final.parent.mkdir(parents=True, exist_ok=True)
    copy2(config.get("GDS_MERGED_FILE"), final)


def drc_command(config: FlowConfig) -> list[str]:
    return _run_command_wrapper(config, log_name="6_drc.log") + [
        *_klayout_cmd(config),
        "-zz",
        "-rd",
        f"in_gds={config.get('GDS_FINAL_FILE')}",
        "-rd",
        f"report_file={(Path(config.get('REPORTS_DIR')) / '6_drc.lyrdb').resolve()}",
        "-r",
        config.get("KLAYOUT_DRC_FILE"),
    ]


def run_drc(config: FlowConfig, *, dry_run: bool = False) -> None:
    report = Path(config.get("REPORTS_DIR")) / "6_drc.lyrdb"
    ruledeck = config.get("KLAYOUT_DRC_FILE")
    if not ruledeck:
        print(f"[orfs-python] drc unsupported: write {report}")
        if not dry_run:
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text("DRC not supported on this platform\n")
        return
    args = drc_command(config)
    print(f"[orfs-python] drc: {shlex.join(args)}")
    if dry_run:
        print(f"[orfs-python] drc count: {report} -> {Path(config.get('REPORTS_DIR')) / '6_drc_count.rpt'}")
        return
    _run_command(args, env=config.export_env())
    count = report.read_text(errors="ignore").count("<value>") if report.exists() else 0
    count_report = Path(config.get("REPORTS_DIR")) / "6_drc_count.rpt"
    count_report.parent.mkdir(parents=True, exist_ok=True)
    count_report.write_text(f"{count}\n")


def concat_cdl_command(config: FlowConfig) -> tuple[list[Path], Path]:
    inputs = [Path(config.get("RESULTS_DIR")) / "6_final.cdl"]
    inputs.extend(_split_paths(config.get("CDL_FILE", "")))
    inputs.extend(_split_paths(config.get("CDL_FILES", "")))
    return inputs, Path(config.get("OBJECTS_DIR")) / "6_final_concat.cdl"


def run_concat_cdl(config: FlowConfig, *, dry_run: bool = False) -> None:
    inputs, output = concat_cdl_command(config)
    print(f"[orfs-python] concat cdl: {' '.join(str(path) for path in inputs)} -> {output}")
    if dry_run:
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w") as dst:
        for src in inputs:
            if not src.exists():
                raise FileNotFoundError(src)
            text = src.read_text()
            dst.write(text)
            if not text.endswith("\n"):
                dst.write("\n")


def lvs_command(config: FlowConfig) -> list[str]:
    return _run_command_wrapper(config, log_name="6_lvs.log") + [
        *_klayout_cmd(config),
        "-b",
        "-rd",
        f"in_gds={config.get('GDS_FINAL_FILE')}",
        "-rd",
        f"cdl_file={(Path(config.get('OBJECTS_DIR')) / '6_final_concat.cdl').resolve()}",
        "-rd",
        f"report_file={(Path(config.get('RESULTS_DIR')) / '6_lvs.lvsdb').resolve()}",
        "-r",
        config.get("KLAYOUT_LVS_FILE"),
    ]


def run_lvs(config: FlowConfig, *, dry_run: bool = False) -> None:
    report = Path(config.get("RESULTS_DIR")) / "6_lvs.lvsdb"
    ruledeck = config.get("KLAYOUT_LVS_FILE")
    if not ruledeck:
        print(f"[orfs-python] lvs unsupported: write {report}")
        if not dry_run:
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text("LVS not supported on this platform\n")
        return
    run_concat_cdl(config, dry_run=dry_run)
    args = lvs_command(config)
    print(f"[orfs-python] lvs: {shlex.join(args)}")
    if dry_run:
        return
    _run_command(args, env=config.export_env())


def metadata_generate_command(config: FlowConfig, *, autotuner: bool = False) -> tuple[list[str], Path]:
    output = (
        Path(config.get("DESIGN_DIR")) / f"metadata-{config.get('FLOW_VARIANT')}-at.json"
        if autotuner
        else Path(config.get("REPORTS_DIR")) / "metadata.json"
    )
    args = [
        config.get("PYTHON_EXE"),
        str(config.flow_home / "util" / "genMetrics.py"),
        "-d",
        config.get("DESIGN_NICKNAME"),
        "-p",
        config.get("PLATFORM"),
        "-v",
        config.get("FLOW_VARIANT"),
        "--logs",
        config.get("LOG_DIR"),
        "--reports",
        config.get("REPORTS_DIR"),
        "--results",
        config.get("RESULTS_DIR"),
        "-o",
        str(output),
    ]
    if autotuner:
        args.append("-x")
    return args, output


def run_metadata_generate(config: FlowConfig, *, autotuner: bool = False, dry_run: bool = False) -> None:
    args, output = metadata_generate_command(config, autotuner=autotuner)
    log_name = "metadata-autotuner.log" if autotuner else "metadata-generate.log"
    log_path = Path(config.get("REPORTS_DIR")) / log_name
    print(f"[orfs-python] metadata generate {output}: {shlex.join(args)}")
    if dry_run:
        return
    Path(config.get("REPORTS_DIR")).mkdir(parents=True, exist_ok=True)
    if not autotuner:
        (Path(config.get("REPORTS_DIR")) / "design-dir.txt").write_text(config.get("DESIGN_DIR") + "\n")
    _run_logged(args, log_path, env=config.export_env())


def metadata_check_command(config: FlowConfig) -> list[str]:
    return [
        config.get("PYTHON_EXE"),
        str(config.flow_home / "util" / "checkMetadata.py"),
        "-m",
        str(Path(config.get("REPORTS_DIR")) / "metadata.json"),
        "-r",
        config.get("RULES_JSON"),
    ]


def run_metadata_check(config: FlowConfig, *, dry_run: bool = False) -> None:
    args = metadata_check_command(config)
    log_path = Path(config.get("REPORTS_DIR")) / "metadata-check.log"
    print(f"[orfs-python] metadata check: {shlex.join(args)}")
    if dry_run:
        return
    _run_logged(args, log_path, env=config.export_env())


def run_metadata(config: FlowConfig, *, dry_run: bool = False) -> None:
    run_stages(config, ["finish"], dry_run=dry_run)
    run_metadata_generate(config, dry_run=dry_run)
    run_metadata_check(config, dry_run=dry_run)


def block_configs(config: FlowConfig) -> list[tuple[str, Path, dict[str, str]]]:
    blocks = config.words("BLOCKS")
    if not blocks:
        return []
    parent_dir = config.design_config.parent
    inherited = _block_inherited_overrides(config)
    configs: list[tuple[str, Path, dict[str, str]]] = []
    for block in blocks:
        unique = parent_dir / block / "config.mk"
        if unique.exists():
            overrides = dict(inherited)
            overrides.setdefault("CORNERS", "")
            overrides.setdefault("ORFS_ABSTRACT_READ_SPEF", "0")
            overrides.setdefault("ORFS_ABSTRACT_SKIP_TIMING_MODEL", "1")
            configs.append((block, unique, overrides))
            continue
        shared = parent_dir / "block.mk"
        if not shared.exists():
            raise FileNotFoundError(f"BLOCKS entry {block!r} has neither {unique} nor {shared}")
        overrides = dict(inherited)
        overrides["DESIGN_NAME"] = block
        overrides["DESIGN_NICKNAME"] = f"{config.get('DESIGN_NICKNAME')}_{block}"
        overrides.setdefault("CORNERS", "")
        overrides.setdefault("ORFS_ABSTRACT_READ_SPEF", "0")
        overrides.setdefault("ORFS_ABSTRACT_SKIP_TIMING_MODEL", "1")
        configs.append((block, shared, overrides))
    return configs


def run_build_macros(config: FlowConfig, *, dry_run: bool = False) -> None:
    configs = block_configs(config)
    if not configs:
        print("[orfs-python] build_macros: no BLOCKS defined")
        return
    for block, config_path, overrides in configs:
        block_config = load_flow_config(config_path, overrides=overrides)
        print(
            "[orfs-python] build macro "
            f"{block}: DESIGN_CONFIG={config_path} RESULTS_DIR={block_config.get('RESULTS_DIR')}"
        )
        run_stages(block_config, ["generate_abstract"], dry_run=dry_run)
        _ensure_block_corner_libs(block_config, config.words("CORNERS"), dry_run=dry_run)


def update_metadata(config: FlowConfig, *, dry_run: bool = False) -> None:
    src = Path(config.get("REPORTS_DIR")) / "metadata.json"
    dst = Path(config.get("DESIGN_DIR")) / f"metadata-{config.get('FLOW_VARIANT')}-ok.json"
    print(f"[orfs-python] update metadata: {src} -> {dst}")
    if dry_run:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    copy2(src, dst)


def rule_update_command(config: FlowConfig, *, force: bool = False) -> list[str]:
    args = [
        config.get("PYTHON_EXE"),
        str(config.flow_home / "util" / "genRuleFile.py"),
        "--rules",
        config.get("RULES_JSON"),
        "--new-rules",
        str(Path(config.get("REPORTS_DIR")) / "rules.json"),
        "--reference",
        str(Path(config.get("REPORTS_DIR")) / "metadata.json"),
        "--variant",
        config.get("FLOW_VARIANT"),
    ]
    if force:
        args.append("--update")
    else:
        args.extend(["--failing", "--tighten"])
    return args


def run_update_rules(config: FlowConfig, *, force: bool = False, dry_run: bool = False) -> None:
    args = rule_update_command(config, force=force)
    print(f"[orfs-python] update rules: {shlex.join(args)}")
    src = Path(config.get("REPORTS_DIR")) / "rules.json"
    dst = Path(config.get("RULES_JSON"))
    if dry_run:
        print(f"[orfs-python] copy rules: {src} -> {dst}")
        return
    Path(config.get("REPORTS_DIR")).mkdir(parents=True, exist_ok=True)
    subprocess.run(args, env=config.export_env(), check=True)
    dst.parent.mkdir(parents=True, exist_ok=True)
    copy2(src, dst)


def openroad_script_command(config: FlowConfig, script: str | Path, *, log_name: str | None = None) -> list[str]:
    script_path = Path(script)
    if script_path.suffix == ".tcl":
        script_path = _script_pair_path(config, script_path)
    args = [
        config.get("OPENROAD_EXE"),
        "-exit",
        *shlex.split(config.get("OPENROAD_ARGS")),
    ]
    if script_path.suffix == ".py":
        args.extend(
            [
                "-python",
                str(config.flow_home / "python" / "orfs" / "script_entry.py"),
                str(script_path),
            ]
        )
    else:
        args.append(str(script_path))
    if log_name:
        return _run_command_wrapper(config, log_name=log_name) + args
    return args


def rc_csv_command(config: FlowConfig, kind: str) -> list[str]:
    if kind not in {"net", "segment"}:
        raise ValueError("RC CSV kind must be net or segment")
    net_rc_mode = config.get("ORFS_WRITE_NET_RC_MODE", "auto").strip().lower()
    if net_rc_mode not in {"auto", "python", "tcl"}:
        raise ValueError("ORFS_WRITE_NET_RC_MODE must be one of auto, python, or tcl")
    if kind == "net" and net_rc_mode == "tcl":
        script = config.flow_home / "util" / "write_net_rc_script.tcl"
        args = [
            config.get("OPENROAD_EXE"),
            "-exit",
            *shlex.split(config.get("OPENROAD_ARGS")),
            str(script),
        ]
        return _run_command_wrapper(config, log_name="6_write_net_rc.log") + args
    if kind == "net":
        stage_name = "write_net_rc"
        log_name = "6_write_net_rc.log"
    else:
        stage_name = "write_segment_rc"
        log_name = "6_write_segment_rc.log"
    if kind in {"net", "segment"}:
        script = config.flow_home / "python" / "orfs" / "stage_entry.py"
        args = [
            config.get("OPENROAD_EXE"),
            "-exit",
            *shlex.split(config.get("OPENROAD_ARGS")),
            "-python",
            str(script),
            stage_name,
        ]
        return _run_command_wrapper(config, log_name=log_name) + args
    raise AssertionError("unreachable RC CSV kind")


def run_rc_csv(config: FlowConfig, kind: str, *, dry_run: bool = False) -> None:
    args = rc_csv_command(config, kind)
    print(f"[orfs-python] write {kind} rc: {shlex.join(args)}")
    if dry_run:
        return
    _run_command(args, env=config.export_env())


def correlate_rc_command(config: FlowConfig, files: list[str] | None = None) -> list[str]:
    rc_files = files or [str(Path(config.get("RESULTS_DIR")) / "6_net_rc.csv")]
    return [config.get("PYTHON_EXE"), str(config.flow_home / "util" / "correlateRC.py"), *rc_files]


def run_correlate_rc(config: FlowConfig, files: list[str] | None = None, *, dry_run: bool = False) -> None:
    args = correlate_rc_command(config, files)
    print(f"[orfs-python] correlate rc: {shlex.join(args)}")
    if dry_run:
        return
    subprocess.run(args, env=config.export_env(), check=True)


def view_cells_command(config: FlowConfig, *, mode: str = "gui") -> list[str]:
    if mode not in {"gui", "web"}:
        raise ValueError("view_cells mode must be gui or web")
    flag = "-gui" if mode == "gui" else "-web"
    script = _script_pair_path(config, config.flow_home / "scripts" / "view_cells.tcl")
    args = [config.get("OPENROAD_EXE"), flag, *shlex.split(config.get("OR_ARGS", ""))]
    if script.suffix == ".py":
        args.extend(["-python", str(config.flow_home / "python" / "orfs" / "script_entry.py"), str(script)])
    else:
        args.append(str(script))
    return args


def run_view_cells(config: FlowConfig, *, mode: str = "gui", dry_run: bool = False) -> None:
    args = view_cells_command(config, mode=mode)
    print(f"[orfs-python] view cells {mode}: {shlex.join(args)}")
    if dry_run:
        return
    subprocess.run(args, env=config.export_env(), check=True)


def _script_pair_path(config: FlowConfig, tcl_path: Path) -> Path:
    mode = config.get("ORFS_SCRIPT_MODE", "auto").strip().lower()
    if mode not in {"auto", "tcl", "python"}:
        raise ValueError("ORFS_SCRIPT_MODE must be one of auto, tcl, python")
    if mode == "tcl":
        return tcl_path
    py_path = tcl_path.with_suffix(".py")
    if py_path.exists():
        return py_path
    if mode == "python":
        raise FileNotFoundError(f"{tcl_path} has no Python wrapper {py_path}")
    return tcl_path


def command_shell_command(config: FlowConfig) -> list[str]:
    return [config.get("OPENROAD_EXE"), *shlex.split(config.get("OPENROAD_ARGS"))]


def run_command_shell(config: FlowConfig, *, dry_run: bool = False) -> None:
    args = command_shell_command(config)
    print(f"[orfs-python] command shell: {shlex.join(args)}")
    if dry_run:
        return
    subprocess.run(args, env=config.export_env(), check=True)


def bash_shell_command() -> list[str]:
    return ["bash", "--init-file", "<python-generated-orfs-rc>"]


def run_bash_shell(config: FlowConfig, *, dry_run: bool = False) -> None:
    args = bash_shell_command()
    print(f"[orfs-python] bash shell: {shlex.join(args)}")
    if dry_run:
        return
    with tempfile.TemporaryDirectory(prefix="orfs-bash-") as tmp:
        init_file = Path(tmp) / "bashrc"
        init_file.write_text("PS1='Python ORFS Environment \\w $ '\n")
        subprocess.run(["bash", "--init-file", str(init_file)], env=config.export_env(), check=True)


def convert_rve_command(config: FlowConfig) -> list[str]:
    return [
        *_klayout_cmd(config),
        "-z",
        "-rd",
        f"in_drc={config.get('DRC_FILE')}",
        "-rd",
        f"out_file={Path(config.get('REPORTS_DIR')) / 'drc.json'}",
        "-rm",
        str(config.flow_home / "util" / "convertDrc.py"),
    ]


def run_convert_rve(config: FlowConfig, *, dry_run: bool = False) -> None:
    if not config.get("DRC_FILE"):
        print("[orfs-python] convert rve: no DRC_FILE defined")
        return
    args = convert_rve_command(config)
    print(f"[orfs-python] convert rve: {shlex.join(args)}")
    if dry_run:
        return
    subprocess.run(args, env=config.export_env(), check=True)


def update_sdc_clocks(config: FlowConfig, *, dry_run: bool = False) -> None:
    src = Path(config.get("RESULTS_DIR")) / "updated_clks.sdc"
    dst = Path(config.get("SDC_FILE"))
    print(f"[orfs-python] update sdc clocks: {src} -> {dst}")
    if dry_run:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    copy2(src, dst)


def run_openroad_script_command(config: FlowConfig, script: str | Path) -> list[str]:
    script_path = Path(script)
    if script_path.suffix == ".tcl":
        script_path = _script_pair_path(config, script_path)
    args = [
        config.get("OPENROAD_EXE"),
        "-exit",
        *shlex.split(config.get("OPENROAD_ARGS")),
        "-no_splash",
    ]
    if script_path.suffix == ".py":
        args.extend(
            [
                "-python",
                str(config.flow_home / "python" / "orfs" / "script_entry.py"),
            ]
        )
    args.append(str(script_path))
    return args


def run_openroad_script(config: FlowConfig, script: str, *, dry_run: bool = False) -> None:
    args = run_openroad_script_command(config, script)
    log_path = Path(config.get("LOG_DIR")) / f"{config.get('RUN_LOG_NAME_STEM', 'run')}.log"
    print(f"[orfs-python] run OpenROAD script: {shlex.join(args)}")
    if dry_run:
        return
    _run_logged(args, log_path, env=config.export_env())


def run_yosys_command(config: FlowConfig, yosys_args: str | None = None, *, dry_run: bool = False) -> None:
    raw_args = yosys_args if yosys_args is not None else config.get("RUN_YOSYS_ARGS", "")
    if not raw_args.strip():
        raw_args = f"-c {config.flow_home / 'scripts' / 'yosys_keep.tcl'}"
    split_args = shlex.split(raw_args)
    if len(split_args) == 2 and split_args[0] == "-c":
        script = split_args[1]
        script_path = Path(script)
        if script_path.suffix == ".py":
            print(f"[orfs-python] run yosys Python entry: {script}")
            if dry_run:
                return
            _run_yosys_python_entry(config, script_path, "yosys.log")
            return
        print(f"[orfs-python] run yosys script: {script}")
        if dry_run:
            return
        run_yosys_script(config, script, "yosys.log")
        return
    args = [config.get("YOSYS_EXE"), *shlex.split(raw_args)]
    print(f"[orfs-python] run yosys: {shlex.join(args)}")
    if dry_run:
        return
    subprocess.run(args, env=config.export_env(), check=True)


def _run_yosys_python_entry(config: FlowConfig, script_path: Path, log_name: str) -> None:
    script_path = script_path.resolve()
    spec = importlib.util.spec_from_file_location(f"_orfs_run_yosys_{script_path.stem}", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load Yosys Python entry {script_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    run = getattr(module, "run", None)
    if run is None:
        raise RuntimeError(f"Yosys Python entry {script_path} does not define run(config, log_name=None)")
    run(config, log_name)


def clean(config: FlowConfig, targets: list[str], *, dry_run: bool = False) -> None:
    targets = targets or ["all"]
    for target in targets:
        _clean_one(config, target, dry_run=dry_run)


def _ensure_dirs(config: FlowConfig) -> None:
    for key in ("RESULTS_DIR", "LOG_DIR", "REPORTS_DIR", "OBJECTS_DIR"):
        Path(config.get(key)).mkdir(parents=True, exist_ok=True)


def _copy_stage(config: FlowConfig, stage: Stage, *, dry_run: bool) -> None:
    results_dir = Path(config.get("RESULTS_DIR"))
    for src_name, dst_name in stage.copies:
        src = results_dir / src_name
        dst = results_dir / dst_name
        print(f"[orfs-python] copy {stage.name}: {src} -> {dst}")
        if dry_run:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        copy2(src, dst)


def _run_python_stage(config: FlowConfig, stage: Stage, *, dry_run: bool) -> None:
    print(f"[orfs-python] python {stage.name}: orfs.flow_stages.{stage.module}")
    if dry_run:
        return
    module = importlib.import_module(f"orfs.flow_stages.{stage.module}")
    module.run(config)


def _expand_targets(targets: list[str]) -> list[str]:
    expanded: list[str] = []
    for target in targets or ["all"]:
        expanded.extend(ALIASES.get(target, (target,)))
    return expanded


def _block_inherited_overrides(config: FlowConfig) -> dict[str, str]:
    keys = [
        "WORK_HOME",
        "FLOW_VARIANT",
        "OPENROAD_EXE",
        "OPENROAD_ARGS",
        "OR_ARGS",
        "NUM_CORES",
        "YOSYS_EXE",
        "YOSYS_FLAGS",
        "PYTHON_EXE",
        "ORFS_YOSYS_MODE",
        "ORFS_YOSYS_DIRECT_MODE",
        "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH",
        "ORFS_SCRIPT_MODE",
        "ORFS_SDC_MODE",
        "ABSTRACT_SOURCE",
        "ORFS_ABSTRACT_READ_SPEF",
        "ORFS_ABSTRACT_SKIP_TIMING_MODEL",
        "ORFS_ABSTRACT_WRITE_SCENES",
    ]
    overrides = {key: config.get(key) for key in keys if config.get(key, "") != ""}
    top_nickname = config.get("DESIGN_NICKNAME", "")
    if top_nickname:
        overrides.setdefault("TOP_DESIGN_NICKNAME", top_nickname)
    return overrides


def _ensure_block_corner_libs(block_config: FlowConfig, parent_corners: list[str], *, dry_run: bool) -> None:
    if not parent_corners:
        return
    results_dir = Path(block_config.get("RESULTS_DIR"))
    design = block_config.get("DESIGN_NAME")
    typ = results_dir / f"{design}_typ.lib"
    if not typ.exists() and not dry_run:
        raise FileNotFoundError(typ)
    for corner in parent_corners:
        dst = results_dir / f"{design}_{corner}.lib"
        if dst == typ:
            continue
        print(f"[orfs-python] block corner lib fallback: {typ} -> {dst}")
        if dry_run:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        _copy_liberty_with_library_name(typ, dst)


def _copy_liberty_with_library_name(src: Path, dst: Path) -> None:
    text = src.read_text()
    text = re.sub(r'library\s*\(\s*"[^"]+"\s*\)', f'library ("{dst.stem}")', text, count=1)
    dst.write_text(text)


def _result_path(config: FlowConfig, filename: str) -> Path:
    path = Path(filename)
    if path.is_absolute():
        return path
    return Path(config.get("RESULTS_DIR")) / path


def _split_paths(value: str) -> list[Path]:
    return [Path(item) for item in shlex.split(value) if item]


def _stream_inputs(config: FlowConfig) -> list[str]:
    inputs = [str(path) for path in _split_paths(config.get("GDSOAS_FILES", ""))]
    inputs.extend(str(path) for path in _split_paths(config.get("WRAPPED_GDSOAS", "")))
    return inputs


def _run_command_wrapper(config: FlowConfig, *, log_name: str) -> list[str]:
    return [
        config.get("PYTHON_EXE"),
        str(config.flow_home / "scripts" / "run_command.py"),
        "--log",
        str((Path(config.get("LOG_DIR")) / log_name).resolve()),
        "--tee",
        "--",
    ]


def _klayout_cmd(config: FlowConfig) -> list[str]:
    return shlex.split(config.get("KLAYOUT_CMD") or "klayout")


def _klayout_def2stream_base(config: FlowConfig, *, log_name: str) -> list[str]:
    return _run_command_wrapper(config, log_name=log_name) + [
        *_klayout_cmd(config),
        "-zz",
    ]


def _run_command(args: list[str], *, env: dict[str, str]) -> None:
    if "--log" in args:
        index = args.index("--log")
        if index + 1 < len(args):
            Path(args[index + 1]).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(args, env=env, check=True)


def _run_logged(args: list[str], log_path: Path, *, env: dict[str, str]) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as log:
        proc = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            log.write(line)
        rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, args)


def _clean_one(config: FlowConfig, target: str, *, dry_run: bool) -> None:
    results = Path(config.get("RESULTS_DIR"))
    reports = Path(config.get("REPORTS_DIR"))
    logs = Path(config.get("LOG_DIR"))
    objects = Path(config.get("OBJECTS_DIR"))
    patterns = {
        "synth": [
            (results, "1_*"),
            (results, "mem*.json"),
            (reports, "synth_*"),
            (logs, "1_*"),
            (results, "clock_period.txt"),
        ],
        "floorplan": [(results, "2_*"), (reports, "2_*"), (logs, "2_*")],
        "place": [(results, "3_*"), (reports, "3_*"), (logs, "3_*")],
        "cts": [(results, "4_*"), (reports, "4_*"), (logs, "4_*")],
        "route": [(results, "5_*"), (results, "route.guide"), (reports, "5_*"), (logs, "5_*")],
        "finish": [(results, "6_*"), (reports, "6_*"), (logs, "6_*")],
        "abstract": [(results, f"{config.get('DESIGN_NAME')}.lib"), (results, f"{config.get('DESIGN_NAME')}.lef")],
        "metadata": [(objects, "copyright.txt")],
    }
    if target == "all":
        for name in ("synth", "floorplan", "place", "cts", "route", "finish", "metadata", "abstract"):
            _clean_one(config, name, dry_run=dry_run)
        _remove_path(objects, dry_run=dry_run)
        return
    if target == "nuke":
        work = Path(config.get("WORK_HOME"))
        for name in ("results", "logs", "reports", "objects"):
            _remove_path(work / name, dry_run=dry_run)
        return
    if target not in patterns:
        raise ValueError(f"unknown clean target {target!r}")
    for base, pattern in patterns[target]:
        for path in base.glob(pattern):
            _remove_path(path, dry_run=dry_run)


def _remove_path(path: Path, *, dry_run: bool) -> None:
    print(f"[orfs-python] clean: {path}")
    if dry_run:
        return
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)
