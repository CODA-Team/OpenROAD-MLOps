# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "3_3_place_gp.odb", "2_floorplan.sdc")
    common.estimate_placement(ctx)
    common.set_dont_use(ctx)
    if ctx.env.get("EARLY_SIZING_CAP_RATIO", "").strip():
        ord.set_opt_config(
            ctx.design,
            set_early_sizing_cap_ratio=oh.env_float(ctx.env, "EARLY_SIZING_CAP_RATIO"),
        )
    if ctx.env.get("SWAP_ARITH_OPERATORS", "").strip():
        ord.set_debug_level(ctx.design, "ODB", "replace_design_check_sanity", 1)
        ord.replace_arith_modules(ctx.design)
        ord.global_placement(ctx.design, incremental=True)
    oh.repair_design_helper(ctx)
    ord.report_floating_nets(ctx.design)
    common.run_post_hook(ctx)
    common.write_db(ctx, "3_4_place_resized.odb")
