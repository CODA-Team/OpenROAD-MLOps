from orfs.platform_helpers import run_sky130_pdn


def run(ctx):
    run_sky130_pdn(ctx, followpin_pitch=5.44)
