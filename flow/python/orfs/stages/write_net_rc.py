# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import openroad as ord

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    common.load(ctx, "6_final.odb", "6_final.sdc")
    common.estimate_global_routing(ctx)
    grt_rc = ord.net_wire_rc(ctx.design)

    oh.read_sta_spef(ctx, ctx.results_dir / "6_final.spef")
    rcx_rc = ord.net_wire_rc(ctx.design)

    write_net_rc_csv(ctx, ctx.results_dir / "6_net_rc.csv", grt_rc, rcx_rc)


def write_net_rc_csv(ctx, filename, grt_rc: dict[str, tuple[float, float]], rcx_rc: dict[str, tuple[float, float]]) -> None:
    filename.parent.mkdir(parents=True, exist_ok=True)
    use_drt_data = oh.env_flag(ctx.env, "CORRELATE_DRT_WIRELENGTH")

    with filename.open("w") as stream:
        stream.write(ord.net_rc_stack_header(ctx.design))
        stream.write("\n")
        for row in ord.net_rc_layer_rows(ctx.design, use_drt_data=use_drt_data):
            parts = row.split(",", 2)
            if len(parts) != 3:
                raise RuntimeError(f"malformed net RC layer row: {row}")
            net_name, net_type, layer_lengths = parts
            grt_res, grt_cap = grt_rc.get(net_name, (0.0, 0.0))
            rcx_res, rcx_cap = rcx_rc.get(net_name, (0.0, 0.0))
            stream.write(
                f"{net_name},{net_type},"
                f"{grt_res:.3e} , {grt_cap:.3e} , {rcx_res:.3e} , {rcx_cap:.3e}"
            )
            stream.write(f",{layer_lengths}")
            stream.write("\n")
