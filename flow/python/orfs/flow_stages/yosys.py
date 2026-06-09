# SPDX-License-Identifier: BSD-3-Clause

import shutil
from pathlib import Path

from ..yosys_helpers import copy_sdc, resolve_flow_path, run_yosys_script


def run(config) -> None:
    if config.get("SYNTH_NETLIST_FILES").strip():
        _copy_cached_netlist(config)
        return
    run_yosys_script(config, config.get("SYNTH_SCRIPT"), "1_2_yosys.log")
    copy_sdc(config, "1_2_yosys.sdc")


def _copy_cached_netlist(config) -> None:
    results_dir = config.path("RESULTS_DIR")
    reports_dir = config.path("REPORTS_DIR")
    results_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    inputs = [resolve_flow_path(config, path) for path in config.words("SYNTH_NETLIST_FILES")]
    output = results_dir / "1_2_yosys.v"
    if len(inputs) == 1:
        shutil.copy2(inputs[0], output)
    else:
        with output.open("wb") as dst:
            for src in inputs:
                with src.open("rb") as src_file:
                    shutil.copyfileobj(src_file, dst)

    copy_sdc(config, "1_2_yosys.sdc")
    copy_sdc(config, "1_synth.sdc")

    for report in config.words("CACHED_REPORTS"):
        report_path = resolve_flow_path(config, report)
        shutil.copy2(report_path, reports_dir / report_path.name)
