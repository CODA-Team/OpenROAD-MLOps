# SPDX-License-Identifier: BSD-3-Clause

from . import common
from .report_metrics import report_metrics, set_metrics_stage


def run(ctx) -> None:
    set_metrics_stage(ctx, "synth__{}")
    common.load(ctx, "1_2_yosys.v", "1_synth.sdc")
    report_metrics(ctx, 1, "Post synthesis", include_erc=False, include_clock_skew=False)
