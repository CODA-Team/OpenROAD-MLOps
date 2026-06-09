# SPDX-License-Identifier: BSD-3-Clause
from orfs.script_wrappers import odb, require_block


def run(ctx):
    block = require_block(ctx)
    obstructions = list(block.getObstructions())
    for obstruction in obstructions:
        odb().dbObstruction_destroy(obstruction)
    print(f"Deleted {len(obstructions)} routing obstructions")
