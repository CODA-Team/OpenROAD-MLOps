import openroad as ord


def run(ctx):
    max_layer = ctx.env["MAX_ROUTING_LAYER"]
    ord.set_global_routing_layer_adjustment(ctx.design, "metal2-metal3", 0.5)
    ord.set_global_routing_layer_adjustment(ctx.design, f"metal4-{max_layer}", 0.25)
    ord.set_routing_layers(
        ctx.design,
        clock=f"{ctx.env['MIN_CLK_ROUTING_LAYER']}-{max_layer}",
        signal=f"{ctx.env['MIN_ROUTING_LAYER']}-{max_layer}",
    )
