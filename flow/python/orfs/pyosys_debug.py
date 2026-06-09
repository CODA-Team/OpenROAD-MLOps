# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import ctypes
import os
from pathlib import Path


def enable_xtrace_from_env(ys) -> None:
    """Enable Yosys IdString xtrace in pyosys when requested.

    The symbol is intentionally not part of pyosys' public Python API, so this
    is kept as a diagnostic-only hook.  A value of 1 prints creation/deletion
    events without backtraces; larger values ask Yosys for backtraces too.
    """
    value = os.environ.get("ORFS_YOSYS_XTRACE", "").strip()
    if not value:
        return
    depth = int(value)
    if depth <= 0:
        return
    lib = ctypes.CDLL(str(Path(ys.__file__).resolve()))
    ctypes.c_int.in_dll(lib, "_ZN5Yosys12yosys_xtraceE").value = depth
