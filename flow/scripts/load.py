# SPDX-License-Identifier: BSD-3-Clause
from orfs import openroad_helpers as oh


def load_design(ctx, design_file: str, sdc_file: str):
    return oh.load_design(ctx, design_file, sdc_file)


def run(ctx):
    design_file = ctx.env.get("LOAD_DESIGN_FILE", "").strip()
    sdc_file = ctx.env.get("LOAD_SDC_FILE", "").strip()
    if not design_file and not sdc_file:
        return None
    if not design_file or not sdc_file:
        raise RuntimeError("LOAD_DESIGN_FILE and LOAD_SDC_FILE must be set together")
    return load_design(ctx, design_file, sdc_file)
