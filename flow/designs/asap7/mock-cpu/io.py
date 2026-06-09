# SPDX-License-Identifier: BSD-3-Clause
from orfs.platform_helpers import set_io_pin_constraint_for_matching_ports


def run(ctx):
    set_io_pin_constraint_for_matching_ports(
        ctx,
        region="bottom:*",
        include_clock_regex="clk",
    )
