# SPDX-License-Identifier: BSD-3-Clause
from orfs.script_wrappers import enum_name, odb, require_block


def run(ctx):
    block = require_block(ctx)

    for net in list(block.getNets()):
        sig_type = enum_name(net.getSigType())
        wire = net.getWire()
        if sig_type == "SIGNAL" and wire is not None:
            odb().dbWire_destroy(wire)
        elif sig_type in {"POWER", "GROUND"}:
            net.destroySWires()

    removed_fill = 0
    for inst in list(block.getInsts()):
        master = inst.getMaster()
        if enum_name(master.getType()) == "CORE_SPACER":
            odb().dbInst_destroy(inst)
            removed_fill += 1

    if removed_fill:
        print(f"Deleted {removed_fill} fill cells")
    ctx.design.writeDef(str(ctx.results_dir / "6_final_only_clk.def"))
