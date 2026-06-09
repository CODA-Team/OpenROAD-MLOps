# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "3_place.odb", "3_place.sdc")
    ord.repair_clock_inverters(ctx.design)
    common.set_dont_use(ctx)
    cts_kwargs = {
        "sink_clustering_enable": True,
        "repair_clock_nets": True,
        "distance_between_buffers": oh.env_float(ctx.env, "CTS_BUF_DISTANCE") or None,
        "sink_clustering_size": oh.env_int(ctx.env, "CTS_CLUSTER_SIZE") or None,
        "sink_clustering_max_diameter": oh.env_float(ctx.env, "CTS_CLUSTER_DIAMETER") or None,
        "buf_list": ctx.env.get("CTS_BUF_LIST") or None,
    }
    if ctx.env.get("CTS_ARGS", "").strip():
        cts_kwargs = oh.env_tcl_args_kwargs(ctx.env, "CTS_ARGS", oh.CTS_ARGS_SPEC)
    ord.clock_tree_synthesis(ctx.design, **cts_kwargs)
    common.estimate_placement(ctx)
    ord.set_placement_padding(
        ctx.design,
        global_=True,
        left=oh.env_int(ctx.env, "CELL_PAD_IN_SITES_DETAIL_PLACEMENT"),
        right=oh.env_int(ctx.env, "CELL_PAD_IN_SITES_DETAIL_PLACEMENT"),
    )
    dpl_kwargs = _detail_placement_kwargs(ctx)
    ord.detailed_placement(ctx.design, **dpl_kwargs)
    common.estimate_placement(ctx)
    if not oh.env_flag(ctx.env, "SKIP_CTS_REPAIR_TIMING"):
        oh.repair_timing_helper(ctx)
        ord.detailed_placement(ctx.design, **dpl_kwargs)
        ord.check_placement(ctx.design, verbose=True)
    common.run_post_hook(ctx)
    common.write_db(ctx, "4_1_cts.odb")
    common.write_sdc(ctx, "4_cts.sdc")


def _detail_placement_kwargs(ctx) -> dict:
    kwargs = {}
    if oh.env_flag(ctx.env, "USE_NEGOTIATION"):
        kwargs["use_negotiation"] = True
    kwargs.update(
        oh.env_tcl_args_kwargs(ctx.env, "DETAIL_PLACEMENT_ARGS", oh.DETAIL_PLACEMENT_ARGS_SPEC)
    )
    return kwargs
