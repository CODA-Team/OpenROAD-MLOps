from orfs.platform_helpers import run_tapcell


def run(ctx):
    run_tapcell(
        ctx,
        distance=120,
        tapcell_master=ctx.env["TAP_CELL_NAME"],
        endcap_master=ctx.env["TAP_CELL_NAME"],
    )
