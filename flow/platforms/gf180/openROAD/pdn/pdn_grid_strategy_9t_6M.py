# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import openroad as ord


def _global_connections(ctx) -> None:
    for pin in ("^VDD$", "^VDDPE$", "^VDDCE$", "^VDDP$", "^VDDC$", "^VNW$"):
        ord.add_global_connection(ctx.design, net_name="VDD", inst_pattern=".*", pin_pattern=pin, power=pin == "^VDD$")
    for pin in ("^VSS$", "^VSSE$", "^VSSC$", "^VPW$"):
        ord.add_global_connection(ctx.design, net_name="VSS", inst_pattern=".*", pin_pattern=pin, ground=pin == "^VSS$")


def run(ctx):
    _global_connections(ctx)
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="block", voltage_domains="CORE", pins="Metal5")
    ord.add_pdn_stripe(ctx.design, grid="block", layer="Metal1", width=0.900, pitch=5.040, offset=0, followpins=True)
    ord.add_pdn_stripe(ctx.design, grid="block", layer="Metal4", width=4.480, spacing=0.56, pitch=44.8, offset=22.4)
    ord.add_pdn_stripe(ctx.design, grid="block", layer="Metal5", width=4.480, pitch=89.6, offset=44.8)
    ord.add_pdn_connect(
        ctx.design,
        grid="block",
        layers="Metal1 Metal4",
        max_columns=5,
        ongrid="Metal2 Metal3 Metal4",
        split_cuts="Metal3 0.128",
    )
    ord.add_pdn_connect(ctx.design, grid="block", layers="Metal4 Metal5")
