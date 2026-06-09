# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class TclToPythonMapping:
    tcl_file: str
    tcl_lines: str
    behavior: str
    python_files: list[str]
    python_symbols: list[str]
    status: str
    evidence: list[str]
    notes: str
    python_anchors: list[str]


MAPPINGS: tuple[TclToPythonMapping, ...] = (
    TclToPythonMapping(
        tcl_file="flow/scripts/util.tcl",
        tcl_lines="1-143",
        behavior="Provide shared helper procs for logging, env tests, env argument assembly, and stage-variable pruning.",
        python_files=["flow/python/orfs/yosys_direct.py", "flow/python/orfs/yosys/direct_runtime.py", "flow/python/orfs/yosys/direct_policy.py"],
        python_symbols=["DirectYosys.run_util", "DirectYosysRuntime.run", "env", "env_bool", "env_exists", "words"],
        status="direct helper stage",
        evidence=["smoke_test direct pyosys policy", "yosys_direct_coverage direct-stage"],
        notes="The Tcl proc library has no standalone synthesis side effects; direct pyosys internalizes its env/log helpers.",
        python_anchors=['def run_util', 'def env_bool', '"util.tcl": "util"'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_preamble.tcl",
        tcl_lines="1-8,140-185",
        behavior="Source shared helpers and prepare ABC script/liberty/dont-use/constraint arguments.",
        python_files=["flow/python/orfs/yosys_direct.py", "flow/python/orfs/yosys/direct_policy.py"],
        python_symbols=["DirectYosys.run_synth_preamble", "DirectYosys._abc_args", "DirectYosys._lib_args", "DirectYosys._dont_use_args"],
        status="direct helper stage",
        evidence=["smoke_test direct pyosys policy", "yosys_direct_coverage direct-stage"],
        notes="Full canonicalize/synth callers also use the same Python helpers; cached netlist early-exit stays in the Python flow stage.",
        python_anchors=['def run_synth_preamble', 'def _abc_args', '"synth_preamble.tcl": "synth_preamble"'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_stdcells.tcl",
        tcl_lines="17-23",
        behavior="Load Liberty views as blackbox stdcells/macros and optionally unset abc9_box.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys.run_synth_stdcells", "DirectYosys._read_stdcells"],
        status="direct",
        evidence=["helper-stage direct probe", "yosys_direct_branch_coverage standard-cell liberty loading"],
        notes="This is a standalone direct stage and is also called by direct canonicalize/source loading.",
        python_anchors=['def run_synth_stdcells', 'def _read_stdcells', '"read_liberty"'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_canonicalize.tcl",
        tcl_lines="1-6",
        behavior="Source preamble, read design sources, run hierarchy check, and source canonicalize hook.",
        python_files=["flow/python/orfs/yosys_direct.py", "flow/python/orfs/yosys/direct_policy.py"],
        python_symbols=["DirectYosys.run_canonicalize", "DirectYosys._read_design_sources", "DirectYosys._run_canonicalize_hook"],
        status="direct with known-hook direct support and unknown-hook Tcl-compatible fallback",
        evidence=["gcd-repeatable-canonicalize", "gf180-ibex-slang-canonicalize", "asap7-cva6-canonicalize-hook"],
        notes="The currently scanned asap7/cva6 hook is direct; unrecognized hooks deliberately remain Tcl-compatible.",
        python_anchors=['def run_canonicalize', 'def _read_design_sources', 'def _run_canonicalize_hook'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_canonicalize.tcl",
        tcl_lines="8-16",
        behavior="Purge unused modules, optionally remove src attributes for repeatable builds, and write canonical RTLIL.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys.run_canonicalize"],
        status="direct",
        evidence=["gcd-repeatable-canonicalize", "yosys_direct_synth_audit repeatable canonical RTLIL src cleanup"],
        notes="The repeatable-build cleanup is kept before write_rtlil so hashes do not depend on source locations.",
        python_anchors=['"opt_clean"', '"-purge"', '"setattr"', '"write_rtlil"'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_preamble.tcl",
        tcl_lines="9-22",
        behavior="Handle cached gate-level netlists without running Yosys synthesis.",
        python_files=["flow/python/orfs/flow_stages/yosys.py", "flow/python/orfs/yosys/direct_policy.py"],
        python_symbols=["cached-netlist Python stage shortcut", "direct_unavailable_reason"],
        status="python-stage shortcut",
        evidence=["smoke_test cached netlist Python stage", "yosys_direct_coverage config synth availability"],
        notes="This Tcl early-exit became Python orchestration, not a direct pyosys pass.",
        python_anchors=["SYNTH_NETLIST_FILES", "CACHED_REPORTS"],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_preamble.tcl",
        tcl_lines="24-31",
        behavior="Read RTLIL or JSON synthesis checkpoints.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys._read_checkpoint"],
        status="direct",
        evidence=["gcd-normal", "gcd-keep-modules-separator"],
        notes="Direct synth reads checkpoints before hierarchy and branch handling.",
        python_anchors=['def _read_checkpoint', '"read_json"', '"read_rtlil"'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_preamble.tcl",
        tcl_lines="33-138",
        behavior="Read Verilog, slang, or Verific source frontends and apply parameters/blackboxes.",
        python_files=["flow/python/orfs/yosys_direct.py", "flow/python/orfs/yosys/direct_policy.py"],
        python_symbols=["DirectYosys._read_design_sources", "DirectYosys._read_slang", "DirectYosys._read_verilog", "direct_unavailable_reason"],
        status="direct for Verilog/slang, Tcl-compatible fallback for Verific",
        evidence=["gcd-normal", "gf180-ibex-slang-canonicalize", "yosys_direct_branch_coverage default Verilog frontend"],
        notes="Verific is intentionally not claimed by direct pyosys and is routed to the Tcl-compatible path.",
        python_anchors=['def _read_slang', 'def _read_verilog', '"read_slang"', '"read_verilog"', 'verific frontend'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_preamble.tcl",
        tcl_lines="140-185",
        behavior="Build ABC script/liberty/dont-use/constraint arguments and abc.constr.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys._abc_args", "DirectYosys._lib_args", "DirectYosys._dont_use_args"],
        status="direct",
        evidence=["gcd-normal", "yosys_direct_branch_coverage ABC args, constraint file, and debug flags"],
        notes="The same constraint file is written in Python before final abc/abc9 mapping.",
        python_anchors=['def _abc_args', 'abc.constr', 'ABC_DRIVER_CELL', 'ABC_LOAD_IN_FF'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_preamble.tcl",
        tcl_lines="187-214",
        behavior="Convert Liberty areas to gate-equivalent costs for min-cost hierarchy keeping.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys._convert_liberty_areas"],
        status="direct",
        evidence=["gcd-hier-mincost"],
        notes="Uses select output captured through a temporary file because pyosys run_pass does not expose tee -s scratchpad output.",
        python_anchors=['def _convert_liberty_areas', '"cellmatch"', 'gate_cost_equivalent'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="1-32",
        behavior="Parse DFF map Verilog module names and build dfflegalize arguments.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys._dfflegalize_args"],
        status="direct",
        evidence=["yosys_direct_synth_audit cleanup, rename, adder/latch/DFF mapping"],
        notes="This is a small Python regex parser for module declarations in DFF map files.",
        python_anchors=['def _dfflegalize_args', 'module['],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="34-142",
        behavior="Expanded second fine replay with optional trace checkpoints.",
        python_files=["flow/python/orfs/yosys_direct.py", "flow/python/orfs/yosys/direct_synth.py"],
        python_symbols=["DirectYosys._run_synth_range", "SynthOptions"],
        status="direct",
        evidence=["gcd-normal", "gcd-stable-techmap", "yosys_direct_branch_coverage second fine replay trace and noabc path"],
        notes="The same helper also expands :fine and coarse:fine slices; direct code no longer calls Yosys synth as a Tcl black box.",
        python_anchors=['def _run_synth_range', 'class SynthOptions', 'second_fine_replay'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="144-177",
        behavior="Read checkpoint, blackbox partition modules, and run hierarchy check.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys.run_synth"],
        status="direct",
        evidence=["gcd-normal", "yosys_direct_branch_coverage checkpoint, partition blackbox, hierarchy, gut"],
        notes="Missing partition blackboxes are tolerated in direct Python through try_run, matching Tcl catch behavior.",
        python_anchors=['def run_synth', 'SYNTH_BLACKBOXES', 'try_run("blackbox"'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="179-208",
        behavior="SYNTH_GUT, SYNTH_KEEP_MODULES, and custom hierarchy separator.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys.run_synth"],
        status="direct",
        evidence=["gcd-keep-modules-separator"],
        notes="The direct path keeps both bare and parameterized module selection patterns.",
        python_anchors=['SYNTH_GUT', 'SYNTH_KEEP_MODULES', 'flatten.separator'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="210-254",
        behavior="Build synth_full_args and run normal, checkpoint, or hierarchical synth ranges.",
        python_files=["flow/python/orfs/yosys_direct.py", "flow/python/orfs/yosys/direct_synth.py"],
        python_symbols=["DirectYosys.run_synth", "DirectYosys._run_synth_range", "SynthOptions"],
        status="experimental direct",
        evidence=["gcd-normal", "gcd-hier-basic", "gcd-hier-mincost", "gcd-keep-modules-separator"],
        notes="Requires ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH=1 until mock-memory byte identity is resolved or accepted.",
        python_anchors=['SYNTH_OPERATIONS_ARGS', 'SYNTH_HIERARCHICAL', 'SYNTH_MINIMUM_KEEP_SIZE'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="258-294",
        behavior="Mock large memories, write synth_mocked_memories.txt, and optionally keep mocked memory modules.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys._mock_large_memories"],
        status="direct with remaining byte-identity blocker in one ASAP7 scenario",
        evidence=["smoke_test direct pyosys mock memories", "asap7-mock-cpu-mock-mem"],
        notes="Functional/top-output evidence is good, but final Verilog text still differs in the ASAP7 mock-memory case.",
        python_anchors=['def _mock_large_memories', 'SYNTH_MEMORY_MAX_BITS', 'SYNTH_KEEP_MOCKED_MEMORIES'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="302-310",
        behavior="Retiming branch for selected modules.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys.run_synth"],
        status="direct",
        evidence=["gcd-retime"],
        notes="A/B proof is bit-identical for the curated gcd retime probe.",
        python_anchors=['SYNTH_RETIME_MODULES', '"abc_retime.script"', '"memory_map"'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="312-322",
        behavior="Wrapped/swap arithmetic branch or second fine replay.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys._wrap_operators", "DirectYosys._run_synth_range"],
        status="direct",
        evidence=["sky130hd-gcd-swap", "nangate45-gcd-wrapped"],
        notes="Standalone --run-yosys dispatch is only a smoke probe; real evidence comes from design A/B scenarios.",
        python_anchors=['SYNTH_WRAPPED_OPERATORS', 'SWAP_ARITH_OPERATORS', 'def _wrap_operators'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="324-350",
        behavior="Remove formal/print cells, rename wires, purge, and map adders/latches.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys.run_synth"],
        status="direct",
        evidence=["gcd-normal", "yosys_direct_branch_coverage cleanup, rename, adder/latch/DFF mapping"],
        notes="Direct pyosys calls native rename -wire; Tcl used renames -wire only to avoid Tcl's builtin rename command.",
        python_anchors=['"chformal"', '"delete"', '"rename"', 'ADDER_MAP_FILE', 'LATCH_MAP_FILE'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="352-374",
        behavior="DFF mapping/legalization and final pre-ABC cleanup.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys.run_synth", "DirectYosys._dfflegalize_args"],
        status="direct",
        evidence=["gcd-normal"],
        notes="Supports DFF_LIB_FILE, DFF_MAP_FILE, and default dfflibmap branches.",
        python_anchors=['DFF_LIB_FILE', 'DFF_MAP_FILE', '"dfflegalize"', '"dfflibmap"'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="376-394",
        behavior="Set undefined values, run abc/abc_new, and optional debug dumps.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys.run_synth", "DirectYosys._abc_args", "DirectYosys._dump_debug_design"],
        status="direct",
        evidence=["gcd-normal", "nangate45-gcd-wrapped"],
        notes="Wrapped operators use abc_new with abc9 script setup; ordinary flow uses abc.",
        python_anchors=['"setundef"', 'def _dump_debug_design', '"abc_new"', '"abc"'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth.tcl",
        tcl_lines="396-418",
        behavior="Split/clean nets, insert tie/optional buffers, run reports/checks, write Verilog and SDC.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys.run_synth"],
        status="direct",
        evidence=["gcd-normal", "gcd-retime", "gcd-hier-basic", "gcd-hier-mincost"],
        notes="This produces the same artifact names as the Tcl flow: 1_2_yosys.v and 1_synth.sdc.",
        python_anchors=['"splitnets"', '"hilomap"', '"synth_check.txt"', '"1_2_yosys.v"', '"1_synth.sdc"'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_wrap_operators.tcl",
        tcl_lines="24-74",
        behavior="Define arithmetic operator architecture choices, reorder them from env, and block initial techmap mapping.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys._wrap_operators", "DirectYosys._reorder_deferred_cell"],
        status="direct",
        evidence=["sky130hd-gcd-swap", "nangate45-gcd-wrapped"],
        notes="The Python data structure mirrors deferred_cells without Tcl list manipulation.",
        python_anchors=['deferred_cells = [', 'def _reorder_deferred_cell', 'SYNTH_WRAPPED_ADDERS', 'SYNTH_WRAPPED_MULTIPLIERS'],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_wrap_operators.tcl",
        tcl_lines="76-124",
        behavior="wrapcell, copy per-architecture modules, map architectures, and delete unmappable choices.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys._wrap_operators"],
        status="direct",
        evidence=["sky130hd-gcd-swap", "nangate45-gcd-wrapped"],
        notes="select output is captured by _select_lines for the same pyosys tee-output reason as mock memories.",
        python_anchors=['"wrapcell"', '"copy"', 'A:source_cell=', 'A:architecture='],
    ),
    TclToPythonMapping(
        tcl_file="flow/scripts/synth_wrap_operators.tcl",
        tcl_lines="126-138",
        behavior="Finish wrapped operator mapping and detect extracted operators.",
        python_files=["flow/python/orfs/yosys_direct.py"],
        python_symbols=["DirectYosys._wrap_operators", "DirectYosys._design_has_extracted_operators"],
        status="direct",
        evidence=["sky130hd-gcd-swap", "nangate45-gcd-wrapped"],
        notes="Direct synth uses _design_has_extracted_operators to decide whether ADDER_MAP_FILE still needs to run.",
        python_anchors=['abc9_script', 'abc9_box', 'def _design_has_extracted_operators'],
    ),
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report how ORFS-used Yosys synth Tcl behavior maps to direct pyosys Python implementation."
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument("--strict", action="store_true", help="Fail if mapped files or Python anchors are missing.")
    args = parser.parse_args(argv)

    missing = missing_mapping_evidence()
    if args.json:
        print(json.dumps({"mappings": [asdict(item) for item in MAPPINGS], "missing": missing}, indent=2, sort_keys=True))
    else:
        print(f"Yosys synth Tcl-to-direct-pyosys mappings: {len(MAPPINGS)}")
        for item in MAPPINGS:
            print(f"  {item.status}: {item.tcl_file}:{item.tcl_lines}")
            print(f"    behavior: {item.behavior}")
            print(f"    python: {', '.join(item.python_symbols)}")
            print(f"    evidence: {', '.join(item.evidence)}")
    if missing:
        print("missing mapping evidence:")
        for entry in missing:
            print(f"  {entry}")
    return 1 if args.strict and missing else 0


def missing_mapping_evidence() -> list[str]:
    missing: list[str] = []
    tcl_files = sorted({item.tcl_file for item in MAPPINGS})
    python_files = sorted({path for item in MAPPINGS for path in item.python_files})
    for file_name in tcl_files + python_files:
        if not (REPO / file_name).exists():
            missing.append(f"missing file: {file_name}")

    text_cache: dict[str, str] = {}
    for item in MAPPINGS:
        for file_name in item.python_files:
            path = REPO / file_name
            if not path.exists():
                continue
            text_cache.setdefault(file_name, path.read_text(errors="replace"))
        combined = "\n".join(text_cache.get(file_name, "") for file_name in item.python_files)
        for anchor in item.python_anchors:
            if anchor not in combined:
                missing.append(f"{item.tcl_file}:{item.tcl_lines}: missing Python anchor {anchor!r}")
    return missing


if __name__ == "__main__":
    raise SystemExit(main())
