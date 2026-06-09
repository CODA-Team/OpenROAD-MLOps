# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import math
import re
import fnmatch
import shlex
from pathlib import Path
from shutil import copy2

import openroad as ord

from .compat import run_env_script_pair, run_script_path_pair, source_tcl_file
from .sdc import read_sdc_file


PHYSICAL_ONLY_TYPE_PATTERNS = (
    "COVER",
    "COVER_BUMP",
    "RING",
    "PAD_SPACER",
    "CORE_FEEDTHROUGH",
    "CORE_SPACER",
    "CORE_ANTENNACELL",
    "CORE_WELLTAP",
    "ENDCAP*",
)


def env_flag(env: dict[str, str], key: str) -> bool:
    return env.get(key, "").strip().lower() not in {"", "0", "false", "no", "off"}


def env_words(env: dict[str, str], key: str) -> list[str]:
    return env.get(key, "").split()


def env_float(env: dict[str, str], key: str, default: float = 0.0) -> float:
    value = env.get(key, "").strip()
    return default if value == "" else float(value)


def env_int(env: dict[str, str], key: str, default: int = 0) -> int:
    value = env.get(key, "").strip()
    return default if value == "" else int(float(value))


def env_tcl_args_kwargs(env: dict[str, str], key: str, spec: dict[str, tuple[str | None, str, bool]]) -> dict:
    value = env.get(key, "").strip()
    if not value:
        return {}
    return tcl_args_kwargs(shlex.split(value), key, spec)


def tcl_args_kwargs(tokens: list[str], label: str, spec: dict[str, tuple[str | None, str, bool]]) -> dict:
    kwargs = {}
    index = 0
    while index < len(tokens):
        flag = tokens[index]
        if flag not in spec:
            raise NotImplementedError(f"{label}: direct Python does not support Tcl option {flag}")
        key, kind, has_value = spec[flag]
        if has_value:
            value, index = _read_tcl_arg_value(tokens, index, label, flag)
            converted = _convert_tcl_arg_value(value, kind, label, flag)
        else:
            converted = True
            index += 1
        if key is not None:
            if kind.endswith("_list"):
                kwargs.setdefault(key, []).append(converted)
            else:
                kwargs[key] = converted
    return kwargs


def _read_tcl_arg_value(tokens: list[str], index: int, label: str, flag: str) -> tuple[str, int]:
    if index + 1 >= len(tokens):
        raise ValueError(f"{label}: missing value after {flag}")
    parts = [tokens[index + 1]]
    next_index = index + 2
    if parts[0].startswith("{") and not parts[0].endswith("}"):
        while next_index < len(tokens):
            parts.append(tokens[next_index])
            next_index += 1
            if parts[-1].endswith("}"):
                break
    value = " ".join(parts)
    if value.startswith("{") and value.endswith("}"):
        value = value[1:-1]
    return value, next_index


def _convert_tcl_arg_value(value: str, kind: str, label: str, flag: str):
    if kind == "str":
        return value
    if kind == "str_list":
        return value
    if kind == "int":
        return int(float(value))
    if kind == "float":
        return float(value)
    if kind == "bool":
        return value.strip().lower() not in {"", "0", "false", "no"}
    if kind == "int_pair":
        parts = value.split()
        if len(parts) == 1:
            return int(float(parts[0]))
        if len(parts) == 2:
            return int(float(parts[0])), int(float(parts[1]))
        raise ValueError(f"{label}: {flag} expects one integer or a two-integer list")
    if kind == "raw":
        return value
    raise ValueError(f"{label}: internal parser has unknown type {kind!r} for {flag}")


BUFFER_PORTS_ARGS_SPEC = {
    "-inputs": ("inputs", "bool", False),
    "-outputs": ("outputs", "bool", False),
    "-buffer_cell": ("buffer_cell", "str", True),
    "-max_utilization": ("max_utilization", "float", True),
    "-verbose": ("verbose", "bool", False),
}

GLOBAL_PLACEMENT_ARGS_SPEC = {
    "-skip_initial_place": ("skip_initial_place", "bool", False),
    "-force_center_initial_place": ("force_center_initial_place", "bool", False),
    "-skip_nesterov_place": ("skip_nesterov_place", "bool", False),
    "-timing_driven": ("timing_driven", "bool", False),
    "-routability_driven": ("routability_driven", "bool", False),
    "-routability_use_grt": ("routability_use_grt", "bool", False),
    "-incremental": ("incremental", "bool", False),
    "-skip_io": ("skip_io", "bool", False),
    "-bin_grid_count": ("bin_grid_count", "int", True),
    "-density": ("density", "raw", True),
    "-init_density_penalty": ("init_density_penalty", "float", True),
    "-init_wirelength_coef": ("init_wirelength_coef", "float", True),
    "-min_phi_coef": ("min_phi_coef", "float", True),
    "-max_phi_coef": ("max_phi_coef", "float", True),
    "-reference_hpwl": ("reference_hpwl", "float", True),
    "-overflow": ("overflow", "float", True),
    "-initial_place_max_iter": ("initial_place_max_iter", "int", True),
    "-initial_place_max_fanout": ("initial_place_max_fanout", "int", True),
    "-routability_target_rc_metric": ("routability_target_rc_metric", "float", True),
    "-routability_check_overflow": ("routability_check_overflow", "float", True),
    "-routability_snapshot_overflow": ("routability_snapshot_overflow", "float", True),
    "-routability_max_density": ("routability_max_density", "float", True),
    "-routability_inflation_ratio_coef": ("routability_inflation_ratio_coef", "float", True),
    "-routability_max_inflation_ratio": ("routability_max_inflation_ratio", "float", True),
    "-routability_rc_coefficients": ("routability_rc_coefficients", "raw", True),
    "-keep_resize_below_overflow": ("keep_resize_below_overflow", "float", True),
    "-timing_driven_net_reweight_overflow": ("timing_driven_net_reweight_overflow", "raw", True),
    "-timing_driven_net_weight_max": ("timing_driven_net_weight_max", "float", True),
    "-pad_left": ("pad_left", "int", True),
    "-pad_right": ("pad_right", "int", True),
    "-disable_revert_if_diverge": ("disable_revert_if_diverge", "bool", False),
    "-disable_pin_density_adjust": ("disable_pin_density_adjust", "bool", False),
    "-enable_routing_congestion": ("enable_routing_congestion", "bool", False),
}

PLACE_PINS_ARGS_SPEC = {
    "-hor_layers": ("hor_layers", "str", True),
    "-ver_layers": ("ver_layers", "str", True),
    "-corner_avoidance": ("corner_avoidance", "float", True),
    "-min_distance": ("min_distance", "float", True),
    "-min_distance_in_tracks": ("min_distance_in_tracks", "bool", False),
    "-exclude": ("exclude", "str_list", True),
    "-group_pins": ("group_pins", "str_list", True),
    "-write_pin_placement": ("write_pin_placement_file", "str", True),
    "-placed_status": ("placed_status", "bool", False),
}

DETAIL_PLACEMENT_ARGS_SPEC = {
    "-max_displacement": ("max_displacement", "int_pair", True),
    "-report_file_name": ("report_file_name", "str", True),
    "-incremental": ("incremental", "bool", False),
    "-use_negotiation": ("use_negotiation", "bool", False),
    "-abacus": ("run_abacus", "bool", False),
    "-disallow_one_site_gaps": (None, "bool", False),
}

CTS_ARGS_SPEC = {
    "-sink_clustering_enable": ("sink_clustering_enable", "bool", False),
    "-repair_clock_nets": ("repair_clock_nets", "bool", False),
    "-distance_between_buffers": ("distance_between_buffers", "float", True),
    "-sink_clustering_size": ("sink_clustering_size", "int", True),
    "-sink_clustering_max_diameter": ("sink_clustering_max_diameter", "float", True),
    "-buf_list": ("buf_list", "str", True),
    "-root_buf": ("root_buf", "str", True),
    "-clk_nets": ("clk_nets", "str", True),
    "-tree_buf": ("tree_buf", "str", True),
    "-branching_point_buffers_distance": ("branching_point_buffers_distance", "float", True),
    "-clustering_exponent": ("clustering_exponent", "int", True),
    "-clustering_unbalance_ratio": ("clustering_unbalance_ratio", "float", True),
    "-sink_clustering_levels": ("sink_clustering_levels", "int", True),
    "-num_static_layers": ("num_static_layers", "int", True),
    "-sink_clustering_buffer": ("sink_clustering_buffer", "str", True),
    "-apply_ndr": ("apply_ndr", "bool", True),
}

CLUSTER_FLOPS_ARGS_SPEC = {
    "-tray_weight": ("tray_weight", "float", True),
    "-timing_weight": ("timing_weight", "float", True),
    "-max_split_size": ("max_split_size", "int", True),
    "-num_paths": ("num_paths", "int", True),
}

PIN_ACCESS_ARGS_SPEC = {
    "-db_process_node": ("db_process_node", "str", True),
    "-bottom_routing_layer": ("bottom_routing_layer", "str", True),
    "-top_routing_layer": ("top_routing_layer", "str", True),
    "-via_access_layer": ("via_access_layer", "str", True),
    "-via_in_pin_bottom_layer": ("via_in_pin_bottom_layer", "str", True),
    "-via_in_pin_top_layer": ("via_in_pin_top_layer", "str", True),
    "-min_access_points": ("min_access_points", "int", True),
    "-verbose": ("verbose", "int", True),
    "-distributed": ("distributed", "bool", False),
    "-remote_host": ("remote_host", "str", True),
    "-remote_port": ("remote_port", "int", True),
    "-shared_volume": ("shared_volume", "str", True),
    "-cloud_size": ("cloud_size", "int", True),
}

GLOBAL_ROUTE_ARGS_SPEC = {
    "-guide_file": ("guide_file", "str", True),
    "-congestion_iterations": ("congestion_iterations", "int", True),
    "-congestion_report_file": ("congestion_report_file", "str", True),
    "-congestion_report_iter_step": ("congestion_report_iter_step", "int", True),
    "-grid_origin": ("grid_origin", "int_pair", True),
    "-critical_nets_percentage": ("critical_nets_percentage", "float", True),
    "-skip_large_fanout_nets": ("skip_large_fanout_nets", "int", True),
    "-allow_congestion": ("allow_congestion", "bool", False),
    "-snapshot_batched_width": ("snapshot_batched_width", "int", True),
    "-verbose": ("verbose", "bool", False),
    "-start_incremental": ("start_incremental", "bool", False),
    "-end_incremental": ("end_incremental", "bool", False),
    "-use_cugr": ("use_cugr", "bool", False),
    "-resistance_aware": ("resistance_aware", "bool", False),
    "-infinite_cap": ("infinite_cap", "bool", False),
}

DETAILED_ROUTE_ARGS_SPEC = {
    "-output_drc": ("output_drc", "str", True),
    "-output_maze": ("output_maze", "str", True),
    "-output_guide_coverage": ("output_guide_coverage", "str", True),
    "-db_process_node": ("db_process_node", "str", True),
    "-disable_via_gen": ("disable_via_gen", "bool", False),
    "-droute_end_iter": ("droute_end_iter", "int", True),
    "-via_in_pin_bottom_layer": ("via_in_pin_bottom_layer", "str", True),
    "-via_in_pin_top_layer": ("via_in_pin_top_layer", "str", True),
    "-via_access_layer": ("via_access_layer", "str", True),
    "-or_seed": ("or_seed", "int", True),
    "-or_k": ("or_k", "float", True),
    "-bottom_routing_layer": ("bottom_routing_layer", "str", True),
    "-top_routing_layer": ("top_routing_layer", "str", True),
    "-verbose": ("verbose", "int", True),
    "-distributed": ("distributed", "bool", False),
    "-remote_host": ("remote_host", "str", True),
    "-remote_port": ("remote_port", "int", True),
    "-shared_volume": ("shared_volume", "str", True),
    "-cloud_size": ("cloud_size", "int", True),
    "-clean_patches": ("clean_patches", "bool", False),
    "-no_pin_access": ("no_pin_access", "bool", False),
    "-single_step_dr": ("single_step_dr", "bool", False),
    "-min_access_points": ("min_access_points", "int", True),
    "-save_guide_updates": ("save_guide_updates", "bool", False),
    "-repair_pdn_vias": ("repair_pdn_vias", "str", True),
    "-drc_report_iter_step": ("drc_report_iter_step", "int", True),
}


def load_design(ctx, design_file: str, sdc_file: str) -> None:
    if ctx.design.getBlock() is not None:
        return
    design_path = ctx.results_dir / design_file
    sdc_path = ctx.results_dir / sdc_file
    read_liberties(ctx)
    if design_path.suffix == ".odb":
        ctx.design.readDb(str(design_path))
    elif design_path.suffix == ".v":
        read_lefs(ctx)
        ctx.design.readVerilog(str(design_path))
        ctx.design.link(ctx.env["DESIGN_NAME"])
    else:
        raise ValueError(f"unsupported design file {design_path}")
    read_sdc(ctx, sdc_path)
    apply_derate(ctx)
    apply_set_rc(ctx)


def open_design(ctx) -> Path:
    run_env_script_pair(ctx, "PLATFORM_TCL")
    gui_timing = env_flag(ctx.env, "GUI_TIMING")
    if gui_timing:
        read_liberties(ctx)

    def_file = ctx.env.get("DEF_FILE", "").strip()
    verilog_file = ctx.env.get("V_FILE", "").strip()
    odb_file = ctx.env.get("ODB_FILE", "").strip()

    if def_file:
        read_lefs(ctx)
        input_file = Path(def_file)
        ctx.design.readDef(str(input_file))
    elif verilog_file:
        read_lefs(ctx)
        input_file = Path(verilog_file)
        ctx.design.readVerilog(str(input_file))
        ctx.design.link(ctx.env["DESIGN_NAME"])
    elif odb_file:
        input_file = Path(odb_file)
        ctx.design.readDb(str(input_file))
    else:
        raise RuntimeError("One of DEF_FILE, V_FILE, or ODB_FILE must be set")

    if gui_timing:
        print("GUI_TIMING=1 reading timing, takes a little while for large designs...")
        read_timing_for_open(ctx, input_file)
    return input_file


def find_sdc_file(ctx, input_file: str | Path) -> tuple[int, Path | None]:
    input_path = Path(input_file)
    if not input_path.exists():
        input_path = ctx.results_dir / input_path
    input_path = input_path.resolve()
    match = re.search(r"/([0-9])_(([0-9])_)?", str(input_path))
    if not match:
        raise RuntimeError(f"Could not determine design stage from {input_file}")
    design_stage = int(match.group(1))

    exact_sdc = input_path.with_suffix(".sdc")
    if exact_sdc.exists():
        return design_stage, exact_sdc

    candidates = sorted(ctx.results_dir.glob("[1-9]_[1-9_A-Za-z]*.sdc"), key=lambda p: p.name, reverse=True)
    for sdc in candidates:
        if sdc.name <= exact_sdc.name:
            return design_stage, sdc.resolve()
    return design_stage, None


def read_timing_for_open(ctx, input_file: str | Path) -> None:
    design_stage, sdc_path = find_sdc_file(ctx, input_file)
    if sdc_path is None:
        sdc_path = Path(ctx.env["SDC_FILE"])
    read_sdc(ctx, sdc_path)
    apply_derate(ctx)
    apply_set_rc(ctx)

    if design_stage >= 4:
        ord.set_propagated_clock(ctx.design, ord.all_clocks(ctx.design))

    final_spef = ctx.results_dir / "6_final.spef"
    if design_stage >= 6 and final_spef.exists():
        read_sta_spef(ctx, final_spef)
    elif design_stage >= 5:
        try:
            ord.estimate_parasitics(ctx.design, global_routing=True)
        except Exception as exc:
            print(f"No global routing results available, skipping estimate_parasitics: {exc}")
    elif design_stage >= 3:
        ord.estimate_parasitics(ctx.design, placement=True)


def read_sdc(ctx, sdc_path: str | Path) -> None:
    mode = ctx.env.get("ORFS_SDC_MODE", "auto").strip().lower()
    if mode not in {"auto", "tcl", "python"}:
        raise ValueError("ORFS_SDC_MODE must be one of auto, tcl, python")
    if mode in {"auto", "tcl"}:
        source_tcl_file(ctx, sdc_path)
        return
    read_sdc_file(ctx.design, sdc_path)


def read_sta_spef(ctx, spef_path: str | Path) -> None:
    read_spef = getattr(ord, "read_sta_spef", None)
    if read_spef is not None:
        read_spef(ctx.design, filename=str(spef_path))
        return
    read_spef_py = getattr(ord, "read_sta_spef_py", None)
    if read_spef_py is not None:
        read_spef_py(
            str(spef_path),
            "",
            "",
            "",
            False,
            False,
            False,
            False,
            1.0,
            False,
        )
        return
    # Do not substitute ord.read_spef here: that facade routes to OpenRCX,
    # while ORFS timing annotation needs the OpenSTA read_spef binding.
    raise RuntimeError("read_sta_spef requires direct OpenROAD API read_sta_spef")


def read_lefs(ctx) -> None:
    ctx.tech.readLef(ctx.env["TECH_LEF"])
    ctx.tech.readLef(ctx.env["SC_LEF"])
    for lef in env_words(ctx.env, "ADDITIONAL_LEFS"):
        ctx.tech.readLef(lef)


def read_liberties(ctx) -> None:
    corners = env_words(ctx.env, "CORNERS")
    if corners:
        ord.define_corners(ctx.design, corners)
        for corner in corners:
            for lib in env_words(ctx.env, f"{corner.upper()}_LIB_FILES") or env_words(ctx.env, "LIB_FILES"):
                ctx.tech.readLiberty(lib)
    else:
        for lib in env_words(ctx.env, "LIB_FILES"):
            ctx.tech.readLiberty(lib)


def apply_derate(ctx) -> None:
    platform_derate = Path(ctx.env.get("PLATFORM_DIR", "")) / "derate.tcl"
    if platform_derate.exists():
        run_script_path_pair(ctx, platform_derate)


def apply_set_rc(ctx) -> None:
    run_env_script_pair(ctx, "PLATFORM_TCL")
    if ctx.env.get("LAYER_PARASITICS_FILE", "").strip():
        run_env_script_pair(ctx, "LAYER_PARASITICS_FILE")
        return
    if run_env_script_pair(ctx, "SET_RC_TCL"):
        return
    if run_env_script_pair(ctx, "RC_FILE"):
        return
    platform_set_rc = Path(ctx.env.get("PLATFORM_DIR", "")) / "setRC.tcl"
    if platform_set_rc.exists():
        run_script_path_pair(ctx, platform_set_rc)
        return
    platform = ctx.env.get("PLATFORM", "")
    if platform == "nangate45":
        data = [
            ("metal1", 5.4286e-03, 7.41819e-02),
            ("metal2", 3.70635e-03, 8.33611e-02),
            ("metal3", 3.57728e-03, 1.03981e-01),
            ("metal4", 1.47397e-03, 1.19150e-01),
            ("metal5", 1.49065e-03, 1.09256e-01),
            ("metal6", 1.50265e-03, 1.14168e-01),
            ("metal7", 2.64082e-04, 1.17491e-01),
            ("metal8", 1.89296e-04, 9.45346e-02),
            ("metal9", 3.42860e-05, 1.06091e-01),
            ("metal10", 3.86540e-05, 7.37095e-01),
        ]
        for layer, resistance, capacitance in data:
            ord.set_layer_rc(ctx.design, layer=layer, resistance=resistance, capacitance=capacitance)
        ord.set_wire_rc(ctx.design, signal=True, layer="metal3")
        ord.set_wire_rc(ctx.design, clock=True, layer="metal5")


def write_db(ctx, filename: str) -> None:
    Path(filename).parent.mkdir(parents=True, exist_ok=True)
    ctx.design.writeDb(str(Path(filename)))


def write_sdc(ctx, filename: str) -> None:
    Path(filename).parent.mkdir(parents=True, exist_ok=True)
    ord.write_sdc(ctx.design, str(Path(filename)), no_timestamp=True)


def _first_value(value):
    if isinstance(value, (list, tuple)):
        return value[0] if value else None
    return value


def _clock_sources(ctx, clock_name: str) -> list[str]:
    sources = ord.get_property(ctx.design, clock_name, "sources", object_type="clock", quiet=True)
    if sources is None:
        return []
    if isinstance(sources, str):
        return sources.split()
    return [str(source) for source in sources]


def _clock_period(ctx, clock_name: str) -> float:
    period = _first_value(ord.get_property(ctx.design, clock_name, "period", object_type="clock", quiet=True))
    if period is None:
        raise RuntimeError(f"Clock '{clock_name}' does not expose a period property")
    return float(period)


def write_ref_sdc(ctx) -> None:
    margin = 5.0
    clocks = list(ord.all_clocks(ctx.design))
    if not clocks:
        print("[WARNING FLW-0006] No clocks found.")
        return

    clock_name = str(clocks[0])
    period = _clock_period(ctx, clock_name)
    print(f"[INFO FLW-0007] clock {clock_name} period {period}")

    if len(clocks) != 1:
        print("[WARNING FLW-0010] more than one clock found. Skipping sdc update.")
        return

    slack = float(ord.report_worst_slack_metric(ctx.design))
    if not math.isfinite(slack) or slack >= 1.0e30:
        print("[WARNING FLW-0013] No constrained path found. Skipping sdc update.")
        return

    ref_period = (period - slack) * (1.0 - margin / 100.0)
    print(f"[INFO FLW-0008] Clock {clock_name} period {ref_period:.3f}")
    print(f"[INFO FLW-0009] Clock {clock_name} slack {slack:.3f}")

    sources = _clock_sources(ctx, clock_name)
    ord.create_clock_py(clock_name, ref_period, [], False, "", sources)
    ord.unset_propagated_clock(ctx.design, ord.all_clocks(ctx.design))
    write_sdc(ctx, str(ctx.results_dir / "updated_clks.sdc"))
    ord.create_clock_py(clock_name, period, [], False, "", sources)
    ord.set_propagated_clock(ctx.design, ord.all_clocks(ctx.design))

    endpoint_count = getattr(ord, "endpoint_count_py", None)
    if endpoint_count is not None:
        print(f"[INFO FLW-0011] Path endpoint path count {endpoint_count()}")


def write_def(ctx, filename: str) -> None:
    Path(filename).parent.mkdir(parents=True, exist_ok=True)
    ctx.design.writeDef(str(Path(filename)))


def write_verilog(ctx, filename: str, **kwargs) -> None:
    Path(filename).parent.mkdir(parents=True, exist_ok=True)
    ord.write_verilog(ctx.design, str(Path(filename)), **kwargs)


def delete_routing_obstructions(ctx) -> int:
    block = ctx.design.getBlock()
    if block is None:
        raise RuntimeError("delete_routing_obstructions requires a loaded OpenDB block")
    odb_module = _odb_module()
    obstructions = list(block.getObstructions())
    for obstruction in obstructions:
        odb_module.dbObstruction_destroy(obstruction)
    print(f"Deleted {len(obstructions)} routing obstructions")
    return len(obstructions)


def find_physical_only_masters(ctx) -> list[str]:
    db = ctx.tech.getDB()
    masters: list[str] = []
    for lib in db.getLibs():
        for master in lib.getMasters():
            name = master.getName()
            if _is_physical_only_master(master):
                masters.append(name)
                continue
            if not _has_liberty_cell(ctx, master):
                if not _has_signal_pins(master):
                    masters.append(name)
                else:
                    print(f"Warning: master {name} has signal pins but no liberty cell")
    return masters


def _odb_module():
    try:
        from openroad import odb as odb_module
    except ImportError:
        import odb as odb_module
    return odb_module


def _enum_text(value) -> str:
    if hasattr(value, "getString"):
        return value.getString()
    return str(value).split(".")[-1]


def _master_type(master) -> str:
    try:
        return _enum_text(master.getType())
    except AttributeError:
        return ""


def _is_physical_only_master(master) -> bool:
    master_type = _master_type(master)
    return any(fnmatch.fnmatchcase(master_type, pattern) for pattern in PHYSICAL_ONLY_TYPE_PATTERNS)


def _has_signal_pins(master) -> bool:
    for mterm in master.getMTerms():
        sig_type = _enum_text(mterm.getSigType())
        if sig_type not in {"POWER", "GROUND"}:
            return True
    return False


def _has_liberty_cell(ctx, master) -> bool:
    return bool(ord.get_lib_cells(ctx.design, f"*/{master.getName()}", quiet=True))


def copy_result(ctx, src_name: str, dst_name: str) -> None:
    src = ctx.results_dir / src_name
    dst = ctx.results_dir / dst_name
    dst.parent.mkdir(parents=True, exist_ok=True)
    copy2(src, dst)


def write_stage_db(ctx, name: str) -> None:
    if env_flag(ctx.env, "WRITE_ODB_AND_SDC_EACH_STAGE"):
        write_db(ctx, str(ctx.results_dir / name))


def write_stage_sdc(ctx, name: str) -> None:
    if env_flag(ctx.env, "WRITE_ODB_AND_SDC_EACH_STAGE"):
        write_sdc(ctx, str(ctx.results_dir / name))


def place_density(ctx) -> float:
    addon = ctx.env.get("PLACE_DENSITY_LB_ADDON", "").strip()
    if not addon:
        return env_float(ctx.env, "PLACE_DENSITY")
    pad = env_int(ctx.env, "CELL_PAD_IN_SITES_GLOBAL_PLACEMENT")
    get_uniform_density = getattr(ord, "get_global_placement_uniform_density", None)
    if get_uniform_density is None:
        raise RuntimeError(
            "PLACE_DENSITY_LB_ADDON requires openroad.get_global_placement_uniform_density; "
            "rebuild OpenROAD with the Python GPL facade or use the Tcl flow."
        )
    lower_bound = float(
        get_uniform_density(
            ctx.design,
            pad_left=pad,
            pad_right=pad,
        )
    )
    density = lower_bound + ((1.0 - lower_bound) * float(addon)) + 0.01
    if density > 1.0:
        raise ValueError(
            "Place density exceeds 1.0 "
            f"(PLACE_DENSITY_LB_ADDON={addon}, lower_bound={lower_bound})"
        )
    print(
        "Placement density is "
        f"{density}, computed from PLACE_DENSITY_LB_ADDON {addon} "
        f"and lower bound {lower_bound}"
    )
    return density


def apply_global_route_platform(ctx) -> None:
    if run_env_script_pair(ctx, "FASTROUTE_TCL"):
        return
    platform = ctx.env.get("PLATFORM", "")
    if platform == "nangate45":
        max_layer = ctx.env["MAX_ROUTING_LAYER"]
        ord.set_global_routing_layer_adjustment(ctx.design, "metal2-metal3", 0.5)
        ord.set_global_routing_layer_adjustment(ctx.design, f"metal4-{max_layer}", 0.25)
        ord.set_routing_layers(
            ctx.design,
            clock=f"{ctx.env['MIN_CLK_ROUTING_LAYER']}-{max_layer}",
            signal=f"{ctx.env['MIN_ROUTING_LAYER']}-{max_layer}",
        )
        return
    ord.set_global_routing_layer_adjustment(
        ctx.design,
        f"{ctx.env['MIN_ROUTING_LAYER']}-{ctx.env['MAX_ROUTING_LAYER']}",
        env_float(ctx.env, "ROUTING_LAYER_ADJUSTMENT", 1.0),
    )
    ord.set_routing_layers(
        ctx.design,
        signal=f"{ctx.env['MIN_ROUTING_LAYER']}-{ctx.env['MAX_ROUTING_LAYER']}",
    )


def repair_design_helper(ctx) -> None:
    ord.repair_design(
        ctx.design,
        cap_margin=env_float(ctx.env, "CAP_MARGIN"),
        slew_margin=env_float(ctx.env, "SLEW_MARGIN"),
        match_cell_footprint=env_flag(ctx.env, "MATCH_CELL_FOOTPRINT"),
        verbose=True,
    )


def repair_timing_helper(ctx, **overrides) -> None:
    kwargs = {
        "setup_margin": env_float(ctx.env, "SETUP_SLACK_MARGIN"),
        "hold_margin": env_float(ctx.env, "HOLD_SLACK_MARGIN"),
        "sequence": ctx.env.get("SETUP_MOVE_SEQUENCE", ""),
        "repair_tns": env_float(ctx.env, "TNS_END_PERCENT", 100.0),
        "skip_pin_swap": env_flag(ctx.env, "SKIP_PIN_SWAP"),
        "skip_gate_cloning": env_flag(ctx.env, "SKIP_GATE_CLONING"),
        "skip_buffer_removal": env_flag(ctx.env, "SKIP_BUFFER_REMOVAL"),
        "skip_last_gasp": env_flag(ctx.env, "SKIP_LAST_GASP"),
        "skip_vt_swap": env_flag(ctx.env, "SKIP_VT_SWAP"),
        "skip_crit_vt_swap": env_flag(ctx.env, "SKIP_CRIT_VT_SWAP"),
        "match_cell_footprint": env_flag(ctx.env, "MATCH_CELL_FOOTPRINT"),
        "verbose": True,
    }
    kwargs.update(overrides)
    ord.repair_timing(ctx.design, **kwargs)


def recover_power_helper(ctx) -> None:
    recover = env_float(ctx.env, "RECOVER_POWER")
    if recover == 0:
        return
    ord.repair_timing(
        ctx.design,
        recover_power=recover,
        match_cell_footprint=env_flag(ctx.env, "MATCH_CELL_FOOTPRINT"),
        verbose=True,
    )


def run_nangate45_tapcell(ctx) -> None:
    tap_mod = _tap_module()
    options = tap_mod.Options()
    master = ctx.tech.getDB().findMaster(ctx.env["TAP_CELL_NAME"])
    options.dist = ctx.design.micronToDBU(120)
    options.tapcell_master = master
    options.endcap_master = master
    ctx.design.getTapcell().run(options)


def run_platform_tapcell(ctx) -> None:
    if run_env_script_pair(ctx, "TAPCELL_TCL"):
        return
    if ctx.env.get("PLATFORM", "") == "nangate45":
        run_nangate45_tapcell(ctx)
    else:
        ord.cut_rows(ctx.design)


def run_nangate45_pdn(ctx) -> None:
    ord.add_global_connection(ctx.design, net_name="VDD", inst_pattern=".*", pin_pattern="^VDD$", power=True)
    ord.add_global_connection(ctx.design, net_name="VDD", inst_pattern=".*", pin_pattern="^VDDPE$")
    ord.add_global_connection(ctx.design, net_name="VDD", inst_pattern=".*", pin_pattern="^VDDCE$")
    ord.add_global_connection(ctx.design, net_name="VSS", inst_pattern=".*", pin_pattern="^VSS$", ground=True)
    ord.add_global_connection(ctx.design, net_name="VSS", inst_pattern=".*", pin_pattern="^VSSE$")
    ord.global_connect(ctx.design)
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="grid", voltage_domains="CORE")
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="metal1", width=0.17, pitch=2.4, offset=0, followpins=True)
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="metal4", width=0.48, pitch=28.0, offset=2)
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="metal7", width=1.40, pitch=15.0, offset=2)
    ord.add_pdn_connect(ctx.design, grid="grid", layers="metal1 metal4")
    ord.add_pdn_connect(ctx.design, grid="grid", layers="metal4 metal7")
    run_pdngen(ctx)


def run_pdngen(ctx, *, skip_trim: bool = False, dont_add_pins: bool = False, failed_via_report: str = "") -> None:
    pdngen = ctx.design.getPdnGen()
    pdngen.checkSetup()
    pdngen.buildGrids(not skip_trim)
    pdngen.writeToDb(not dont_add_pins, failed_via_report)
    pdngen.resetShapes()


def run_platform_pdn(ctx) -> None:
    if run_env_script_pair(ctx, "PDN_TCL"):
        run_pdngen(ctx)
        return
    if ctx.env.get("PLATFORM", "") != "nangate45":
        raise NotImplementedError("pure Python PDN platform config is currently implemented for nangate45")
    run_nangate45_pdn(ctx)


def _tap_module():
    try:
        from openroad import tap_py
        return tap_py
    except ImportError:
        pass
    try:
        import tap
        return tap
    except ImportError:
        from openroad import tap
        return tap


def run_make_tracks(ctx) -> None:
    if ctx.env.get("MAKE_TRACKS", "").strip():
        run_script_path_pair(ctx, ctx.env["MAKE_TRACKS"])
        return
    platform_tracks = Path(ctx.env.get("PLATFORM_DIR", "")) / "make_tracks.tcl"
    if platform_tracks.exists():
        run_script_path_pair(ctx, platform_tracks)
        return
    ord.make_tracks(ctx.design)


def run_footprint_script(ctx) -> bool:
    return run_env_script_pair(ctx, "FOOTPRINT_TCL")


def run_io_constraints(ctx) -> bool:
    return run_env_script_pair(ctx, "IO_CONSTRAINTS")


def run_macro_placement_script(ctx) -> bool:
    return run_env_script_pair(ctx, "MACRO_PLACEMENT_TCL")


def run_macro_wrappers(ctx) -> bool:
    return run_env_script_pair(ctx, "MACRO_WRAPPERS")
