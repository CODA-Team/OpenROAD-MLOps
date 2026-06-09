# SPDX-License-Identifier: BSD-3-Clause
from orfs.script_wrappers import require_block


def run(ctx):
    block = require_block(ctx)
    for name in ("VDD", "VSS"):
        net = block.findNet(name)
        if net is None:
            raise RuntimeError(f"Net '{name}' not found")
        net.destroySWires()
        print(f"Deleted net '{net.getName()}'")
    ctx.design.writeDef(str(ctx.results_dir / "6_final_no_power.def"))
