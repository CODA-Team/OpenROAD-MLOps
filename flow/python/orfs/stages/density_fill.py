# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "5_route.odb", "5_route.sdc")
    if oh.env_flag(ctx.env, "USE_FILL"):
        common.set_propagated_clocks(ctx)
        ord.density_fill(ctx.design, rules=ctx.env.get("FILL_CONFIG") or None)
        oh.write_verilog(ctx, str(ctx.results_dir / "6_1_fill.v"))
        common.write_db(ctx, "6_1_fill.odb")
    else:
        oh.copy_result(ctx, "5_route.odb", "6_1_fill.odb")
