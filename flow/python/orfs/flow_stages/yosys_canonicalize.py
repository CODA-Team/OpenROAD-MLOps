# SPDX-License-Identifier: BSD-3-Clause

from pathlib import Path

from ..yosys_helpers import run_yosys_script


def run(config) -> None:
    if config.get("SYNTH_NETLIST_FILES").strip():
        return
    script = str(config.flow_home / "scripts" / "synth_canonicalize.tcl")
    run_yosys_script(config, script, "1_1_yosys_canonicalize.log")
