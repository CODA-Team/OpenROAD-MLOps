# SPDX-License-Identifier: BSD-3-Clause

from orfs.yosys_helpers import run_yosys_direct_stage


def run(config, log_name=None):
    return run_yosys_direct_stage(config, "asap7_cva6_canonicalize", log_name or "canonicalize.log")


def run_pyosys(runner):
    runner.run("delete", "cva6/o:rvfi_probes_o*")
