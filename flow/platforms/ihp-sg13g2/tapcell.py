import openroad as ord


def run(ctx):
    ord.cut_rows(ctx.design)
