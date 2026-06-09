# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "2_1_floorplan.odb", "2_1_floorplan.sdc")
    oh.run_macro_wrappers(ctx)
    oh.run_macro_placement_script(ctx)
    if ctx.env.get("RTLMP_FLOW", "").strip():
        ord.rtl_macro_placer(ctx.design)
    common.run_post_hook(ctx)
    common.report_area(ctx)
    common.write_db(ctx, "2_2_floorplan_macro.odb")
    ord.write_macro_placement(ctx.design, str(ctx.results_dir / "2_2_floorplan_macro.tcl"))
