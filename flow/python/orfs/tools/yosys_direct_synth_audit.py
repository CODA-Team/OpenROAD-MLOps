# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))


@dataclass(frozen=True)
class SynthAuditSpec:
    name: str
    tcl_script: str
    tcl_tokens: tuple[str, ...]
    python_files: tuple[str, ...]
    python_tokens: tuple[str, ...]
    expected_status: str
    note: str


@dataclass
class SynthAuditItem:
    name: str
    tcl_script: str
    python_files: list[str]
    status: str
    expected_status: str
    tcl_missing: list[str]
    python_missing: list[str]
    note: str


@dataclass
class SynthAuditReport:
    items: list[SynthAuditItem]


SPECS: tuple[SynthAuditSpec, ...] = (
    SynthAuditSpec(
        name="canonicalize source/hierarchy/write_rtlil",
        tcl_script="flow/scripts/synth_canonicalize.tcl",
        tcl_tokens=("read_design_sources", "hierarchy -check -top", "opt_clean -purge", "write_rtlil"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=(
            "def run_canonicalize",
            "self._read_design_sources()",
            'self.run("hierarchy", "-check", "-top"',
            'self.run("opt_clean", "-purge")',
            '"1_1_yosys_canonicalize.rtlil"',
        ),
        expected_status="direct",
        note="Common canonicalize path is direct pyosys unless policy keeps a Tcl hook on Tcl-compatible Yosys.",
    ),
    SynthAuditSpec(
        name="repeatable canonical RTLIL src cleanup",
        tcl_script="flow/scripts/synth_canonicalize.tcl",
        tcl_tokens=("SYNTH_REPEATABLE_BUILD", "setattr -unset src *", "setattr -mod -unset src *"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=(
            '"SYNTH_REPEATABLE_BUILD"',
            'self.run("setattr", "-unset", "src", "*")',
            'self.run("setattr", "-mod", "-unset", "src", "*")',
        ),
        expected_status="direct",
        note="Direct canonicalize mirrors the Tcl repeatable-build cleanup before writing the canonical RTLIL.",
    ),
    SynthAuditSpec(
        name="design-specific canonicalize hook",
        tcl_script="flow/scripts/synth_canonicalize.tcl",
        tcl_tokens=("source_env_var_if_exists SYNTH_CANONICALIZE_TCL",),
        python_files=(
            "flow/python/orfs/yosys_direct.py",
            "flow/python/orfs/yosys/direct_policy.py",
            "flow/designs/asap7/cva6/canonicalize.tcl",
            "flow/designs/asap7/cva6/canonicalize.py",
        ),
        python_tokens=(
            "def _run_canonicalize_hook",
            "def _run_python_pyosys_hook",
            "def direct_python_hook_for_script",
            "def run_pyosys",
            "def run_asap7_cva6_canonicalize",
            "asap7_cva6_canonicalize",
            "delete cva6/o:rvfi_probes_o*",
        ),
        expected_status="direct",
        note="The referenced asap7/cva6 SYNTH_CANONICALIZE_TCL hook now has a same-path run_pyosys Python hook; unknown Tcl hooks still fall back.",
    ),
    SynthAuditSpec(
        name="standard-cell liberty loading",
        tcl_script="flow/scripts/synth_stdcells.tcl",
        tcl_tokens=("read_liberty -overwrite -setattr liberty_cell -lib", "-unit_delay -wb", "UNSET_ABC9_BOX_CELLS"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=("def _read_stdcells", '"read_liberty"', '"-unit_delay"', '"UNSET_ABC9_BOX_CELLS"'),
        expected_status="direct",
        note="Direct frontend setup imports the same liberty views and can unset abc9_box.",
    ),
    SynthAuditSpec(
        name="default Verilog frontend",
        tcl_script="flow/scripts/synth_preamble.tcl",
        tcl_tokens=("verilog_defaults -push", "read_verilog -defer -sv", "chparam -set", "SYNTH_BLACKBOXES"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=("def _read_verilog", '"verilog_defaults"', '"read_verilog"', '"-defer"', '"-sv"', '"chparam"', '"blackbox"'),
        expected_status="direct",
        note="Direct pyosys covers ORFS default Verilog source loading and parameter/blackbox handling.",
    ),
    SynthAuditSpec(
        name="slang frontend",
        tcl_script="flow/scripts/synth_preamble.tcl",
        tcl_tokens=("plugin -i", "read_slang", "SYNTH_SLANG_ARGS", "--blackboxed-module", "setattr -unset init"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=("def _read_slang", '"plugin"', '"read_slang"', '"SYNTH_SLANG_ARGS"', '"--blackboxed-module"', '"setattr"', '"init"'),
        expected_status="direct",
        note="Slang canonicalize has a current gf180/ibex A/B proof in the regression matrix.",
    ),
    SynthAuditSpec(
        name="verific frontend",
        tcl_script="flow/scripts/synth_preamble.tcl",
        tcl_tokens=("SYNTH_HDL_FRONTEND verific", "verific -sv2012", "verific -import"),
        python_files=("flow/python/orfs/yosys/direct_policy.py",),
        python_tokens=("verific frontend is kept on Tcl-compatible Yosys", 'config.get("SYNTH_HDL_FRONTEND") == "verific"'),
        expected_status="tcl-compatible-fallback",
        note="Direct pyosys intentionally does not claim Verific support; policy routes it to Tcl-compatible Yosys.",
    ),
    SynthAuditSpec(
        name="cached netlist shortcut",
        tcl_script="flow/scripts/synth_preamble.tcl",
        tcl_tokens=("SYNTH_NETLIST_FILES", "RESULTS_DIR)/1_2_yosys.v", "CACHED_REPORTS"),
        python_files=("flow/python/orfs/flow_stages/yosys.py", "flow/python/orfs/yosys/direct_policy.py"),
        python_tokens=("def _copy_cached_netlist", '"SYNTH_NETLIST_FILES"', '"1_2_yosys.v"', '"1_synth.sdc"', "CACHED_REPORTS"),
        expected_status="python-stage",
        note="Cached gate-level netlists exit before Yosys in Tcl; Python flow handles them as a stage shortcut.",
    ),
    SynthAuditSpec(
        name="checkpoint, partition blackbox, hierarchy, gut",
        tcl_script="flow/scripts/synth.tcl",
        tcl_tokens=("read_checkpoint", "catch { blackbox", "hierarchy -check -top", "SYNTH_GUT", "delete $::env(DESIGN_NAME)/c:*"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=("def _read_checkpoint", "self.try_run(\"blackbox\"", 'self.run("hierarchy", "-check", "-top"', '"SYNTH_GUT"', '"delete"'),
        expected_status="direct",
        note="Partition checkpoint behavior is represented directly, including tolerant partition blackboxing.",
    ),
    SynthAuditSpec(
        name="keep modules and hierarchy separator",
        tcl_script="flow/scripts/synth.tcl",
        tcl_tokens=("SYNTH_KEEP_MODULES", "setattr -mod -set keep_hierarchy 1", "SYNTH_HIER_SEPARATOR", "scratchpad -set flatten.separator"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=('"SYNTH_KEEP_MODULES"', '"keep_hierarchy"', '"SYNTH_HIER_SEPARATOR"', '"scratchpad"', '"flatten.separator"'),
        expected_status="direct",
        note="Direct synth preserves explicit keep modules and custom flatten separator setup.",
    ),
    SynthAuditSpec(
        name="synth -run range expansion",
        tcl_script="flow/scripts/synth.tcl",
        tcl_tokens=("synth -flatten -run :fine", "synth -flatten -run coarse:fine", "synth -run :fine"),
        python_files=("flow/python/orfs/yosys_direct.py", "flow/python/orfs/yosys/direct_synth.py"),
        python_tokens=("def _run_synth_range", 'labels = ["begin", "coarse", "fine", "check"]', 'self.run("proc")', 'self.run("memory", "-nomap"', "self._techmap_cmd", "SynthOptions.from_args"),
        expected_status="direct",
        note="ORFS-used Yosys synth ranges are expanded into explicit pyosys pass calls.",
    ),
    SynthAuditSpec(
        name="hierarchical keep_hierarchy and min-cost",
        tcl_script="flow/scripts/synth.tcl",
        tcl_tokens=("SYNTH_HIERARCHICAL", "SYNTH_MINIMUM_KEEP_SIZE", "convert_liberty_areas", "keep_hierarchy -min_cost"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=('"SYNTH_HIERARCHICAL"', '"SYNTH_MINIMUM_KEEP_SIZE"', "def _convert_liberty_areas", '"keep_hierarchy"', '"-min_cost"'),
        expected_status="direct",
        note="Basic and min-cost hierarchical paths are both equivalent in the current regression matrix.",
    ),
    SynthAuditSpec(
        name="mock large memories and mem.json",
        tcl_script="flow/scripts/synth.tcl",
        tcl_tokens=("SYNTH_MOCK_LARGE_MEMORIES", "memory_collect", "SYNTH_MEMORY_MAX_BITS", "json -o", "mem_dump.py"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=('"SYNTH_MOCK_LARGE_MEMORIES"', "def _mock_large_memories", '"memory_collect"', '"SYNTH_MEMORY_MAX_BITS"', '"json"', '"mem_dump.py"'),
        expected_status="direct",
        note="Direct pyosys mutates oversize memories through the pyosys design API and emits the same reports.",
    ),
    SynthAuditSpec(
        name="retime branch",
        tcl_script="flow/scripts/synth.tcl",
        tcl_tokens=("SYNTH_RETIME_MODULES", "abc -dff -script", "abc_retime.script"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=('"SYNTH_RETIME_MODULES"', '"abc"', '"-dff"', '"abc_retime.script"'),
        expected_status="direct",
        note="Current quick regression proves the retime branch output is bit-identical for nangate45/gcd.",
    ),
    SynthAuditSpec(
        name="wrapped and swapped arithmetic operators",
        tcl_script="flow/scripts/synth_wrap_operators.tcl",
        tcl_tokens=("deferred_cells", "SYNTH_WRAPPED_ADDERS", "wrapcell", "abc9_box", "design_has_extracted_operators"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=("def _wrap_operators", "SYNTH_WRAPPED_ADDERS", '"wrapcell"', '"abc9_box"', "def _design_has_extracted_operators"),
        expected_status="direct",
        note="Wrapped/swap probes are part of the curated direct regression matrix.",
    ),
    SynthAuditSpec(
        name="second fine replay trace and noabc path",
        tcl_script="flow/scripts/synth.tcl",
        tcl_tokens=("run_second_fine_replay_with_trace", "synth -top $::env(DESIGN_NAME) -run fine: -noabc", "second_fine_replay_after_techmap"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=("diagnostic_label=\"second_fine_replay\"", '"fine"', "noabc=True", "diagnostic_label}_after_techmap"),
        expected_status="direct",
        note="Trace labels are intentionally mirrored on both paths for root-cause work.",
    ),
    SynthAuditSpec(
        name="cleanup, rename, adder/latch/DFF mapping",
        tcl_script="flow/scripts/synth.tcl",
        tcl_tokens=("chformal -remove", "renames -wire", "ADDER_MAP_FILE", "LATCH_MAP_FILE", "DFF_LIB_FILE", "DFF_MAP_FILE"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=('"chformal"', '"rename"', '"ADDER_MAP_FILE"', '"LATCH_MAP_FILE"', '"DFF_LIB_FILE"', '"DFF_MAP_FILE"', "def _dfflegalize_args"),
        expected_status="direct",
        note="Direct path maps cleanup and technology mapping commands to native pyosys pass calls.",
    ),
    SynthAuditSpec(
        name="pre/post ABC debug dumps and ABC selection",
        tcl_script="flow/scripts/synth.tcl",
        tcl_tokens=("ORFS_YOSYS_DEBUG_RTLIL_DUMPS", "ORFS_YOSYS_DEBUG_DUMPS", "abc {*}$abc_args", "abc_new"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=("def _dump_debug_design", '"ORFS_YOSYS_DEBUG_RTLIL_DUMPS"', '"ORFS_YOSYS_DEBUG_DUMPS"', '"abc"', '"abc_new"'),
        expected_status="direct",
        note="BLIF debug dumps are available but documented as potentially perturbing object/order-sensitive results.",
    ),
    SynthAuditSpec(
        name="ABC args, constraint file, and debug flags",
        tcl_script="flow/scripts/synth_preamble.tcl",
        tcl_tokens=("set abc_args", "abc.constr", "SDC_FILE_CLOCK_PERIOD", "ORFS_YOSYS_ABC_DEBUG", "-nocleanup -showtmp"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=("def _abc_args", '"abc.constr"', '"SDC_FILE_CLOCK_PERIOD"', '"ORFS_YOSYS_ABC_DEBUG"', '"-nocleanup"', '"-showtmp"'),
        expected_status="direct",
        note="Direct pyosys builds the same ABC constraint/script argument set in Python.",
    ),
    SynthAuditSpec(
        name="final clean, reports, checks, outputs",
        tcl_script="flow/scripts/synth.tcl",
        tcl_tokens=("splitnets", "opt_clean -purge", "hilomap -singleton", "SYNTH_INSBUF", "synth_check.txt", "synth_stat.txt", "check -assert -mapped", "write_verilog -nohex -nodec", "1_synth.sdc"),
        python_files=("flow/python/orfs/yosys_direct.py",),
        python_tokens=('"splitnets"', '"opt_clean"', '"hilomap"', '"SYNTH_INSBUF"', '"synth_check.txt"', '"synth_stat.txt"', '"check"', '"write_verilog"', '"1_synth.sdc"'),
        expected_status="direct",
        note="Final reporting and output artifacts are produced by direct pyosys for runnable direct synth scenarios.",
    ),
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit source-level coverage of ORFS synth Tcl behavior by direct pyosys.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument("--strict", action="store_true", help="Fail if any expected evidence token is missing.")
    args = parser.parse_args(argv)

    report = audit_synth_coverage()
    if args.json:
        print(json.dumps(asdict(report), indent=2, sort_keys=True))
    else:
        _print_report(report)

    if args.strict and missing_evidence_items(report):
        return 1
    return 0


def audit_synth_coverage() -> SynthAuditReport:
    return SynthAuditReport(items=_audit_items())


def missing_evidence_items(report: SynthAuditReport) -> list[SynthAuditItem]:
    return [item for item in report.items if item.status == "missing-evidence"]


def _audit_items() -> list[SynthAuditItem]:
    return [_audit_item(spec) for spec in SPECS]


def _audit_item(spec: SynthAuditSpec) -> SynthAuditItem:
    tcl_text = _read(spec.tcl_script)
    python_text = "\n".join(_read(path) for path in spec.python_files)
    tcl_missing = [token for token in spec.tcl_tokens if token not in tcl_text]
    python_missing = [token for token in spec.python_tokens if token not in python_text]
    status = "missing-evidence" if tcl_missing or python_missing else spec.expected_status
    return SynthAuditItem(
        name=spec.name,
        tcl_script=spec.tcl_script,
        python_files=list(spec.python_files),
        status=status,
        expected_status=spec.expected_status,
        tcl_missing=tcl_missing,
        python_missing=python_missing,
        note=spec.note,
    )


def _read(path: str) -> str:
    return (REPO / path).read_text(errors="replace")


def _print_report(report: SynthAuditReport) -> None:
    print(f"synth Tcl/direct audit items: {len(report.items)}")
    for item in report.items:
        print(f"  {item.status}: {item.name}")
        print(f"    Tcl:    {item.tcl_script}")
        print(f"    Python: {', '.join(item.python_files)}")
        print(f"    note:   {item.note}")
        if item.tcl_missing:
            print(f"    missing Tcl evidence: {item.tcl_missing}")
        if item.python_missing:
            print(f"    missing Python evidence: {item.python_missing}")


if __name__ == "__main__":
    raise SystemExit(main())
