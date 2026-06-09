from orfs.platform_helpers import configure_global_routing_adjustments


def run(ctx):
    configure_global_routing_adjustments(
        ctx,
        [("M2", 0.5), ("M3", 0.5), ("C4-K4", 0.5)],
        signal=f"M2-{ctx.env['MAX_ROUTING_LAYER']}",
        clock=f"K1-{ctx.env['MAX_ROUTING_LAYER']}",
    )
