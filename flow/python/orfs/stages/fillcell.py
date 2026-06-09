# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    if not ctx.env.get("FILL_CELLS", "").strip():
        oh.copy_result(ctx, "5_2_route.odb", "5_3_fillcell.odb")
        return
    common.load(ctx, "5_2_route.odb", "5_1_grt.sdc")
    common.set_propagated_clocks(ctx)
    ord.filler_placement(ctx.design, masters=ctx.env["FILL_CELLS"].split())
    ord.check_placement(ctx.design)
    common.report_area(ctx)
    common.write_db(ctx, "5_3_fillcell.odb")
