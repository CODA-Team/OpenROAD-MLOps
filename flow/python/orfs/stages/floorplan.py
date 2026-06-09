# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "1_synth.odb", "1_synth.sdc")

    if ctx.env.get("FLOORPLAN_DEF", "").strip():
        ctx.design.readDef(ctx.env["FLOORPLAN_DEF"], floorplan_init=True)
    elif ctx.env.get("DIE_AREA", "").strip() and ctx.env.get("CORE_AREA", "").strip():
        ord.initialize_floorplan(
            ctx.design,
            die_area=ctx.env["DIE_AREA"],
            core_area=ctx.env["CORE_AREA"],
            site=ctx.env["PLACE_SITE"],
            additional_sites=ctx.env.get("ADDITIONAL_SITES") or None,
        )
    elif ctx.env.get("CORE_UTILIZATION", "").strip():
        ord.initialize_floorplan(
            ctx.design,
            utilization=ctx.env["CORE_UTILIZATION"],
            aspect_ratio=ctx.env.get("CORE_ASPECT_RATIO", "1.0"),
            core_space=ctx.env.get("CORE_MARGIN", "2.0"),
            site=ctx.env["PLACE_SITE"],
            additional_sites=ctx.env.get("ADDITIONAL_SITES") or None,
        )
    else:
        raise RuntimeError("No supported Python floorplan initialization variable is set")

    oh.run_make_tracks(ctx)
    oh.apply_global_route_platform(ctx)
    oh.run_footprint_script(ctx)

    if not oh.env_flag(ctx.env, "SKIP_REPAIR_TIE_FANOUT"):
        _repair_tie_fanout(ctx, "TIELO_CELL_AND_PORT")
        _repair_tie_fanout(ctx, "TIEHI_CELL_AND_PORT")

    if oh.env_flag(ctx.env, "REMOVE_ABC_BUFFERS"):
        ord.remove_buffers(ctx.design)
    else:
        oh.repair_timing_helper(
            ctx,
            setup=True,
            hold=False,
            skip_last_gasp=True,
            sequence="unbuffer,sizeup,swap,vt_swap",
        )

    oh.run_io_constraints(ctx)
    common.run_post_hook(ctx)
    common.write_db(ctx, "2_1_floorplan.odb")
    common.write_sdc(ctx, "2_1_floorplan.sdc")


def _repair_tie_fanout(ctx, key: str) -> None:
    parts = oh.env_words(ctx.env, key)
    if len(parts) != 2:
        return
    lib_port = None
    if hasattr(ord, "find_liberty_port_py"):
        lib_port = ord.find_liberty_port_py(f"{parts[0]}/{parts[1]}")
    if lib_port is None:
        lib_pins = ord.get_lib_pins(ctx.design, f"*/{parts[0]}/{parts[1]}")
        if lib_pins and hasattr(ord, "find_liberty_port_py"):
            lib_port = ord.find_liberty_port_py(lib_pins[0])
    if lib_port is None:
        return
    ord.repair_tie_fanout(
        ctx.design,
        lib_port,
        separation=oh.env_float(ctx.env, "TIE_SEPARATION"),
        verbose=True,
    )
