from orfs.platform_helpers import exclude_io_pin_regions


def run(ctx):
    exclude_io_pin_regions(ctx, ["left:400-700", "right:400-700", "top:*"])
