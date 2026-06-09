from orfs.platform_helpers import exclude_io_pin_regions


def run(ctx):
    exclude_io_pin_regions(ctx, ["left:100-1100", "right:100-1100", "top:*"])
