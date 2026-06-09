from orfs.platform_helpers import configure_global_routing_adjustments


def run(ctx):
    configure_global_routing_adjustments(
        ctx,
        [("metal2-metal3", 0.4), (f"metal4-{ctx.env['MAX_ROUTING_LAYER']}", 0.15)],
        signal=f"{ctx.env['MIN_ROUTING_LAYER']}-{ctx.env['MAX_ROUTING_LAYER']}",
    )
