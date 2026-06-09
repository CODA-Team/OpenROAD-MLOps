from orfs.platform_helpers import exclude_io_pin_regions


def run(ctx):
    exclude_io_pin_regions(
        ctx,
        ["left:0-200", "left:500-700", "right:*", "top:*", "bottom:*"],
    )
