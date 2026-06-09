# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import glob
from pathlib import Path


LIB_GROUPS = ("AO", "INVBUF", "OA", "SEQ", "SIMPLE")


def _set(env: dict[str, str], key: str, value) -> None:
    env[key] = str(value)


def _glob_words(pattern: Path) -> str:
    return " ".join(sorted(glob.glob(str(pattern))))


def _asap7_libs(env: dict[str, str], library: str, corner: str) -> str:
    lib_path = Path(env["PDK_ROOT"]) / env["PDK"] / "libs.ref" / library / "lib"
    return " ".join(str(lib_path / f"{library}_{name}_RVT_{corner}_nldm_201020.lib") for name in LIB_GROUPS)


def run(ctx):
    env = ctx.env
    pdk_root = Path(env["PDK_ROOT"]) / env["PDK"]
    sc = env["STD_CELL_LIBRARY"]
    sc_opt = env["STD_CELL_LIBRARY_OPT"]
    libs_ref = pdk_root / "libs.ref"
    libs_tech = pdk_root / "libs.tech"

    _set(env, "PROCESS", "7")
    _set(env, "DEF_UNITS_PER_MICRON", "1000")
    _set(env, "VDD_PIN", "VDD")
    _set(env, "GND_PIN", "VSS")
    _set(env, "STD_CELL_POWER_PINS", "VDD")
    _set(env, "STD_CELL_GROUND_PINS", "VSS")
    _set(env, "TECH_LEF", libs_ref / sc / "techlef" / "asap7_tech_1x_201209.lef")
    _set(env, "CELLS_LEF", _glob_words(libs_ref / sc / "lef" / "*.lef"))
    _set(env, "GDS_FILES", _glob_words(libs_ref / sc / "gds" / "*.gds"))
    _set(env, "STD_CELL_LIBRARY_CDL", libs_ref / sc / "cdl" / f"{sc}.cdl")
    _set(env, "GPIO_PADS_LEF", "")
    _set(env, "GPIO_PADS_VERILOG", "")
    _set(env, "TECH_LEF_OPT", libs_ref / sc_opt / "techlef" / f"{sc_opt}.tlef")
    _set(env, "CELLS_LEF_OPT", _glob_words(libs_ref / sc_opt / "lef" / "*.lef"))
    _set(env, "GDS_FILES_OPT", _glob_words(libs_ref / sc_opt / "gds" / "*.gds"))
    _set(env, "STD_CELL_LIBRARY_OPT_CDL", libs_ref / sc_opt / "cdl" / f"{sc_opt}.cdl")
    _set(env, "LIB_SLOWEST_OPT", _asap7_libs(env, sc_opt, "SS"))
    _set(env, "GPIO_PADS_LEF_CORE_SIDE", "")
    _set(env, "RUN_MAGIC", "false")
    _set(env, "RUN_KLAYOUT_XOR", "false")
    _set(env, "KLAYOUT_TECH", libs_tech / "klayout" / f"{env['PDK']}.lyt")
    _set(env, "KLAYOUT_PROPERTIES", libs_tech / "klayout" / f"{env['PDK']}.lyp")
    _set(env, "FP_TAPCELL_DIST", "25")
    _set(env, "TRACKS_INFO_FILE", "")
    _set(env, "TRACKS_INFO_FILE_PROCESSED", libs_tech / "openlane" / sc / "make_tracks.tcl")
    _set(env, "SYNTH_LATCH_MAP", libs_tech / "openlane" / sc / "cells_latch.v")
    _set(env, "TRISTATE_BUFFER_MAP", "")
    _set(env, "FULL_ADDER_MAP", libs_tech / "openlane" / sc / "cells_adders.v")
    _set(env, "RIPPLE_CARRY_ADDER_MAP", "")
    _set(env, "CARRY_SELECT_ADDER_MAP", "")
    _set(env, "NO_SYNTH_CELL_LIST", libs_tech / "openlane" / sc / "no_synth.cells")
    _set(env, "DRC_EXCLUDE_CELL_LIST", "")
    _set(env, "DRC_EXCLUDE_CELL_LIST_OPT", "")
    _set(env, "RCX_RULES", libs_tech / "openlane" / "rcx_patterns.rules")
    _set(env, "VIAS_RC", "V1 1.00E-02, V2 1.00E-02, V3 1.00E-02, V4 1.00E-02, V5 1.00E-02, V6 1.00E-02, V7 1.00E-02, V8 1.00E-02, V9 1.00E-02")
    _set(env, "LAYERS_RC", "M1 1.1368e-01 1.3889e-01, M2 1.3426e-01 2.4222e-02, M3 1.2918e-01 2.4222e-02, M4 1.1396e-01 1.6778e-02, M5 1.3323e-01 1.4677e-02, M6 1.1575e-01 1.0371e-02, M7 1.3293e-01 9.6720e-03, M8 1.1822e-01 7.4310e-03, M9 1.3497e-01 6.8740e-03")
    _set(env, "FP_PDN_RAILS_LAYER", "met1")
    _set(env, "FP_PDN_LOWER_LAYER", "met4")
    _set(env, "FP_PDN_UPPER_LAYER", "met5")
    _set(env, "FP_PDN_RAIL_OFFSET", "0")
    _set(env, "FP_PDN_VWIDTH", "1.6")
    _set(env, "FP_PDN_HWIDTH", "1.6")
    _set(env, "FP_PDN_VSPACING", "1.7")
    _set(env, "FP_PDN_HSPACING", "1.7")
    _set(env, "FP_PDN_CORE_RING_VWIDTH", "1.6")
    _set(env, "FP_PDN_CORE_RING_HWIDTH", "1.6")
    _set(env, "FP_PDN_CORE_RING_VSPACING", "1.7")
    _set(env, "FP_PDN_CORE_RING_HSPACING", "1.7")
    _set(env, "FP_PDN_CORE_RING_VOFFSET", "6")
    _set(env, "FP_PDN_CORE_RING_HOFFSET", "6")
    _set(env, "MACRO_BLOCKAGES_LAYER", "li1 met1 met2 met3 met4")
    _set(env, "WIRE_RC_LAYER", "M3")
    _set(env, "DATA_WIRE_RC_LAYER", "M3")
    _set(env, "CLOCK_WIRE_RC_LAYER", "M3")
    _set(env, "FP_IO_HLAYER", "M4")
    _set(env, "FP_IO_VLAYER", "M5")
    _set(env, "GLB_RT_LAYER_ADJUSTMENTS", "0.5,0.5,0.5,0.5,0.5,0.5")
    _set(env, "RT_MIN_LAYER", "M2")
    _set(env, "RT_MAX_LAYER", "M7")
    _set(env, "FP_IO_MIN_DISTANCE", "")
    _set(env, "DIODE_INSERTION_STRATEGY", "0")
