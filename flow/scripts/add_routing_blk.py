# SPDX-License-Identifier: BSD-3-Clause
from orfs.script_wrappers import db_tech, odb, require_block


def run(ctx):
    block = require_block(ctx)
    tech = db_tech(ctx)
    layers = {
        "M2": tech.findLayer("M2"),
        "M3": tech.findLayer("M3"),
        "C4": tech.findLayer("C4"),
    }
    missing = [name for name, layer in layers.items() if layer is None]
    if missing:
        raise RuntimeError(f"Routing blockage layer(s) not found: {', '.join(missing)}")

    num_tracks = 5
    created = 0
    for inst in list(block.getInsts()):
        master = inst.getMaster()
        master_name = master.getName()
        if "gf12" not in master_name and not master_name.startswith("IN12LP"):
            continue

        loc_llx, loc_lly = inst.getLocation()
        width = master.getWidth()
        height = master.getHeight()

        llx_m = loc_llx - 128 * num_tracks
        lly_m = loc_lly - 128 * num_tracks
        urx_m = loc_llx + width + 128 * num_tracks
        ury_m = loc_lly + height + 128 * num_tracks

        llx_c = loc_llx
        lly_c = loc_lly - 160 * num_tracks
        urx_c = loc_llx + width
        ury_c = loc_lly + height + 160 * num_tracks

        odb().dbObstruction_create(block, layers["M2"], llx_m, lly_m, urx_m, ury_m)
        odb().dbObstruction_create(block, layers["M3"], llx_m, lly_m, urx_m, ury_m)
        odb().dbObstruction_create(block, layers["C4"], llx_c, lly_c, urx_c, ury_c)
        created += 1

    if created:
        print(f"Created {created} routing blockages over macros")
