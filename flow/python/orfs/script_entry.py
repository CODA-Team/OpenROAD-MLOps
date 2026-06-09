# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

PYTHON_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PYTHON_ROOT))

import openroad as ord

from orfs.openroad_api import install_openroad_aliases
from orfs.stage_entry import OpenRoadContext


install_openroad_aliases(ord)


def _load_module(script: Path):
    spec = importlib.util.spec_from_file_location(script.stem, script)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load Python OpenROAD script {script}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: script_entry.py SCRIPT.py", file=sys.stderr)
        return 2
    script = Path(argv[1]).resolve()
    tech = ord.Tech()
    design = ord.Design(tech)
    os.environ["PYTHONPATH"] = str(PYTHON_ROOT)
    ctx = OpenRoadContext(tech=tech, design=design, env=dict(os.environ))
    module = _load_module(script)
    if not hasattr(module, "run"):
        raise RuntimeError(f"{script} must define run(ctx)")
    module.run(ctx)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
