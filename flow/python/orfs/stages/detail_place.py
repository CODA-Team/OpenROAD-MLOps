# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "3_4_place_resized.odb", "2_floorplan.sdc")
    if oh.env_flag(ctx.env, "BALANCE_ROWS"):
        ord.balance_row_usage(ctx.design)
    ord.set_placement_padding(
        ctx.design,
        global_=True,
        left=oh.env_int(ctx.env, "CELL_PAD_IN_SITES_DETAIL_PLACEMENT"),
        right=oh.env_int(ctx.env, "CELL_PAD_IN_SITES_DETAIL_PLACEMENT"),
    )
    ord.detailed_placement(ctx.design, **_detail_placement_kwargs(ctx))
    if oh.env_flag(ctx.env, "ENABLE_DPO"):
        max_disp = _max_displacement(ctx.env.get("DPO_MAX_DISPLACEMENT", ""))
        ord.improve_placement(ctx.design, max_displacement=max_disp)
    ord.optimize_mirroring(ctx.design)
    ord.check_placement(ctx.design, verbose=True)
    common.estimate_placement(ctx)
    common.run_post_hook(ctx)
    common.write_db(ctx, "3_5_place_dp.odb")


def _detail_placement_kwargs(ctx) -> dict:
    kwargs = {}
    if oh.env_flag(ctx.env, "USE_NEGOTIATION"):
        kwargs["use_negotiation"] = True
    kwargs.update(
        oh.env_tcl_args_kwargs(ctx.env, "DETAIL_PLACEMENT_ARGS", oh.DETAIL_PLACEMENT_ARGS_SPEC)
    )
    return kwargs


def _max_displacement(value: str):
    parts = value.split()
    if not parts:
        return None
    if len(parts) == 1:
        return int(parts[0])
    if len(parts) == 2:
        return int(parts[0]), int(parts[1])
    raise ValueError(f"bad DPO_MAX_DISPLACEMENT value: {value!r}")
