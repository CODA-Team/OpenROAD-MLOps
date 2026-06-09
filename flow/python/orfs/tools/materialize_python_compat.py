# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import sys
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.tools.inventory import config_mks, openroad_tcl_companion_sources, yosys_tcl_companion_sources
from orfs.yosys.direct_policy import direct_stage_for_script


CONFIG_TEMPLATE = """# Auto-generated Python ORFS config entry.
from pathlib import Path

from orfs.config_proxy import load_config

CONFIG_MK = Path(__file__).with_name("config.mk")


def load(overrides=None):
    return load_config(CONFIG_MK, overrides=overrides)
"""


YOSYS_TCL_TEMPLATE = """# Auto-generated Python ORFS Yosys entry.
from pathlib import Path

from orfs.yosys_helpers import run_yosys_stage_entry

DIRECT_STAGE = {direct_stage!r}
TCL_FALLBACK_SCRIPT = Path(__file__).with_suffix(".tcl")


def run(config, log_name=None):
    return run_yosys_stage_entry(
        config,
        DIRECT_STAGE,
        TCL_FALLBACK_SCRIPT,
        log_name or f"{{TCL_FALLBACK_SCRIPT.stem}}.log",
    )
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Materialize optional Python ORFS companion entries.")
    parser.add_argument(
        "--overwrite-configs",
        action="store_true",
        help="Rewrite existing config.py convenience entries.",
    )
    parser.add_argument(
        "--overwrite-yosys",
        action="store_true",
        help="Rewrite existing Yosys Python entries.",
    )
    args = parser.parse_args(argv)

    config_count = 0
    config_skipped = 0
    for config_mk in config_mks():
        config_py = config_mk.parent / "config.py"
        if config_py.exists() and not args.overwrite_configs:
            config_skipped += 1
            continue
        config_py.write_text(CONFIG_TEMPLATE)
        config_count += 1

    missing_openroad = []
    openroad_written = 0
    openroad_skipped = 0
    tcl_companion_sources = openroad_tcl_companion_sources()
    for tcl in sorted(tcl_companion_sources):
        py_file = tcl.with_suffix(".py")
        if py_file.exists():
            openroad_skipped += 1
            continue
        missing_openroad.append(py_file)

    yosys_count = 0
    yosys_skipped = 0
    yosys_companion_sources = yosys_tcl_companion_sources()
    for tcl in sorted(yosys_companion_sources):
        py_file = tcl.with_suffix(".py")
        if py_file.exists() and not args.overwrite_yosys:
            yosys_skipped += 1
            continue
        direct_stage = direct_stage_for_script(tcl)
        if direct_stage is None:
            print(f"Yosys Tcl companion has no direct pyosys stage: {tcl}", file=sys.stderr)
            return 1
        py_file.write_text(_yosys_template(direct_stage))
        yosys_count += 1

    print(f"wrote {config_count} config.py entries; skipped {config_skipped}")
    print(
        f"wrote {openroad_written} OpenROAD generated fallback companions "
        f"(disabled); preserved {openroad_skipped} existing companions"
    )
    print(f"wrote {yosys_count} Yosys direct-capable entries; skipped {yosys_skipped}")
    if missing_openroad:
        print("missing OpenROAD Python companions need direct ports:")
        for path in missing_openroad:
            print(f"  {path}")
        return 1
    return 0


def _yosys_template(direct_stage: str) -> str:
    return YOSYS_TCL_TEMPLATE.format(direct_stage=direct_stage)


if __name__ == "__main__":
    raise SystemExit(main())
