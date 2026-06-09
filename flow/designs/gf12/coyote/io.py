from orfs.platform_helpers import exclude_io_pin_regions


def run(ctx):
    exclude_io_pin_regions(
        ctx,
        ["left:*", "right:*", "top:*", "bottom:0-20", "bottom:450-750"],
    )
