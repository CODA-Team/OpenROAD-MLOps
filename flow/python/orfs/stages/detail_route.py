# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "5_1_grt.odb", "5_1_grt.sdc")
    if oh.env_flag(ctx.env, "SKIP_DETAILED_ROUTE"):
        common.write_db(ctx, "5_2_route.odb")
        common.skip_post_hook(ctx)
        return
    common.set_propagated_clocks(ctx)
    route_kwargs = _detailed_route_kwargs(ctx)
    ord.detailed_route(ctx.design, **route_kwargs)
    if not oh.env_flag(ctx.env, "SKIP_ANTENNA_REPAIR_POST_DRT") and ctx.env.get("MAX_REPAIR_ANTENNAS_ITER_DRT", "").strip():
        for _ in range(oh.env_int(ctx.env, "MAX_REPAIR_ANTENNAS_ITER_DRT")):
            if not ord.check_antennas(ctx.design):
                break
            ord.repair_antennas(ctx.design)
            ord.detailed_route(ctx.design, **route_kwargs)
    ord.check_antennas(ctx.design, report_file=str(ctx.reports_dir / "drt_antennas.log"))
    if not ord.design_is_routed(ctx.design):
        raise RuntimeError("Design has unrouted nets")
    common.run_post_hook(ctx)
    common.report_area(ctx)
    common.write_db(ctx, "5_2_route.odb")


def _detailed_route_kwargs(ctx) -> dict:
    kwargs = {
        "output_drc": str(ctx.reports_dir / "5_route_drc.rpt"),
        "output_maze": str(ctx.results_dir / "maze.log"),
    }
    if ctx.env.get("DETAILED_ROUTE_ARGS", "").strip():
        kwargs.update(
            oh.env_tcl_args_kwargs(ctx.env, "DETAILED_ROUTE_ARGS", oh.DETAILED_ROUTE_ARGS_SPEC)
        )
        return kwargs
    kwargs.update(
        {
            "db_process_node": ctx.env.get("dbProcessNode", ""),
            "or_seed": oh.env_int(ctx.env, "OR_SEED", -1),
            "or_k": oh.env_float(ctx.env, "OR_K", 0.0),
            "via_in_pin_bottom_layer": ctx.env.get("VIA_IN_PIN_MIN_LAYER", ""),
            "via_in_pin_top_layer": ctx.env.get("VIA_IN_PIN_MAX_LAYER", ""),
            "disable_via_gen": oh.env_flag(ctx.env, "DISABLE_VIA_GEN"),
            "repair_pdn_vias": ctx.env.get("REPAIR_PDN_VIA_LAYER", ""),
            "droute_end_iter": oh.env_int(ctx.env, "DETAILED_ROUTE_END_ITERATION", -1),
            "drc_report_iter_step": 5,
            "verbose": 1,
        }
    )
    return kwargs
