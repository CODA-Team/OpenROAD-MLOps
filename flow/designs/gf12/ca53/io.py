from orfs.platform_helpers import exclude_io_pin_regions


def run(ctx):
    exclude_io_pin_regions(
        ctx,
        ["left:0-600", "left:1350-1400", "right:*", "top:*", "bottom:*"],
    )
