# Python ORFS Yosys entry.  Uses direct pyosys when enabled and supported.
from pathlib import Path

from orfs.yosys_helpers import run_yosys_stage_entry

DIRECT_STAGE = "synth_wrap_operators"
TCL_FALLBACK_SCRIPT = Path(__file__).with_suffix(".tcl")


def run(config, log_name=None):
    return run_yosys_stage_entry(
        config,
        DIRECT_STAGE,
        TCL_FALLBACK_SCRIPT,
        log_name or f"{TCL_FALLBACK_SCRIPT.stem}.log",
    )
