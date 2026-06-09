# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from ..compat import run_stage_hooks, skip_stage_post_hook
from . import common


def run(ctx) -> None:
    ctx.stage_hook_name = "REPAIR_TIMING_POST_PLACE"
    common.load(ctx, "3_5_place_dp.odb", "3_place.sdc")
    run_stage_hooks(ctx, "PRE", "REPAIR_TIMING_POST_PLACE")
    ord.set_placement_padding(
        ctx.design,
        global_=True,
        left=oh.env_int(ctx.env, "CELL_PAD_IN_SITES_DETAIL_PLACEMENT"),
        right=oh.env_int(ctx.env, "CELL_PAD_IN_SITES_DETAIL_PLACEMENT"),
    )
    common.estimate_placement(ctx)
    ord.repair_timing(
        ctx.design,
        repair_tns=oh.env_float(ctx.env, "TNS_END_PERCENT"),
    )
    ord.detailed_placement(ctx.design)
    common.estimate_placement(ctx)
    common.run_post_hook(ctx)
    skip_stage_post_hook(ctx)
    common.write_db(ctx, "3_6_place_repair_timing.odb")
