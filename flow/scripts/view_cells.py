# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import math

from orfs.script_wrappers import odb


def run(ctx):
    ctx.tech.readLef(ctx.env["TECH_LEF"])
    ctx.tech.readLef(ctx.env["SC_LEF"])
    for lef in ctx.env.get("ADDITIONAL_LEFS", "").split():
        ctx.tech.readLef(lef)

    db = ctx.tech.getDB()
    tech = db.getTech()
    chip = odb().dbChip_create(db, tech)
    block = odb().dbBlock_create(chip, "all_cells")

    masters = []
    for lib in db.getLibs():
        masters.extend(list(lib.getMasters()))

    if not masters:
        raise RuntimeError("No LEF masters were loaded")

    max_width = max(master.getWidth() for master in masters)
    max_height = max(master.getHeight() for master in masters)
    x_step = round(1.5 * max_width)
    y_step = round(1.5 * max_height)
    if x_step <= 0 or y_step <= 0:
        raise RuntimeError("Cannot create cell gallery from zero-sized LEF masters")

    x_width = max(1, math.ceil(math.sqrt(len(masters) * y_step / x_step)))

    x = 0
    y = 0
    for master in masters:
        inst = odb().dbInst_create(block, master, master.getName())
        inst.setPlacementStatus("PLACED")
        inst.setLocation(x * x_step, y * y_step)
        x += 1
        if x == x_width:
            x = 0
            y += 1

    if hasattr(ctx.design, "getOpenRoad") and hasattr(ctx.design.getOpenRoad(), "designCreated"):
        ctx.design.getOpenRoad().designCreated()
    else:
        design_created = getattr(__import__("openroad"), "design_created_py", None)
        if design_created is not None:
            design_created()

    print(f"Created cell gallery with {len(masters)} masters")
