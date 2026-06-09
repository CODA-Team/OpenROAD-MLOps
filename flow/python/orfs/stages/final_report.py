# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from .. import openroad_helpers as oh
from . import common
from .report_metrics import report_metrics


def run(ctx) -> None:
    common.load(ctx, "6_1_fill.odb", "6_1_fill.sdc")
    common.set_propagated_clocks(ctx)
    ord.global_connect(ctx.design)
    oh.write_db(ctx, str(ctx.results_dir / "6_final.odb"))
    oh.delete_routing_obstructions(ctx)
    oh.write_def(ctx, str(ctx.results_dir / "6_final.def"))
    oh.write_verilog(ctx, str(ctx.results_dir / "6_final.v"), remove_cells=oh.find_physical_only_masters(ctx))

    if ctx.env.get("RCX_RULES", "").strip() and not oh.env_flag(ctx.env, "SKIP_DETAILED_ROUTE"):
        ord.define_process_corner(ctx.design, ext_model_index=0, filename="X")
        ord.extract_parasitics(ctx.design, ext_model_file=ctx.env["RCX_RULES"])
        spef = ctx.results_dir / "6_final.spef"
        ord.write_spef(ctx.design, filename=str(spef))
        oh.read_sta_spef(ctx, spef)
        _run_pdnsim(ctx, "PWR_NETS_VOLTAGES")
        _run_pdnsim(ctx, "GND_NETS_VOLTAGES")
    else:
        common.estimate_global_routing(ctx)
    ord.report_cell_usage(ctx.design)
    report_metrics(ctx, 6, "finish")


def _run_pdnsim(ctx, key: str) -> None:
    values = oh.env_words(ctx.env, key)
    for net, voltage in zip(values[0::2], values[1::2]):
        ord.set_pdnsim_net_voltage(ctx.design, net=net, voltage=float(voltage))
        ord.analyze_power_grid(ctx.design, net=net, error_file=str(ctx.reports_dir / f"{net}.rpt"))
