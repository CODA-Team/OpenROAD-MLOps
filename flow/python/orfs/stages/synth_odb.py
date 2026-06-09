# SPDX-License-Identifier: BSD-3-Clause

from . import common


def run(ctx) -> None:
    common.load(ctx, "1_2_yosys.v", "1_2_yosys.sdc")
    ctx.design.getResizer().eliminateDeadLogic(True)
    common.run_post_hook(ctx)
    common.write_db(ctx, "1_synth.odb")
    common.write_sdc(ctx, "1_synth.sdc")
