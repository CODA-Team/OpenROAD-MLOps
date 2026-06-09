# SPDX-License-Identifier: BSD-3-Clause
from orfs.script_wrappers import run_stage

STAGE_SEQUENCE = (
    "floorplan",
    "macro_place",
    "tapcell",
    "pdn",
    "global_place_skip_io",
    "io_placement",
    "global_place",
    "resize",
    "detail_place",
    "repair_timing_post_place",
)


def run(ctx):
    for stage in STAGE_SEQUENCE:
        run_stage(ctx, stage)
