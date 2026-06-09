import openroad as ord


def run(ctx):
    ord.suppress_message(ctx.design, "STA", 1212)
