# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.config import load_flow_config
from orfs.yosys_direct import direct_unavailable_reason
from orfs.yosys_helpers import _ensure_pyosys_import_path, _pyosys_pythonpath, _resolve_slang_plugin


@dataclass
class CheckResult:
    name: str
    status: str
    detail: str


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check runtime prerequisites for the Python ORFS flow.")
    parser.add_argument(
        "--design-config",
        default="designs/nangate45/gcd/config.mk",
        help="Design config.mk path, relative to flow/ unless absolute.",
    )
    parser.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Override one flow variable. May be passed multiple times.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    args = parser.parse_args(argv)

    config = load_flow_config(args.design_config, overrides=_parse_overrides(args.overrides))
    results = [
        _check_executable("openroad executable", config.get("OPENROAD_EXE"), ["-version"]),
        _check_executable("yosys executable", config.get("YOSYS_EXE"), ["-V"]),
        _check_pyosys(config),
        _check_direct_pyosys_policy(config),
        _check_slang_plugin(config),
        _check_openroad_build_dependencies(config.get("OPENROAD_EXE")),
        _check_openroad_python(config.get("OPENROAD_EXE")),
        _check_openroad_tcl_python_command(config.get("OPENROAD_EXE")),
        _check_gui_python_bridge_source(),
    ]

    if args.json:
        print(json.dumps([asdict(result) for result in results], indent=2, sort_keys=True))
    else:
        for result in results:
            print(f"{result.status.upper():4} {result.name}: {result.detail}")
    return 1 if any(result.status == "fail" for result in results) else 0


def _parse_overrides(items: list[str]) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise SystemExit(f"--set requires KEY=VALUE, got {item!r}")
        key, value = item.split("=", 1)
        if not key:
            raise SystemExit("--set requires a non-empty KEY")
        overrides[key] = value
    return overrides


def _check_executable(name: str, executable: str, version_args: list[str]) -> CheckResult:
    path = Path(executable)
    if not path.exists():
        return CheckResult(name, "fail", f"{executable} does not exist")
    if not path.is_file():
        return CheckResult(name, "fail", f"{executable} is not a file")
    try:
        proc = subprocess.run(
            [executable, *version_args],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=15,
            check=False,
        )
    except Exception as exc:
        return CheckResult(name, "fail", f"{type(exc).__name__}: {exc}")
    output = " ".join((proc.stdout or "").split())
    if proc.returncode != 0:
        return CheckResult(name, "fail", output or f"exit code {proc.returncode}")
    return CheckResult(name, "pass", output or "version command succeeded")


def _check_import(module: str, *, required: bool) -> CheckResult:
    spec = importlib.util.find_spec(module)
    if spec is None:
        status = "fail" if required else "warn"
        return CheckResult(module, status, f"Python module {module!r} is not importable")
    return CheckResult(module, "pass", f"found at {spec.origin}")


def _check_pyosys(config) -> CheckResult:
    _ensure_pyosys_import_path(config)
    spec = importlib.util.find_spec("pyosys")
    if spec is None:
        return CheckResult("pyosys", "warn", "Python module 'pyosys' is not importable")

    env = config.export_env()
    pythonpath = _pyosys_pythonpath(config, env)
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "from pyosys import libyosys as ys; print('pyosys-ok', hasattr(ys, 'run_pass'))",
            ],
            env={**env, "PYTHONPATH": pythonpath},
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=20,
            check=False,
        )
    except Exception as exc:
        return CheckResult("pyosys", "warn", f"{type(exc).__name__}: {exc}")

    output = " ".join((proc.stdout or "").split())
    if proc.returncode != 0:
        return CheckResult("pyosys", "warn", output or f"exit code {proc.returncode}")
    return CheckResult("pyosys", "pass", output or f"found at {spec.origin}")


def _check_slang_plugin(config) -> CheckResult:
    plugin = _resolve_slang_plugin(config, config.export_env())
    if not plugin:
        return CheckResult("yosys slang plugin", "warn", "slang.so not found; designs using SYNTH_HDL_FRONTEND=slang need it")

    yosys = config.get("YOSYS_EXE")
    try:
        proc = subprocess.run(
            [yosys, "-p", "plugin -i slang; help read_slang"],
            env={**config.export_env(), "SLANG_PLUGIN_PATH": str(plugin)},
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=30,
            check=False,
        )
    except Exception as exc:
        return CheckResult("yosys slang plugin", "warn", f"{type(exc).__name__}: {exc}")

    output = " ".join((proc.stdout or "").split())
    if proc.returncode != 0 or "read_slang" not in output:
        return CheckResult("yosys slang plugin", "warn", output or f"exit code {proc.returncode}")
    return CheckResult("yosys slang plugin", "pass", f"loaded {plugin}")


def _check_direct_pyosys_policy(config) -> CheckResult:
    experimental = replace(
        config,
        values={**config.values, "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1"},
    )
    canonicalize_reason = direct_unavailable_reason(config, "canonicalize")
    synth_default_reason = direct_unavailable_reason(config, "synth")
    synth_experimental_reason = direct_unavailable_reason(experimental, "synth")
    details = [
        _stage_detail("canonicalize", canonicalize_reason),
        _stage_detail("synth default", synth_default_reason),
        _stage_detail("synth with experimental direct", synth_experimental_reason),
    ]

    required = config.get("ORFS_YOSYS_DIRECT_MODE").strip().lower() == "require"
    hard_reasons = [reason for reason in (canonicalize_reason, synth_experimental_reason) if reason]
    if required and hard_reasons:
        return CheckResult("direct pyosys policy", "fail", "; ".join(details))
    if hard_reasons:
        return CheckResult("direct pyosys policy", "warn", "; ".join(details))
    return CheckResult("direct pyosys policy", "pass", "; ".join(details))


def _stage_detail(name: str, reason: str) -> str:
    return f"{name}=direct" if not reason else f"{name}=fallback ({reason})"


def _check_openroad_python(openroad: str) -> CheckResult:
    path = Path(openroad)
    if not path.exists():
        return CheckResult("openroad -python", "fail", f"{openroad} does not exist")
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as script:
        script.write("import openroad as ord\nprint('openroad-python-ok')\n")
        script_path = script.name
    try:
        proc = subprocess.run(
            [openroad, "-exit", "-no_init", "-python", script_path],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=20,
            check=False,
        )
    except Exception as exc:
        return CheckResult("openroad -python", "fail", f"{type(exc).__name__}: {exc}")
    finally:
        Path(script_path).unlink(missing_ok=True)
    output = " ".join((proc.stdout or "").split())
    if proc.returncode != 0:
        return CheckResult("openroad -python", "fail", output or f"exit code {proc.returncode}")
    if "openroad-python-ok" not in output:
        return CheckResult("openroad -python", "fail", output or "Python probe output missing")
    return CheckResult("openroad -python", "pass", "embedded Python imports openroad")


def _check_openroad_tcl_python_command(openroad: str) -> CheckResult:
    path = Path(openroad)
    if not path.exists():
        return CheckResult("openroad Tcl python command", "fail", f"{openroad} does not exist")
    with tempfile.NamedTemporaryFile("w", suffix=".tcl", delete=False) as script:
        script.write(
            "python {\n"
            "import sys\n"
            "sys.stdout.write('tcl-python-command-ok\\n')\n"
            "sys.stdout.write('tcl-result ' + tcl('expr {2 + 3}') + '\\n')\n"
            "sys.stdout.write('design-global ' + str('design' in globals()) + '\\n')\n"
            "sys.stdout.write('design-handle ' + str(design is not None) + '\\n')\n"
            "sys.stdout.flush()\n"
            "}\n"
        )
        script_path = script.name
    try:
        proc = subprocess.run(
            [openroad, "-exit", "-no_init", script_path],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=20,
            check=False,
        )
    except Exception as exc:
        return CheckResult("openroad Tcl python command", "fail", f"{type(exc).__name__}: {exc}")
    finally:
        Path(script_path).unlink(missing_ok=True)
    output = " ".join((proc.stdout or "").split())
    if proc.returncode != 0:
        return CheckResult("openroad Tcl python command", "fail", output or f"exit code {proc.returncode}")
    expected = ("tcl-python-command-ok", "tcl-result 5", "design-global True")
    missing = [item for item in expected if item not in output]
    if missing:
        return CheckResult("openroad Tcl python command", "fail", f"missing {missing}; output: {output}")
    if "design-handle True" not in output:
        return CheckResult(
            "openroad Tcl python command",
            "pass",
            "Tcl python command and tcl() helper work; headless probe has no current design handle",
        )
    return CheckResult("openroad Tcl python command", "pass", "Tcl python command, tcl() helper, and design handle work")


def _check_openroad_build_dependencies(openroad: str) -> CheckResult:
    details: list[str] = []
    failures: list[str] = []
    warnings: list[str] = []

    build_dir = _infer_build_dir(openroad)
    cache = build_dir / "CMakeCache.txt"
    cache_values = _read_cmake_cache(cache)
    if cache_values:
        gui = cache_values.get("BUILD_GUI", "")
        python = cache_values.get("BUILD_PYTHON", "")
        details.append(f"BUILD_GUI={gui or 'unknown'}")
        details.append(f"BUILD_PYTHON={python or 'unknown'}")
        details.append(f"ortools_DIR={cache_values.get('ortools_DIR', 'unknown')}")
        details.append(f"Boost_DIR={cache_values.get('Boost_DIR', 'unknown')}")
        if gui == "OFF":
            warnings.append("existing build has BUILD_GUI=OFF, so GUI console runtime still needs a GUI build")
    else:
        warnings.append(f"no CMake cache found at {cache}")

    ortools_dir = Path(cache_values.get("ortools_DIR", "/opt/or-tools/lib/cmake/ortools"))
    ortools_version = _cmake_package_version(ortools_dir / "ortoolsConfigVersion.cmake")
    ortools_lib = _ortools_library_from_config(ortools_dir / "ortoolsConfig.cmake")
    if ortools_lib is None:
        ortools_lib = Path("/opt/or-tools/lib/libortools.so")
    ortools_lib_target = ""
    if ortools_lib.exists():
        ortools_lib_target = Path(ortools_lib).resolve().name
    if ortools_version:
        details.append(f"ortools CMake package={ortools_version}")
    if ortools_lib_target:
        details.append(f"libortools.so -> {ortools_lib_target}")
    if ortools_version and ortools_lib_target and ortools_version not in ortools_lib_target:
        failures.append(
            f"OR-Tools CMake package is {ortools_version}, but libortools.so resolves to {ortools_lib_target}"
        )

    compile_commands = build_dir / "compile_commands.json"
    if compile_commands.exists():
        text = compile_commands.read_text(errors="ignore")
        has_opt_boost = "/opt/or-tools/include" in text
        has_usr_local_boost = "/usr/local/include/boost" in text or "/usr/local/include" in text
        if has_opt_boost and has_usr_local_boost:
            failures.append("compile commands mix /opt/or-tools/include and /usr/local/include Boost headers")
    else:
        warnings.append(f"no compile_commands.json found at {compile_commands}")

    if failures:
        return CheckResult("OpenROAD build dependencies", "fail", "; ".join(failures + details + warnings))
    if warnings:
        return CheckResult("OpenROAD build dependencies", "warn", "; ".join(details + warnings))
    return CheckResult("OpenROAD build dependencies", "pass", "; ".join(details) or "no dependency issues detected")


def _infer_build_dir(openroad: str) -> Path:
    path = Path(openroad)
    if path.exists() and path.parent.name == "bin":
        return path.parent.parent
    return REPO / "tools" / "OpenROAD" / "build"


def _ortools_library_from_config(path: Path) -> Path | None:
    if not path.exists():
        return None
    for line in path.read_text(errors="ignore").splitlines():
        line = line.strip()
        if "IMPORTED_LOCATION" not in line or "libortools" not in line:
            continue
        parts = line.split('"')
        for part in parts:
            if "libortools" in part:
                return Path(part)
    return None


def _check_gui_python_bridge_source() -> CheckResult:
    checks = {
        REPO / "tools" / "OpenROAD" / "src" / "Main.cc": (
            "ScopedPythonGil",
            "PyGILState_Ensure",
            'Tcl_CreateCommand(interp, "python", pythonTclCmd',
            'Tcl_CreateCommand(interp, "py", pythonTclCmd',
            'PyDict_SetItemString(globals, "tcl", tcl_func)',
            'value_chars ? value_chars : "Python error"',
        ),
        REPO / "tools" / "OpenROAD" / "src" / "OpenRoad-py.i": (
            "current_design_handle_py",
            'Tcl_GetAssocData(interp, "design", nullptr)',
        ),
    }
    missing: list[str] = []
    for path, needles in checks.items():
        if not path.exists():
            missing.append(str(path))
            continue
        text = path.read_text()
        for needle in needles:
            if needle not in text:
                missing.append(f"{path}: {needle}")
    if missing:
        return CheckResult("GUI Python bridge source", "fail", "; ".join(missing))
    return CheckResult("GUI Python bridge source", "pass", "python/py Tcl commands and current design handle markers found")


def _read_cmake_cache(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(errors="ignore").splitlines():
        if not line or line.startswith(("#", "//")) or "=" not in line:
            continue
        key_type, value = line.split("=", 1)
        key = key_type.split(":", 1)[0]
        values[key] = value
    return values


def _cmake_package_version(path: Path) -> str:
    if not path.exists():
        return ""
    for line in path.read_text(errors="ignore").splitlines():
        line = line.strip()
        if line.startswith("set(PACKAGE_VERSION"):
            parts = line.split('"')
            if len(parts) >= 2:
                return parts[1]
    return ""


if __name__ == "__main__":
    raise SystemExit(main())
