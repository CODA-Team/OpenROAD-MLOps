# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import argparse
import os
import re
import tempfile
from pathlib import Path

from orfs.pyosys_debug import enable_xtrace_from_env


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one ORFS Yosys script through pyosys.")
    parser.add_argument("--script", required=True)
    parser.add_argument("--log", required=True)
    args = parser.parse_args()

    from pyosys import libyosys as ys

    enable_xtrace_from_env(ys)

    script = Path(args.script).resolve()
    log = Path(args.log).resolve()
    if not script.exists():
        raise FileNotFoundError(script)
    log.parent.mkdir(parents=True, exist_ok=True)

    design = ys.Design()
    with tempfile.NamedTemporaryFile("w", suffix=".tcl", prefix="orfs_pyosys_", delete=False) as wrapper:
        wrapper_path = Path(wrapper.name)
        if not _script_or_sources_import_yosys(script):
            wrapper.write("yosys -import\n")
        wrapper.write(f"source {_tcl_brace(script)}\n")
    try:
        command = f"tee -o {_path_token(log)} tcl {_path_token(wrapper_path)}"
        ys.run_pass(command, design)
    finally:
        wrapper_path.unlink(missing_ok=True)
    return 0


def _path_token(path: Path) -> str:
    value = str(path)
    if re.search(r"\s", value):
        raise ValueError(f"pyosys path contains whitespace and cannot be passed safely: {value}")
    return value


def _tcl_brace(path: Path) -> str:
    value = str(path)
    return "{" + value.replace("\\", "\\\\").replace("}", "\\}") + "}"


def _script_or_sources_import_yosys(script: Path, seen: set[Path] | None = None) -> bool:
    seen = seen or set()
    script = script.resolve()
    if script in seen:
        return False
    seen.add(script)
    try:
        text = script.read_text()
    except OSError:
        return False
    if "yosys -import" in text:
        return True
    for sourced in _direct_source_files(script, text):
        if _script_or_sources_import_yosys(sourced, seen):
            return True
    return False


def _direct_source_files(script: Path, text: str) -> list[Path]:
    sources: list[Path] = []
    scripts_dir = Path(os.environ.get("SCRIPTS_DIR", script.parent))
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("source "):
            continue
        token = stripped.split(None, 1)[1].split()[0]
        token = token.strip("{}\"'")
        token = token.replace("$::env(SCRIPTS_DIR)", str(scripts_dir))
        token = token.replace("${SCRIPTS_DIR}", str(scripts_dir))
        if "$" in token:
            continue
        path = Path(token)
        if not path.is_absolute():
            path = script.parent / path
        if path.exists():
            sources.append(path)
    return sources


if __name__ == "__main__":
    raise SystemExit(main())
