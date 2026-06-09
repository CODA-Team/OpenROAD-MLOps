from orfs.platform_helpers import exclude_io_pin_regions


def run(ctx):
    exclude_io_pin_regions(
        ctx,
        ["left:0-150", "left:450-600", "right:*", "top:*", "bottom:*"],
    )
