# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

from pathlib import Path

from .config import load_flow_config


def load_config(config_mk: str | Path, overrides: dict[str, str] | None = None):
    return load_flow_config(config_mk, overrides=overrides)
