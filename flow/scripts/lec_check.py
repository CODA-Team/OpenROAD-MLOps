# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import fnmatch
import subprocess
from pathlib import Path

import openroad as ord

from orfs import openroad_helpers as oh


PHYSICAL_ONLY_TYPE_PATTERNS = (
    "COVER",
    "COVER_BUMP",
    "RING",
    "PAD_SPACER",
    "CORE_FEEDTHROUGH",
    "CORE_SPACER",
    "CORE_ANTENNACELL",
    "CORE_WELLTAP",
    "ENDCAP*",
)


def _env_words(ctx, key: str) -> list[str]:
    return ctx.env.get(key, "").split()


def _enum_text(value) -> str:
    if hasattr(value, "getString"):
        return value.getString()
    return str(value).split(".")[-1]


def _master_type(master) -> str:
    try:
        return _enum_text(master.getType())
    except AttributeError:
        return ""


def _is_physical_only_master(master) -> bool:
    master_type = _master_type(master)
    return any(fnmatch.fnmatchcase(master_type, pattern) for pattern in PHYSICAL_ONLY_TYPE_PATTERNS)


def _has_signal_pins(master) -> bool:
    for mterm in master.getMTerms():
        sig_type = _enum_text(mterm.getSigType())
        if sig_type not in {"POWER", "GROUND"}:
            return True
    return False


def _has_liberty_cell(ctx, master) -> bool:
    return bool(ord.get_lib_cells(ctx.design, f"*/{master.getName()}", quiet=True))


def find_physical_only_masters(ctx) -> list[str]:
    db = ctx.tech.getDB()
    masters: list[str] = []
    for lib in db.getLibs():
        for master in lib.getMasters():
            name = master.getName()
            if _is_physical_only_master(master):
                masters.append(name)
                continue
            if not _has_liberty_cell(ctx, master):
                if not _has_signal_pins(master):
                    masters.append(name)
                else:
                    print(f"Warning: master {name} has signal pins but no liberty cell")
    return masters


def write_lec_verilog(ctx, filename: str) -> None:
    remove_cells = find_physical_only_masters(ctx)
    remove_cells.extend(_env_words(ctx, "REMOVE_CELLS_FOR_LEC"))
    out_file = ctx.results_dir / filename
    oh.write_verilog(ctx, str(out_file), remove_cells=remove_cells)

    aux_files = _env_words(ctx, "LEC_AUX_VERILOG_FILES")
    if not aux_files:
        return
    with out_file.open("a") as out:
        for aux in aux_files:
            aux_path = Path(aux)
            if not aux_path.exists():
                raise FileNotFoundError(f"LEC auxiliary Verilog file not found: {aux_path}")
            out.write(f"\n// ORFS auxiliary Verilog for Kepler LEC: {aux_path}\n")
            out.write(aux_path.read_text())
            out.write("\n")


def write_lec_script(ctx, step: str, file1: str, file2: str) -> Path:
    out_path = ctx.objects_dir / f"{step}_lec_test.yml"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "format: verilog",
        "input_paths:",
        f"  - {ctx.results_dir / file1}",
        f"  - {ctx.results_dir / file2}",
        "liberty_files:",
    ]
    lines.extend(f" - {lib}" for lib in _env_words(ctx, "LIB_FILES"))
    lines.append(f"log_file: {ctx.log_dir / f'{step}_lec_check.log'}")
    out_path.write_text("\n".join(lines) + "\n")
    return out_path


def run_lec_test(ctx, step: str, file1: str, file2: str) -> None:
    config = write_lec_script(ctx, step, file1, file2)
    subprocess.run([ctx.env["KEPLER_FORMAL_EXE"], "--config", str(config)], env=ctx.env, check=True)
    log_path = ctx.log_dir / f"{step}_lec_check.log"
    count = 0
    if log_path.exists():
        count = log_path.read_text(errors="replace").count("Found difference")
    if count:
        raise RuntimeError("Repair timing output failed lec test")
    print("Repair timing output passed lec test")


def run(ctx):
    ctx.find_physical_only_masters = lambda: find_physical_only_masters(ctx)
    ctx.write_lec_verilog = lambda filename: write_lec_verilog(ctx, filename)
    ctx.write_lec_script = lambda step, file1, file2: write_lec_script(ctx, step, file1, file2)
    ctx.run_lec_test = lambda step, file1, file2: run_lec_test(ctx, step, file1, file2)
