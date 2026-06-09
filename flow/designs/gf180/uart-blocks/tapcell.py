from orfs.platform_helpers import run_tapcell


def run(ctx):
    run_tapcell(
        ctx,
        distance=100,
        tapcell_master=ctx.env["TIE_CELL"],
        endcap_master=ctx.env["ENDCAP_CELL"],
        halo_width_x=float(ctx.env["MACRO_ROWS_HALO_X"]),
        halo_width_y=float(ctx.env["MACRO_ROWS_HALO_Y"]),
    )
