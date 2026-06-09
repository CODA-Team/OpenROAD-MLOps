from orfs.platform_helpers import configure_global_routing


def run(ctx):
    configure_global_routing(ctx, adjustment=0.25, clock=False)
