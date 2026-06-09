# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    if any(ctx.env.get(key, "").strip() for key in ("FLOORPLAN_DEF", "FOOTPRINT", "FOOTPRINT_TCL")):
        oh.copy_result(ctx, "3_1_place_gp_skip_io.odb", "3_2_place_iop.odb")
        return
    common.load(ctx, "3_1_place_gp_skip_io.odb", "2_floorplan.sdc")
    place_pins_kwargs = {
        "hor_layers": ctx.env.get("IO_PLACER_H") or None,
        "ver_layers": ctx.env.get("IO_PLACER_V") or None,
    }
    place_pins_kwargs.update(
        oh.env_tcl_args_kwargs(ctx.env, "PLACE_PINS_ARGS", oh.PLACE_PINS_ARGS_SPEC)
    )
    ord.place_pins(ctx.design, **place_pins_kwargs)
    common.report_area(ctx)
    common.write_db(ctx, "3_2_place_iop.odb")
    ord.write_pin_placement(ctx.design, str(ctx.results_dir / "3_2_place_iop.tcl"))
