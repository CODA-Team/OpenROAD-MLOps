from orfs.platform_helpers import run_tapcell


def run(ctx):
    print("Tap and End Cap cell insertion")
    print(f"  TAP Cell          : {ctx.env['TAP_CELL_NAME']}")
    print(f"  ENDCAP Cell       : {ctx.env['TAP_CELL_NAME']}")
    print(f"  Halo Around Macro : {ctx.env['MACRO_ROWS_HALO_X']} {ctx.env['MACRO_ROWS_HALO_Y']}")
    print("  TAP Cell Distance : 25")
    run_tapcell(
        ctx,
        distance=25,
        tapcell_master=ctx.env["TAP_CELL_NAME"],
        endcap_master=ctx.env["TAP_CELL_NAME"],
        halo_width_x=float(ctx.env["MACRO_ROWS_HALO_X"]),
        halo_width_y=float(ctx.env["MACRO_ROWS_HALO_Y"]),
    )
