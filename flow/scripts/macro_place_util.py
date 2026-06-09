# SPDX-License-Identifier: BSD-3-Clause
from orfs.script_wrappers import run_stage


def run(ctx):
    return run_stage(ctx, "macro_place")
