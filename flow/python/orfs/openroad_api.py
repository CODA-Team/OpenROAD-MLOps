# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from functools import wraps


REPO_ROOT = Path(__file__).resolve().parents[3]
OPENROAD_PYTHON_PACKAGE = REPO_ROOT / "tools" / "OpenROAD" / "python" / "openroad"


def _looks_like_design(value) -> bool:
    return value.__class__.__name__ == "Design" and hasattr(value, "getBlock")


def _drop_design_arg(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if args and _looks_like_design(args[0]):
            args = args[1:]
        return fn(*args, **kwargs)

    return wrapper


def _load_openroad_commands_module():
    commands_py = OPENROAD_PYTHON_PACKAGE / "commands.py"
    if not commands_py.exists():
        return None

    package_path = str(OPENROAD_PYTHON_PACKAGE)
    if package_path not in sys.path:
        sys.path.insert(0, package_path)

    module_name = "_orfs_openroad_commands_facade"
    if module_name in sys.modules:
        return sys.modules[module_name]

    spec = importlib.util.spec_from_file_location(module_name, commands_py)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except ImportError:
        sys.modules.pop(module_name, None)
        return None
    return module


def _install_facade_commands(ord_module) -> None:
    commands = _load_openroad_commands_module()
    if commands is None:
        return
    override_existing = True
    for name in getattr(commands, "__all__", []):
        if hasattr(ord_module, name) and not override_existing:
            continue
        value = getattr(commands, name, None)
        if callable(value):
            setattr(ord_module, name, value)


def install_openroad_aliases(ord_module) -> None:
    """Expose foo_py helper functions as foo for Python ORFS stages."""
    for name in dir(ord_module):
        if not name.endswith("_py"):
            continue
        public = name[:-3]
        if public and not hasattr(ord_module, public):
            setattr(ord_module, public, _drop_design_arg(getattr(ord_module, name)))

    if hasattr(ord_module, "write_sdc_py"):
        def write_sdc(_design, filename, map_hpins=False, compatible=False, digits=4, gzip=False, no_timestamp=False):
            return ord_module.write_sdc_py(str(filename), map_hpins, compatible, digits, gzip, no_timestamp)

        ord_module.write_sdc = write_sdc

    if hasattr(ord_module, "write_verilog_py"):
        def write_verilog(
            _design,
            filename,
            include_pwr_gnd=False,
            remove_cell_patterns=None,
            remove_cells=None,
            **_kwargs,
        ):
            patterns = remove_cells if remove_cells is not None else remove_cell_patterns
            return ord_module.write_verilog_py(str(filename), include_pwr_gnd, patterns or [])

        ord_module.write_verilog = write_verilog

    if hasattr(ord_module, "set_layer_rc_py"):
        def set_layer_rc(_design, layer=None, via=None, corner=None, resistance=0.0, capacitance=0.0, **_kwargs):
            return ord_module.set_layer_rc_py(layer or "", via or "", corner or "", resistance, capacitance)

        ord_module.set_layer_rc = set_layer_rc

    if hasattr(ord_module, "set_wire_rc_py"):
        def set_wire_rc(
            _design,
            clock=False,
            signal=False,
            layer=None,
            layers=None,
            corner=None,
            resistance=0.0,
            capacitance=0.0,
            horizontal_resistance=0.0,
            horizontal_capacitance=0.0,
            vertical_resistance=0.0,
            vertical_capacitance=0.0,
            **_kwargs,
        ):
            return ord_module.set_wire_rc_py(
                clock,
                signal,
                layer or "",
                layers or [],
                corner or "",
                resistance,
                capacitance,
                horizontal_resistance,
                horizontal_capacitance,
                vertical_resistance,
                vertical_capacitance,
            )

        ord_module.set_wire_rc = set_wire_rc

    if hasattr(ord_module, "estimate_parasitics_py"):
        def estimate_parasitics(_design, placement=False, global_routing=False, **_kwargs):
            source = "placement" if placement else "global_routing" if global_routing else ""
            return ord_module.estimate_parasitics_py(source, "")

        ord_module.estimate_parasitics = estimate_parasitics

    if hasattr(ord_module, "set_clock_latency_py"):
        def set_clock_latency(
            _design,
            delay,
            objects,
            source=False,
            clock=None,
            rise=False,
            fall=False,
            min=False,
            max=False,
            early=False,
            late=False,
            **_kwargs,
        ):
            return ord_module.set_clock_latency_py(delay, objects, source, clock or "", rise, fall, min, max, early, late)

        ord_module.set_clock_latency = set_clock_latency

    if hasattr(ord_module, "set_dont_use_py"):
        def set_dont_use(_design, lib_cells, dont_use=True):
            if lib_cells is None:
                patterns = []
            elif isinstance(lib_cells, str):
                patterns = lib_cells.split()
            else:
                patterns = list(lib_cells)
            return ord_module.set_dont_use_py(patterns, bool(dont_use))

        ord_module.set_dont_use = set_dont_use

    if not hasattr(ord_module, "remove_buffers"):
        def remove_buffers(design, instances=None):
            if instances:
                raise NotImplementedError("remove_buffers with an instance list needs a direct Python binding")
            resizer = design.getResizer()
            if hasattr(resizer, "removeBuffersAll"):
                return resizer.removeBuffersAll()
            raise NotImplementedError(
                "remove_buffers needs the Python Resizer.removeBuffersAll binding"
            )

        ord_module.remove_buffers = remove_buffers

    if hasattr(ord_module, "get_lib_pins_py"):
        def get_lib_pins(_design, patterns, regexp=False, nocase=False, quiet=False):
            if patterns is None:
                patterns = ["*/*/*"]
            elif isinstance(patterns, str):
                patterns = [patterns]
            return ord_module.get_lib_pins_py(patterns, regexp, nocase, quiet)

        ord_module.get_lib_pins = get_lib_pins

    if hasattr(ord_module, "report_cell_usage_py"):
        def report_cell_usage(_design, module_inst=None, verbose=False, file=None, stage=None):
            return ord_module.report_cell_usage_py(
                module_inst or "",
                bool(verbose),
                file or "",
                stage or "",
            )

        ord_module.report_cell_usage = report_cell_usage

    _install_facade_commands(ord_module)
