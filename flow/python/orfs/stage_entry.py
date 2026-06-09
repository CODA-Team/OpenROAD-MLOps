# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import importlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path

PYTHON_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PYTHON_ROOT))

import openroad as ord

from orfs.compat import run_stage_hooks, run_stage_post_hook
from orfs.openroad_api import install_openroad_aliases


install_openroad_aliases(ord)


STAGE_HOOK_NAMES = {
    "synth_odb": "SYNTH",
    "floorplan": "FLOORPLAN",
    "macro_place": "MACRO_PLACE",
    "tapcell": "TAPCELL",
    "pdn": "PDN",
    "global_place_skip_io": "GLOBAL_PLACE_SKIP_IO",
    "io_placement": "IO_PLACEMENT",
    "global_place": "GLOBAL_PLACE",
    "resize": "RESIZE",
    "detail_place": "DETAIL_PLACE",
    "cts": "CTS",
    "global_route": "GLOBAL_ROUTE",
    "detail_route": "DETAIL_ROUTE",
    "fillcell": "FILLCELL",
    "density_fill": "DENSITY_FILL",
    "final_report": "FINAL_REPORT",
    "cdl": "CDL",
    "generate_abstract": "GENERATE_ABSTRACT",
}


@dataclass
class OpenRoadContext:
    tech: object
    design: object
    env: dict[str, str]
    stage_hook_name: str = ""
    stage_post_hook_ran: bool = False

    def path(self, key: str) -> Path:
        return Path(self.env[key])

    @property
    def results_dir(self) -> Path:
        return self.path("RESULTS_DIR")

    @property
    def reports_dir(self) -> Path:
        return self.path("REPORTS_DIR")

    @property
    def objects_dir(self) -> Path:
        return self.path("OBJECTS_DIR")

    @property
    def log_dir(self) -> Path:
        return self.path("LOG_DIR")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: stage_entry.py STAGE_MODULE", file=sys.stderr)
        return 2
    tech = ord.Tech()
    design = ord.Design(tech)
    os.environ["PYTHONPATH"] = str(PYTHON_ROOT)
    ctx = OpenRoadContext(tech=tech, design=design, env=dict(os.environ))
    stage_module = argv[1]
    module = importlib.import_module(f"orfs.stages.{stage_module}")
    hook_name = STAGE_HOOK_NAMES.get(stage_module)
    ctx.stage_hook_name = hook_name or ""
    if hook_name:
        run_stage_hooks(ctx, "PRE", hook_name)
    module.run(ctx)
    run_stage_post_hook(ctx)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
