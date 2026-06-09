from orfs.platform_helpers import exclude_io_pin_regions


def run(ctx):
    exclude_io_pin_regions(
        ctx,
        ["left:0-500", "left:1000-1500", "right:*", "top:*", "bottom:*"],
    )
