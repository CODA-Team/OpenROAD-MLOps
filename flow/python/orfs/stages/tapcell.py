# SPDX-License-Identifier: BSD-3-Clause

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "2_2_floorplan_macro.odb", "2_1_floorplan.sdc")
    oh.run_platform_tapcell(ctx)
    common.run_post_hook(ctx)
    common.report_area(ctx)
    common.write_db(ctx, "2_3_floorplan_tapcell.odb")
