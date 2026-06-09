# SPDX-License-Identifier: BSD-3-Clause
from pathlib import Path

from orfs.yosys_helpers import run_yosys_stage_entry

DIRECT_STAGE = "synth"
TCL_FALLBACK_SCRIPT = Path(__file__).with_name("synth.tcl")


def run(config, log_name=None):
    return run_yosys_stage_entry(
        config,
        DIRECT_STAGE,
        TCL_FALLBACK_SCRIPT,
        log_name or "yosys.log",
    )
