# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "2_floorplan.odb", "2_floorplan.sdc")
    if ctx.env.get("FLOORPLAN_DEF", "").strip():
        pass
    elif ord.all_pins_placed(ctx.design):
        pass
    else:
        placement_kwargs = {
            "skip_io": True,
            "density": oh.place_density(ctx),
            "pad_left": oh.env_int(ctx.env, "CELL_PAD_IN_SITES_GLOBAL_PLACEMENT"),
            "pad_right": oh.env_int(ctx.env, "CELL_PAD_IN_SITES_GLOBAL_PLACEMENT"),
        }
        placement_kwargs.update(
            oh.env_tcl_args_kwargs(ctx.env, "GLOBAL_PLACEMENT_ARGS", oh.GLOBAL_PLACEMENT_ARGS_SPEC)
        )
        ord.global_placement(ctx.design, **placement_kwargs)
    common.run_post_hook(ctx)
    common.report_area(ctx)
    common.write_db(ctx, "3_1_place_gp_skip_io.odb")
