# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common
from .report_metrics import report_metrics


def run(ctx) -> None:
    common.load(ctx, "3_2_place_iop.odb", "2_floorplan.sdc")
    common.set_dont_use(ctx)
    if oh.env_flag(ctx.env, "GPL_TIMING_DRIVEN"):
        ord.remove_buffers(ctx.design)
    if not ctx.env.get("FOOTPRINT", "").strip() and not oh.env_flag(ctx.env, "DONT_BUFFER_PORTS"):
        ord.buffer_ports(
            ctx.design,
            **oh.env_tcl_args_kwargs(ctx.env, "BUFFER_PORTS_ARGS", oh.BUFFER_PORTS_ARGS_SPEC),
        )
    placement_kwargs = {
        "density": oh.place_density(ctx),
        "pad_left": oh.env_int(ctx.env, "CELL_PAD_IN_SITES_GLOBAL_PLACEMENT"),
        "pad_right": oh.env_int(ctx.env, "CELL_PAD_IN_SITES_GLOBAL_PLACEMENT"),
        "routability_driven": oh.env_flag(ctx.env, "GPL_ROUTABILITY_DRIVEN"),
        "timing_driven": oh.env_flag(ctx.env, "GPL_TIMING_DRIVEN"),
        "force_center_initial_place": True,
        "min_phi_coef": oh.env_float(ctx.env, "MIN_PLACE_STEP_COEF"),
        "max_phi_coef": oh.env_float(ctx.env, "MAX_PLACE_STEP_COEF"),
    }
    if ctx.env.get("GPL_KEEP_OVERFLOW", "").strip():
        placement_kwargs["keep_resize_below_overflow"] = oh.env_float(ctx.env, "GPL_KEEP_OVERFLOW")
    placement_kwargs.update(
        oh.env_tcl_args_kwargs(ctx.env, "GLOBAL_PLACEMENT_ARGS", oh.GLOBAL_PLACEMENT_ARGS_SPEC)
    )
    ord.global_placement(ctx.design, **placement_kwargs)
    common.estimate_placement(ctx)
    if oh.env_flag(ctx.env, "CLUSTER_FLOPS"):
        ord.cluster_flops(
            ctx.design,
            **oh.env_tcl_args_kwargs(ctx.env, "CLUSTER_FLOPS_ARGS", oh.CLUSTER_FLOPS_ARGS_SPEC),
        )
        common.estimate_placement(ctx)
    report_metrics(ctx, 3, "global place", include_erc=False, include_clock_skew=False)
    common.run_post_hook(ctx)
    common.write_db(ctx, "3_3_place_gp.odb")
