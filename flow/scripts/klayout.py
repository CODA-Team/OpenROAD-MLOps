# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import subprocess
import shlex
from pathlib import Path


def _env(ctx, key: str) -> str:
    return ctx.env.get(key, "")


def run(ctx):
    fill_config = _env(ctx, "FILL_CONFIG")
    seal_gds = _env(ctx, "SEAL_GDS")
    stream_ext = _env(ctx, "STREAM_SYSTEM_EXT") or "gds"
    klayout = shlex.split(_env(ctx, "KLAYOUT_CMD") or "klayout")
    results_dir = Path(_env(ctx, "RESULTS_DIR"))
    objects_dir = Path(_env(ctx, "OBJECTS_DIR"))
    args = [
        *klayout,
        "-zz",
        "-rd",
        f"design_name={_env(ctx, 'DESIGN_NAME')}",
        "-rd",
        f"in_def={results_dir / '6_final.def'}",
        "-rd",
        f"in_files={_env(ctx, 'GDSOAS_FILES')} {_env(ctx, 'WRAPPED_GDSOAS')}".strip(),
        "-rd",
        f"config_file={fill_config}",
        "-rd",
        f"seal_file={seal_gds}",
        "-rd",
        f"out_file={results_dir / f'6_final.{stream_ext}'}",
        "-rd",
        f"tech_file={objects_dir / 'klayout.lyt'}",
        "-rm",
        str(Path(_env(ctx, "UTILS_DIR")) / "def2stream.py"),
    ]
    subprocess.run(args, env=ctx.env, check=True)
