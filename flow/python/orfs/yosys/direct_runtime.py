# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path


class DirectYosysRuntime:
    def __init__(self, ys, design, log_path: Path):
        self.ys = ys
        self.design = design
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.write_text("")

    def run(self, *args) -> None:
        self.run_raw([str(arg) for arg in args])

    def try_run(self, *args) -> bool:
        try:
            self.run(*args)
            return True
        except Exception as exc:
            with self.log_path.open("a") as log:
                log.write(f"[orfs-direct-pyosys] ignored failed command: {exc}\n")
            return False

    def run_raw(self, args: list[str]) -> None:
        args = [str(arg) for arg in args]
        command = " ".join(_token(arg) for arg in args)
        with self.log_path.open("a") as log:
            log.write(f"\n[orfs-direct-pyosys] {command}\n")
        if env_bool("ORFS_YOSYS_DIRECT_VECTOR_CALL"):
            self.ys.Pass.call(self.design, args)
        else:
            self.ys.run_pass(f"tee -a {_token(str(self.log_path))} {command}", self.design)

    def _log_direct_note(self, message: str) -> None:
        with self.log_path.open("a") as log:
            log.write(f"\n[orfs-direct-pyosys] {message}\n")


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def env_exists(key: str) -> bool:
    return bool(env(key).strip())


def env_bool(key: str) -> bool:
    return env(key).strip().lower() not in {"", "0", "false", "no", "off"}


def path_env(key: str) -> Path:
    return Path(env(key))


def words(key: str) -> list[str]:
    value = env(key)
    return shlex.split(value) if value else []


def pairs(key: str) -> list[tuple[str, str]]:
    items = words(key)
    if len(items) % 2:
        raise ValueError(f"{key} must contain key/value pairs, got {items}")
    return list(zip(items[0::2], items[1::2]))


def _token(value) -> str:
    value = str(value)
    if value == "":
        return '""'
    if re.search(r"\s", value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def _rtlil_id(name: str) -> str:
    return name if name.startswith(("\\", "$")) else f"\\{name}"


def _id_string(value) -> str:
    return value.str() if hasattr(value, "str") else str(value)
