# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import importlib
import sys


def run_stage(ctx, stage_module: str) -> None:
    module = importlib.import_module(f"orfs.stages.{stage_module}")
    module.run(ctx)


def stage_main(stage_module: str) -> int:
    from .stage_entry import main

    return main([sys.argv[0], stage_module])


def odb():
    try:
        from openroad import odb as odb_module
    except ImportError:
        import odb as odb_module
    return odb_module


def require_block(ctx):
    block = ctx.design.getBlock()
    if block is None:
        raise RuntimeError("OpenDB block is not loaded")
    return block


def db_tech(ctx):
    return ctx.design.getTech().getDB().getTech()


def enum_name(value) -> str:
    if hasattr(value, "getString"):
        return value.getString()
    return str(value).split(".")[-1]
