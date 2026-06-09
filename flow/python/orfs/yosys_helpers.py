# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from .config import FlowConfig
from .yosys_direct import direct_stage_for_script, direct_unavailable_reason


class YosysModeUnavailable(RuntimeError):
    pass


def run_yosys_script(
    config: FlowConfig,
    script: str,
    log_name: str,
    *,
    direct_stage: str | None = None,
) -> None:
    mode = config.get("ORFS_YOSYS_MODE", "subprocess").strip().lower()
    if mode not in {"auto", "subprocess", "pyosys"}:
        raise ValueError("ORFS_YOSYS_MODE must be one of auto, subprocess, or pyosys")

    _ensure_dirs(config)
    _ensure_clock_period(config)
    if mode in {"auto", "pyosys"}:
        try:
            _run_yosys_script_pyosys(config, script, log_name, direct_stage=direct_stage)
            return
        except YosysModeUnavailable as exc:
            if mode == "pyosys":
                raise
            print(f"[orfs-python] pyosys unavailable for {Path(script).name}: {exc}; using subprocess")

    _run_yosys_script_subprocess(config, script, log_name)


def run_yosys_python_entry(
    config: FlowConfig,
    script: str | Path,
    log_name: str,
    *,
    direct_stage: str | None = None,
) -> None:
    """Run a Yosys stage from a Python companion entry.

    Python companions should pass `direct_stage` when they have a direct
    implementation.  The original Tcl script remains available for subprocess
    mode and Tcl-compatible pyosys fallback, but direct dispatch no longer has
    to infer the Python stage from the historical Tcl filename.
    """
    run_yosys_script(config, str(script), log_name, direct_stage=direct_stage)


def run_yosys_stage_entry(
    config: FlowConfig,
    direct_stage: str,
    fallback_script: str | Path,
    log_name: str,
) -> None:
    """Run a named Python/direct Yosys stage with an explicit Tcl fallback.

    Same-path Yosys Python companions should prefer this helper so the source
    reads as "run this direct stage"; the historical Tcl script is still kept
    as the subprocess/Tcl-compatible pyosys fallback for compatibility.
    """
    run_yosys_script(config, str(fallback_script), log_name, direct_stage=direct_stage)


def run_yosys_direct_stage(config: FlowConfig, stage: str, log_name: str) -> None:
    """Run a named ORFS Yosys stage through direct pyosys.

    This is for Python hook companions that have a real direct-pyosys
    implementation and should not re-enter their Tcl sibling.
    """
    _ensure_dirs(config)
    _ensure_clock_period(config)
    _check_pyosys_safe(config)
    _ensure_pyosys_import_path(config)
    try:
        import pyosys  # noqa: F401
    except ImportError as exc:
        raise YosysModeUnavailable("Python module 'pyosys' is not installed") from exc
    reason = direct_unavailable_reason(config, stage)
    if reason:
        raise YosysModeUnavailable(f"direct pyosys unavailable for {stage}: {reason}")
    _run_yosys_direct_pyosys(config, stage, Path(config.get("LOG_DIR")) / log_name)


def _run_yosys_script_subprocess(config: FlowConfig, script: str, log_name: str) -> None:
    env = _yosys_env(config)
    yosys = config.get("YOSYS_EXE")
    args = [yosys, *shlex.split(config.get("YOSYS_FLAGS")), "-c", script]
    log_path = Path(config.get("LOG_DIR")) / log_name
    log_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"[orfs-python] running yosys: {shlex.join(args)}")
    with log_path.open("w") as log:
        version = subprocess.run([yosys, "-V"], env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
        log.write(version.stdout or "")
        proc = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            log.write(line)
        rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, args)


def _run_yosys_script_pyosys(
    config: FlowConfig,
    script: str,
    log_name: str,
    *,
    direct_stage: str | None = None,
) -> None:
    _check_pyosys_safe(config)
    _ensure_pyosys_import_path(config)
    try:
        import pyosys  # noqa: F401
    except ImportError as exc:
        raise YosysModeUnavailable("Python module 'pyosys' is not installed") from exc

    log_path = Path(config.get("LOG_DIR")) / log_name
    log_path.parent.mkdir(parents=True, exist_ok=True)
    script_path = Path(script)
    if not script_path.is_absolute():
        script_path = script_path.resolve()
    direct_stage = direct_stage or direct_stage_for_script(script_path)
    direct_mode = config.get("ORFS_YOSYS_DIRECT_MODE", "auto").strip().lower()
    if direct_mode not in {"auto", "off", "require"}:
        raise ValueError("ORFS_YOSYS_DIRECT_MODE must be one of auto, off, or require")
    if direct_stage and direct_mode != "off":
        reason = direct_unavailable_reason(config, direct_stage)
        if not reason:
            _run_yosys_direct_pyosys(config, direct_stage, log_path)
            return
        if direct_mode == "require":
            raise YosysModeUnavailable(f"direct pyosys required for {script_path.name}: {reason}")
        print(f"[orfs-python] direct pyosys unavailable for {script_path.name}: {reason}; using Tcl-compatible pyosys")
    elif direct_stage and direct_mode == "off":
        print(f"[orfs-python] direct pyosys disabled for {script_path.name}; using Tcl-compatible pyosys")
    elif direct_mode == "require":
        raise YosysModeUnavailable(f"direct pyosys required but {script_path.name} has no direct implementation")

    command = [
        sys.executable,
        "-m",
        "orfs.pyosys_script_runner",
        "--script",
        str(script_path),
        "--log",
        str(log_path),
    ]
    env = _yosys_env(config)
    env["PYTHONPATH"] = _pyosys_pythonpath(config, env)
    print(f"[orfs-python] running pyosys: {shlex.join(command)}")
    proc = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
    rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, command)


def _run_yosys_direct_pyosys(config: FlowConfig, stage: str, log_path: Path) -> None:
    command = [
        sys.executable,
        "-m",
        "orfs.pyosys_direct_runner",
        "--stage",
        stage,
        "--log",
        str(log_path),
    ]
    env = _yosys_env(config)
    env["PYTHONPATH"] = _pyosys_pythonpath(config, env)
    print(f"[orfs-python] running direct pyosys: {shlex.join(command)}")
    proc = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
    rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, command)


def _check_pyosys_safe(config: FlowConfig) -> None:
    if config.get("SYNTH_NETLIST_FILES"):
        raise YosysModeUnavailable("SYNTH_NETLIST_FILES can exit from Tcl and is kept on subprocess")


def _ensure_pyosys_import_path(config: FlowConfig) -> None:
    for candidate in _pyosys_candidates(config):
        package_dir = candidate / "pyosys"
        if (package_dir / "__init__.py").exists() and (package_dir / "libyosys.so").exists():
            path = str(candidate)
            if path not in sys.path:
                sys.path.insert(0, path)
            return


def _pyosys_pythonpath(config: FlowConfig, env: dict[str, str]) -> str:
    paths = []
    for candidate in _pyosys_candidates(config):
        package_dir = candidate / "pyosys"
        if (package_dir / "__init__.py").exists() and (package_dir / "libyosys.so").exists():
            paths.append(str(candidate))
    current = env.get("PYTHONPATH", "")
    if current:
        paths.append(current)
    return os.pathsep.join(dict.fromkeys(paths))


def _pyosys_candidates(config: FlowConfig) -> list[Path]:
    candidates = []
    configured = config.get("PYOSYS_PATH")
    if configured:
        candidates.append(Path(configured))

    repo_root = config.repo_root
    candidates.extend(
        [
            repo_root / "tools" / "yosys",
            repo_root / "tools" / "install" / "yosys" / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages",
            repo_root / "tools" / "install" / "yosys" / "lib" / "python3" / "site-packages",
        ]
    )
    return candidates


def _yosys_env(config: FlowConfig) -> dict[str, str]:
    env = config.export_env()
    plugin = _resolve_slang_plugin(config, env)
    if plugin:
        env["SLANG_PLUGIN_PATH"] = str(plugin)
    return env


def _resolve_slang_plugin(config: FlowConfig, env: dict[str, str]) -> Path | None:
    requested = env.get("SLANG_PLUGIN_PATH", "").strip()
    if requested and requested not in {"slang", "slang.so"}:
        path = Path(requested)
        if path.exists():
            return path.resolve()

    candidates = [
        config.repo_root / "tools" / "install" / "yosys" / "share" / "yosys" / "plugins" / "slang.so",
        config.repo_root / "tools" / "yosys-slang" / "build" / "slang.so",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    return None


def copy_sdc(config: FlowConfig, dst_name: str = "1_2_yosys.sdc") -> None:
    src = resolve_flow_path(config, config.get("SDC_FILE"))
    dst = Path(config.get("RESULTS_DIR")) / dst_name
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def resolve_flow_path(config: FlowConfig, value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute() or path.exists():
        return path
    return config.flow_home / path


def _ensure_dirs(config: FlowConfig) -> None:
    for key in ("RESULTS_DIR", "LOG_DIR", "REPORTS_DIR", "OBJECTS_DIR"):
        Path(config.get(key)).mkdir(parents=True, exist_ok=True)


def _ensure_clock_period(config: FlowConfig) -> None:
    output = Path(config.get("SDC_FILE_CLOCK_PERIOD"))
    output.parent.mkdir(parents=True, exist_ok=True)
    period = config.get("ABC_CLOCK_PERIOD_IN_PS")
    if not period:
        sdc = Path(config.get("SDC_FILE"))
        if sdc.exists():
            period = _extract_clock_period(sdc.read_text())
    if period:
        output.write_text(period + "\n")


def _extract_clock_period(text: str) -> str:
    for line in text.splitlines():
        match = re.search(r"^\s*set\s+clk_period\s+(\S+)", line)
        if match:
            return match.group(1)
        match = re.search(r"-period\s+(\S+)", line)
        if match:
            return match.group(1)
    return ""


@contextmanager
def _temporary_environ(values: dict[str, str]):
    previous = os.environ.copy()
    os.environ.update(values)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(previous)


def _yosys_path_token(path: str | Path) -> str:
    value = str(path)
    if re.search(r"\s", value):
        raise YosysModeUnavailable(f"pyosys path contains whitespace and cannot be passed safely: {value}")
    return value
