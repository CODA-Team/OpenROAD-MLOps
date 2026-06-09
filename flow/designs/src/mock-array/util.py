# SPDX-License-Identifier: BSD-3-Clause
from orfs.platform_helpers import match_ports, natural_sort


def run(ctx):
    ctx.natural_sort = natural_sort
    ctx.match_pins = lambda regex, direction=".*", is_clock=0: match_ports(
        ctx,
        regex,
        direction=direction,
        is_clock=bool(is_clock),
    )
