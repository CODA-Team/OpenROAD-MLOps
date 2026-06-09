from orfs.platform_helpers import run_tapcell


def run(ctx):
    run_tapcell(
        ctx,
        distance=100,
        tapcell_master=ctx.env["TIE_CELL"],
        endcap_master=ctx.env["ENDCAP_CELL"],
    )
