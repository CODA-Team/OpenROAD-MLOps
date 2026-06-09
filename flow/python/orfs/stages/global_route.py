# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "4_cts.odb", "4_cts.sdc")
    ord.pin_access(ctx.design, **_pin_access_kwargs(ctx))
    ord.global_route(ctx.design, **_global_route_kwargs(ctx, str(ctx.reports_dir / "congestion.rpt")))
    ord.set_placement_padding(
        ctx.design,
        global_=True,
        left=oh.env_int(ctx.env, "CELL_PAD_IN_SITES_DETAIL_PLACEMENT"),
        right=oh.env_int(ctx.env, "CELL_PAD_IN_SITES_DETAIL_PLACEMENT"),
    )
    common.set_propagated_clocks(ctx)
    common.estimate_global_routing(ctx)
    common.set_dont_use(ctx)

    if not oh.env_flag(ctx.env, "SKIP_INCREMENTAL_REPAIR"):
        oh.repair_design_helper(ctx)
        ord.global_route(ctx.design, start_incremental=True)
        ord.detailed_placement(ctx.design, **_detail_placement_kwargs(ctx))
        ord.global_route(
            ctx.design,
            end_incremental=True,
            resistance_aware=oh.env_flag(ctx.env, "ENABLE_RESISTANCE_AWARE"),
            congestion_report_file=str(ctx.reports_dir / "congestion_post_repair_design.rpt"),
        )
        common.estimate_global_routing(ctx)
        oh.repair_timing_helper(ctx)
        ord.global_route(ctx.design, start_incremental=True)
        ord.detailed_placement(ctx.design, **_detail_placement_kwargs(ctx))
        ord.check_placement(ctx.design, verbose=True)
        ord.global_route(
            ctx.design,
            end_incremental=True,
            resistance_aware=oh.env_flag(ctx.env, "ENABLE_RESISTANCE_AWARE"),
            congestion_report_file=str(ctx.reports_dir / "congestion_post_repair_timing.rpt"),
        )

    ord.global_route(ctx.design, start_incremental=True)
    oh.recover_power_helper(ctx)
    ord.global_route(
        ctx.design,
        end_incremental=True,
        resistance_aware=oh.env_flag(ctx.env, "ENABLE_RESISTANCE_AWARE"),
        congestion_report_file=str(ctx.reports_dir / "congestion_post_recover_power.rpt"),
    )
    if not oh.env_flag(ctx.env, "SKIP_ANTENNA_REPAIR") and ctx.env.get("MAX_REPAIR_ANTENNAS_ITER_GRT", "").strip():
        ord.repair_antennas(ctx.design, iterations=oh.env_int(ctx.env, "MAX_REPAIR_ANTENNAS_ITER_GRT"))
        ord.check_placement(ctx.design, verbose=True)
        ord.check_antennas(ctx.design, report_file=str(ctx.reports_dir / "grt_antennas.log"))
    common.estimate_global_routing(ctx)
    oh.write_ref_sdc(ctx)
    ord.write_guides(ctx.design, str(ctx.results_dir / "route.guide"))
    common.run_post_hook(ctx)
    common.write_db(ctx, "5_1_grt.odb")
    common.write_sdc(ctx, "5_1_grt.sdc")


def _pin_access_kwargs(ctx) -> dict:
    kwargs = {
        "db_process_node": ctx.env.get("dbProcessNode", ""),
        "via_in_pin_bottom_layer": ctx.env.get("VIA_IN_PIN_MIN_LAYER", ""),
        "via_in_pin_top_layer": ctx.env.get("VIA_IN_PIN_MAX_LAYER", ""),
    }
    kwargs.update(oh.env_tcl_args_kwargs(ctx.env, "PIN_ACCESS_ARGS", oh.PIN_ACCESS_ARGS_SPEC))
    return kwargs


def _global_route_kwargs(ctx, congestion_report_file: str) -> dict:
    kwargs = {"congestion_report_file": congestion_report_file}
    kwargs.update(oh.env_tcl_args_kwargs(ctx.env, "GLOBAL_ROUTE_ARGS", oh.GLOBAL_ROUTE_ARGS_SPEC))
    if oh.env_flag(ctx.env, "ENABLE_RESISTANCE_AWARE"):
        kwargs["resistance_aware"] = True
    return kwargs


def _detail_placement_kwargs(ctx) -> dict:
    kwargs = {}
    if oh.env_flag(ctx.env, "USE_NEGOTIATION"):
        kwargs["use_negotiation"] = True
    kwargs.update(
        oh.env_tcl_args_kwargs(ctx.env, "DETAIL_PLACEMENT_ARGS", oh.DETAIL_PLACEMENT_ARGS_SPEC)
    )
    return kwargs
