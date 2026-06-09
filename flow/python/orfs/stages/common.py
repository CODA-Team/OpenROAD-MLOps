# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import openroad as ord

from .. import openroad_helpers as oh
from ..compat import run_stage_post_hook, skip_stage_post_hook


def load(ctx, odb_or_verilog: str, sdc: str) -> None:
    oh.load_design(ctx, odb_or_verilog, sdc)


def set_dont_use(ctx) -> None:
    cells = ctx.env.get("DONT_USE_CELLS", "").strip()
    if cells:
        ord.set_dont_use(ctx.design, cells)


def set_propagated_clocks(ctx) -> None:
    ord.set_propagated_clock(ctx.design, ord.all_clocks(ctx.design))


def report_area(ctx) -> None:
    ord.report_design_area(ctx.design)


def detailed_place(ctx) -> None:
    ord.detailed_placement(
        ctx.design,
        suppress=False,
    )


def estimate_placement(ctx) -> None:
    ord.estimate_parasitics(ctx.design, placement=True)


def estimate_global_routing(ctx) -> None:
    ord.estimate_parasitics(ctx.design, global_routing=True)


def write_db(ctx, name: str) -> None:
    oh.write_stage_db(ctx, name)


def write_sdc(ctx, name: str) -> None:
    oh.write_stage_sdc(ctx, name)


def run_post_hook(ctx) -> None:
    run_stage_post_hook(ctx)


def skip_post_hook(ctx) -> None:
    skip_stage_post_hook(ctx)
