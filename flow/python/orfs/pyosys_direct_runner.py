# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import argparse
from pathlib import Path

from orfs.pyosys_debug import enable_xtrace_from_env
from orfs.yosys.direct_policy import direct_stage_names
from orfs.yosys_direct import run_stage


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one ORFS Yosys stage through direct pyosys passes.")
    parser.add_argument("--stage", required=True, choices=direct_stage_names())
    parser.add_argument("--log", required=True)
    args = parser.parse_args()

    from pyosys import libyosys as ys

    enable_xtrace_from_env(ys)

    design = ys.Design()
    run_stage(args.stage, ys, design, Path(args.log).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
