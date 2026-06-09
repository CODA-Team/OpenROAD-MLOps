from orfs.platform_helpers import exclude_io_pin_regions


def run(ctx):
    exclude_io_pin_regions(ctx, ["bottom:*", "top:*", "right:*"])
