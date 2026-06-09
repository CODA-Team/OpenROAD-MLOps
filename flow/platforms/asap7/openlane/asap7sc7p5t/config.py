# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

from pathlib import Path


LIB_GROUPS = ("AO", "INVBUF", "OA", "SEQ", "SIMPLE")


def _set(env: dict[str, str], key: str, value) -> None:
    env[key] = str(value)


def run(ctx):
    env = ctx.env
    libs_ref = Path(env["PDK_ROOT"]) / env["PDK"] / "libs.ref" / env["STD_CELL_LIBRARY"]
    lib_path = libs_ref / "lib"
    fastest = [lib_path / f"asap7sc7p5t_{name}_RVT_FF_nldm_201020.lib" for name in LIB_GROUPS]
    typical = [lib_path / f"asap7sc7p5t_{name}_RVT_TT_nldm_201020.lib" for name in LIB_GROUPS]
    slowest = [lib_path / f"asap7sc7p5t_{name}_RVT_SS_nldm_201020.lib" for name in LIB_GROUPS]

    _set(env, "LIB_FASTEST", " ".join(str(path) for path in fastest))
    _set(env, "LIB_TYPICAL", " ".join(str(path) for path in typical))
    _set(env, "LIB_SLOWEST", " ".join(str(path) for path in slowest))
    _set(env, "LIB_SYNTH", env["LIB_TYPICAL"])
    _set(env, "LIB_RESIZER_OPT", env["LIB_SYNTH"])
    _set(env, "DFF_LIB_SYNTH", lib_path / "asap7sc7p5t_SEQ_RVT_TT_nldm_201020.lib")
    _set(env, "LIB_CTS", env["LIB_TYPICAL"])
    _set(env, "PLACE_SITE", "asap7sc7p5t")
    _set(env, "PLACE_SITE_WIDTH", "0.054")
    _set(env, "PLACE_SITE_HEIGHT", "0.270")
    _set(env, "FP_WELLTAP_CELL", "TAPCELL_ASAP7_75t_R")
    _set(env, "FP_ENDCAP_CELL", "TAPCELL_ASAP7_75t_R")
    _set(env, "SYNTH_DRIVING_CELL", "BUFx2_ASAP7_75t_R")
    _set(env, "SYNTH_DRIVING_CELL_PIN", "Y")
    _set(env, "SYNTH_CAP_LOAD", "4.61057")
    _set(env, "SYNTH_MIN_BUF_PORT", "BUFx2_ASAP7_75t_R A Y")
    _set(env, "SYNTH_TIEHI_PORT", "TIEHIx1_ASAP7_75t_R H")
    _set(env, "SYNTH_TIELO_PORT", "TIELOx1_ASAP7_75t_R L")
    _set(env, "CTS_ROOT_BUFFER", "BUFx4_ASAP7_75t_R")
    _set(env, "CELL_CLK_PORT", "CLK")
    _set(env, "PL_LIB", env["LIB_TYPICAL"])
    _set(env, "FILL_CELL", "FILLERxp5_ASAP7_75t_R")
    _set(env, "DECAP_CELL", "DECAPx1_ASAP7_75t_R")
    _set(env, "RE_BUFFER_CELL", "")
    _set(env, "CELL_PAD", "2")
    _set(env, "CELL_PAD_EXCLUDE", "")
    _set(env, "ROOT_CLK_BUFFER", "BUFx4_ASAP7_75t_R")
    _set(env, "CLK_BUFFER", "BUFx4_ASAP7_75t_R")
    _set(env, "CLK_BUFFER_INPUT", "A")
    _set(env, "CLK_BUFFER_OUTPUT", "Y")
    _set(env, "CTS_CLK_BUFFER_LIST", "BUFx4_ASAP7_75t_R")
    _set(env, "FP_PDN_RAIL_WIDTH", "0.48")
    _set(env, "CTS_MAX_CAP", "1474.56")
    _set(env, "DEFAULT_MAX_TRAN", "320")
    _set(
        env,
        "PDN_CFG",
        Path(env["PDK_ROOT"])
        / env["PDK"]
        / "libs.tech"
        / "openlane"
        / env["STD_CELL_LIBRARY"]
        / "grid_strategy-M1-M2-M5-M6.cfg",
    )
