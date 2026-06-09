# SPDX-License-Identifier: BSD-3-Clause
from orfs.script_wrappers import run_stage, stage_main

STAGE_MODULE = "repair_timing_post_place"


def run(ctx):
    return run_stage(ctx, STAGE_MODULE)


if __name__ == "__main__":
    raise SystemExit(stage_main(STAGE_MODULE))
