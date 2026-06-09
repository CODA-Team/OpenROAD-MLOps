from orfs.platform_helpers import configure_global_routing_adjustments


def run(ctx):
    configure_global_routing_adjustments(
        ctx,
        [("M2", 0.6), ("M3", 0.6), ("C4-C5", 0.5), ("K1-K4", 0.45)],
        signal=f"{ctx.env['MIN_ROUTING_LAYER']}-{ctx.env['MAX_ROUTING_LAYER']}",
        clock=f"K1-{ctx.env['MAX_ROUTING_LAYER']}",
    )
