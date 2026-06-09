# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import sys
from contextlib import redirect_stdout
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.tools import yosys_ab_compare
from orfs.tools.yosys_final_equiv_check import run_final_equiv_check
from orfs.tools.yosys_verilog_netlist_compare import compare_verilog_netlists


@dataclass
class RegressionArtifact:
    artifact: str
    direct_sha256: str
    tcl_compatible_sha256: str
    same: bool


@dataclass
class RegressionTechmapOrder:
    all_blocks_same: bool
    first_different_block: int | None
    first_type_diff_index: int | None
    direct_type: str | None
    tcl_compatible_type: str | None


@dataclass(frozen=True)
class RegressionScenario:
    name: str
    design_config: str
    target: str
    expect: str
    overrides: tuple[str, ...]
    coverage_tags: tuple[str, ...]
    description: str
    final_equivalence: bool = False
    final_verilog_shape: bool = False


@dataclass
class RegressionFinalEquivalence:
    observable_output_equivalence: bool
    full_equivalence: bool
    proven: int
    unproven: int
    unproven_outputs: int
    unproven_internal: int
    log: str
    rtlil: str


@dataclass
class RegressionFirstVerilogDiff:
    module: str
    index: int
    left_type: str
    right_type: str
    left_instance: str
    right_instance: str
    same_connection_multiset: bool | None
    changed_ports: dict[str, list[str]]


@dataclass
class RegressionSignalRenamePair:
    module: str
    left_signal: str
    right_signal: str
    count: int


@dataclass
class RegressionChangedConnection:
    module: str
    cell_index: int
    cell_type: str
    instance: str
    port: str
    left_signal: str
    right_signal: str


@dataclass
class RegressionCellPortDriftSample:
    module: str
    cell_index: int
    cell_type: str
    instance: str
    same_value_multiset: bool
    changed_ports: dict[str, list[str]]


@dataclass
class RegressionCellPortDriftComponentLink:
    drift_class: str
    module: str
    cell_index: int
    cell_type: str
    instance: str
    changed_ports: dict[str, list[str]]
    component_index: int | None
    component_changed_connections: int | None
    component_left_signal_count: int | None
    component_right_signal_count: int | None
    component_shared_signal_count: int | None
    component_same_signal_set: bool | None
    component_same_cell_type_counts: bool | None
    component_same_touch_signature_counts: bool | None
    component_alignment_evaluated: bool | None
    component_alignment_exact_mismatches: int | None
    component_alignment_value_multiset_mismatches: int | None
    component_alignment_known_commutative_exact_mismatches: int | None
    component_alignment_commutative_normalized_mismatches: int | None
    component_alignment_all_exact_mismatches_known_commutative: bool | None
    component_alignment_same_after_commutative_normalization: bool | None
    component_alignment_same_by_value_multiset: bool | None
    component_signal_pairs: list[RegressionSignalRenamePair]


@dataclass
class RegressionCountSample:
    name: str
    count: int


@dataclass
class RegressionSignalContext:
    module: str
    left_signal: str
    right_signal: str
    left_driver_count: int
    left_load_count: int
    right_driver_count: int
    right_load_count: int
    same_driver_signatures: bool
    same_load_signatures: bool
    left_driver_signatures: list[RegressionCountSample]
    right_driver_signatures: list[RegressionCountSample]
    left_load_signatures: list[RegressionCountSample]
    right_load_signatures: list[RegressionCountSample]


@dataclass
class RegressionSignalComponentCell:
    cell_index: int
    cell_type: str
    instance: str
    line: int
    ports: dict[str, str]


@dataclass
class RegressionSignalComponentPermutation:
    right_signal: str
    left_signal: str


@dataclass
class RegressionSignalComponentAlignmentMismatch:
    cell_index: int
    left_cell_type: str
    right_cell_type: str
    left_instance: str
    right_instance: str
    left_ports: dict[str, str]
    mapped_right_ports: dict[str, str]
    same_value_multiset: bool
    known_commutative_port_swap: bool
    commutative_port_group: list[str]


@dataclass
class RegressionSignalComponentAlignment:
    evaluated: bool
    signal_count: int
    exact_mismatched_cells: int | None
    value_multiset_mismatched_cells: int | None
    known_commutative_exact_mismatched_cells: int | None
    commutative_normalized_mismatched_cells: int | None
    all_exact_mismatches_known_commutative: bool
    same_after_commutative_normalization: bool
    same_by_cell_value_multiset: bool
    right_to_left_signal_map: list[RegressionSignalComponentPermutation]
    exact_mismatch_samples: list[RegressionSignalComponentAlignmentMismatch]


@dataclass
class RegressionSignalComponentNeighborhood:
    left_cell_count: int
    right_cell_count: int
    same_cell_type_counts: bool
    same_touch_signature_counts: bool
    left_cell_types: list[RegressionCountSample]
    right_cell_types: list[RegressionCountSample]
    left_touch_signatures: list[RegressionCountSample]
    right_touch_signatures: list[RegressionCountSample]
    left_cell_samples: list[RegressionSignalComponentCell]
    right_cell_samples: list[RegressionSignalComponentCell]
    alignment: RegressionSignalComponentAlignment


@dataclass
class RegressionSignalComponent:
    module: str
    changed_connections: int
    left_signal_count: int
    right_signal_count: int
    shared_signal_count: int
    same_signal_set: bool
    left_only_signals: list[str]
    right_only_signals: list[str]
    changed_signal_pairs: list[RegressionSignalRenamePair]
    neighborhood: RegressionSignalComponentNeighborhood


@dataclass
class RegressionSignalComponentAlignmentSummary:
    component_count: int
    evaluated_component_count: int
    unevaluated_component_count: int
    exact_mismatched_component_count: int
    exact_mismatched_cells: int
    value_multiset_mismatched_cells: int
    known_commutative_exact_mismatched_cells: int
    non_commutative_exact_mismatched_cells: int
    commutative_normalized_mismatched_cells: int
    all_evaluated_exact_mismatches_known_commutative: bool
    all_evaluated_same_after_commutative_normalization: bool
    all_evaluated_same_by_cell_value_multiset: bool


@dataclass
class RegressionFinalVerilogShape:
    same_shape: bool
    same_type_order_by_module: bool
    same_instance_order_by_module: bool
    same_port_connections_by_order: bool
    cell_port_comparable_cells: int
    cell_port_changed_cells: int
    cell_port_same_value_multiset_changed_cells: int
    cell_port_different_value_multiset_changed_cells: int
    cell_port_same_value_multiset_cell_types: list[RegressionCountSample]
    cell_port_different_value_multiset_cell_types: list[RegressionCountSample]
    cell_port_same_value_multiset_changed_port_sets: list[RegressionCountSample]
    cell_port_different_value_multiset_changed_port_sets: list[RegressionCountSample]
    cell_port_same_value_multiset_cell_samples: list[RegressionCellPortDriftSample]
    cell_port_different_value_multiset_cell_samples: list[RegressionCellPortDriftSample]
    cell_port_drift_component_links: list[RegressionCellPortDriftComponentLink]
    consistent_signal_rename: bool
    changed_connections: int
    simple_changed_connections: int
    complex_changed_connections: int
    left_conflict_count: int
    right_conflict_count: int
    changed_signal_pairs: list[RegressionSignalRenamePair]
    changed_connection_samples: list[RegressionChangedConnection]
    changed_modules: list[RegressionCountSample]
    changed_cell_types: list[RegressionCountSample]
    changed_ports: list[RegressionCountSample]
    changed_left_signals: list[RegressionCountSample]
    changed_right_signals: list[RegressionCountSample]
    changed_signal_contexts: list[RegressionSignalContext]
    changed_signal_components: list[RegressionSignalComponent]
    signal_component_alignment_summary: RegressionSignalComponentAlignmentSummary
    left_module_count: int
    right_module_count: int
    left_total_instances: int
    right_total_instances: int
    first_diff: RegressionFirstVerilogDiff | None


@dataclass
class RegressionResult:
    name: str
    expect: str
    passed: bool
    work_home: str
    description: str
    coverage_tags: list[str]
    equivalent: bool
    direct_area: str
    tcl_compatible_area: str
    artifacts: list[RegressionArtifact]
    techmap_order: RegressionTechmapOrder | None
    final_equivalence: RegressionFinalEquivalence | None
    final_verilog_shape: RegressionFinalVerilogShape | None


SCENARIOS: dict[str, RegressionScenario] = {
    "gcd-normal": RegressionScenario(
        name="gcd-normal",
        design_config="designs/nangate45/gcd/config.mk",
        target="1_2_yosys",
        expect="same",
        overrides=(),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "default Verilog frontend",
            "checkpoint, partition blackbox, hierarchy, gut",
            "synth -run range expansion",
            "second fine replay trace and noabc path",
            "cleanup, rename, adder/latch/DFF mapping",
            "pre/post ABC debug dumps and ABC selection",
            "ABC args, constraint file, and debug flags",
            "final clean, reports, checks, outputs",
        ),
        description=(
            "Normal direct synth is bit-equivalent after enabling deterministic "
            "Yosys IdString free-list sorting."
        ),
    ),
    "gcd-repeatable-canonicalize": RegressionScenario(
        name="gcd-repeatable-canonicalize",
        design_config="designs/nangate45/gcd/config.mk",
        target="1_1_yosys_canonicalize",
        expect="same",
        overrides=("SYNTH_REPEATABLE_BUILD=1",),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "repeatable canonical RTLIL src cleanup",
            "standard-cell liberty loading",
            "default Verilog frontend",
        ),
        description="Direct canonicalize with SYNTH_REPEATABLE_BUILD src-attribute cleanup.",
    ),
    "asap7-cva6-canonicalize-hook": RegressionScenario(
        name="asap7-cva6-canonicalize-hook",
        design_config="designs/asap7/cva6/config.mk",
        target="1_1_yosys_canonicalize",
        expect="same",
        overrides=(),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "design-specific canonicalize hook",
            "standard-cell liberty loading",
            "slang frontend",
        ),
        description="Direct implementation of the asap7/cva6 SYNTH_CANONICALIZE_TCL delete hook.",
    ),
    "gcd-stable-techmap": RegressionScenario(
        name="gcd-stable-techmap",
        design_config="designs/nangate45/gcd/config.mk",
        target="1_2_yosys",
        expect="different",
        overrides=(
            "ORFS_YOSYS_DIRECT_STABLE_TECHMAP_ORDER=1",
            "ORFS_YOSYS_DIRECT_STABLE_TECHMAP_SCOPE=second_fine_replay_techmap",
        ),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "default Verilog frontend",
            "synth -run range expansion",
            "second fine replay trace and noabc path",
            "cleanup, rename, adder/latch/DFF mapping",
            "ABC args, constraint file, and debug flags",
            "final clean, reports, checks, outputs",
        ),
        description="Rebuilt techmap -stable_cell_order diagnostic; expected-different because textual cell-name ordering is not Tcl-compatible.",
    ),
    "gcd-retime": RegressionScenario(
        name="gcd-retime",
        design_config="designs/nangate45/gcd/config.mk",
        target="1_2_yosys",
        expect="same",
        overrides=("SYNTH_RETIME_MODULES=gcd",),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "default Verilog frontend",
            "retime branch",
            "final clean, reports, checks, outputs",
        ),
        description="Direct implementation of the Tcl retime sequence.",
    ),
    "gcd-hier-basic": RegressionScenario(
        name="gcd-hier-basic",
        design_config="designs/nangate45/gcd/config.mk",
        target="1_2_yosys",
        expect="same",
        overrides=("SYNTH_HIERARCHICAL=1", "SYNTH_MINIMUM_KEEP_SIZE="),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "default Verilog frontend",
            "hierarchical keep_hierarchy and min-cost",
            "final clean, reports, checks, outputs",
        ),
        description="Basic hierarchical direct synth without min-cost keep_hierarchy.",
    ),
    "gcd-hier-mincost": RegressionScenario(
        name="gcd-hier-mincost",
        design_config="designs/nangate45/gcd/config.mk",
        target="1_2_yosys",
        expect="same",
        overrides=("SYNTH_HIERARCHICAL=1", "SYNTH_MINIMUM_KEEP_SIZE=100"),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "default Verilog frontend",
            "hierarchical keep_hierarchy and min-cost",
            "final clean, reports, checks, outputs",
        ),
        description="Min-cost keep_hierarchy path, now bit-equivalent with deterministic Yosys IdString free-list sorting.",
    ),
    "gcd-keep-modules-separator": RegressionScenario(
        name="gcd-keep-modules-separator",
        design_config="designs/nangate45/gcd/config.mk",
        target="1_2_yosys",
        expect="same",
        overrides=("SYNTH_KEEP_MODULES=gcd", "SYNTH_HIER_SEPARATOR=/"),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "default Verilog frontend",
            "keep modules and hierarchy separator",
            "synth -run range expansion",
            "second fine replay trace and noabc path",
            "final clean, reports, checks, outputs",
        ),
        description="Explicit SYNTH_KEEP_MODULES and SYNTH_HIER_SEPARATOR path, now bit-equivalent with deterministic Yosys IdString free-list sorting.",
    ),
    "asap7-mock-cpu-mock-mem": RegressionScenario(
        name="asap7-mock-cpu-mock-mem",
        design_config="designs/asap7/mock-cpu/config.mk",
        target="1_2_yosys",
        expect="different",
        overrides=("SYNTH_MOCK_LARGE_MEMORIES=1", "SYNTH_MEMORY_MAX_BITS=64"),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "default Verilog frontend",
            "mock large memories and mem.json",
            "final clean, reports, checks, outputs",
        ),
        description="Mock-large-memory path on a small FIFO-based design; byte-different but checked for final top-output equivalence.",
        final_equivalence=True,
        final_verilog_shape=True,
    ),
    "sky130hd-gcd-swap": RegressionScenario(
        name="sky130hd-gcd-swap",
        design_config="designs/sky130hd/gcd/config.mk",
        target="1_2_yosys",
        expect="same",
        overrides=("SWAP_ARITH_OPERATORS=1",),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "default Verilog frontend",
            "wrapped and swapped arithmetic operators",
            "final clean, reports, checks, outputs",
        ),
        description="Native sky130hd arithmetic-operator swap path.",
    ),
    "nangate45-gcd-wrapped": RegressionScenario(
        name="nangate45-gcd-wrapped",
        design_config="designs/nangate45/gcd/config.mk",
        target="1_2_yosys",
        expect="same",
        overrides=("SYNTH_WRAPPED_OPERATORS=1", "OPENROAD_HIERARCHICAL=1"),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "default Verilog frontend",
            "wrapped and swapped arithmetic operators",
            "final clean, reports, checks, outputs",
        ),
        description="Wrapped-operator direct path on Nangate45.",
    ),
    "gf180-ibex-slang-canonicalize": RegressionScenario(
        name="gf180-ibex-slang-canonicalize",
        design_config="designs/gf180/ibex/config.mk",
        target="1_1_yosys_canonicalize",
        expect="same",
        overrides=(),
        coverage_tags=(
            "canonicalize source/hierarchy/write_rtlil",
            "standard-cell liberty loading",
            "slang frontend",
        ),
        description="Direct canonicalize through the slang SystemVerilog frontend.",
    ),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the curated direct-pyosys/Tcl-compatible pyosys A/B regression matrix."
    )
    parser.add_argument(
        "--scenario",
        action="append",
        choices=sorted(SCENARIOS),
        help="Scenario to run. May be passed more than once. Defaults to all scenarios.",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Run the small gcd-focused matrix: repeatable canonicalize, normal, retime, and basic hierarchical.",
    )
    parser.add_argument(
        "--work-home",
        default="orfs_py_yosys_direct_regression",
        help="Base WORK_HOME. Each scenario gets a subdirectory under this path.",
    )
    parser.add_argument(
        "--keep-going",
        action="store_true",
        help="Continue running later scenarios after one fails.",
    )
    parser.add_argument(
        "--summarize-existing",
        action="store_true",
        help="Summarize existing scenario work_home directories without rerunning Yosys.",
    )
    parser.add_argument("--list", action="store_true", help="List scenarios and exit.")
    parser.add_argument("--json", action="store_true", help="Print a machine-readable result summary.")
    args = parser.parse_args(argv)

    if args.list:
        _print_scenarios()
        return 0

    scenario_names = _selected_scenarios(args.scenario, args.quick)
    results: list[RegressionResult] = []
    for name in scenario_names:
        scenario = SCENARIOS[name]
        work_home = str((Path(args.work_home) / scenario.name).resolve())
        runner = _summarize_existing_scenario if args.summarize_existing else _run_scenario
        if args.json:
            with redirect_stdout(sys.stderr):
                result = runner(scenario, work_home)
        else:
            result = runner(scenario, work_home)
        results.append(result)
        if not result.passed and not args.keep_going:
            break

    if args.json:
        print(json.dumps([asdict(item) for item in results], indent=2, sort_keys=True))
    else:
        _print_summary(results)

    return 0 if results and all(item.passed for item in results) else 1


def _selected_scenarios(requested: list[str] | None, quick: bool) -> list[str]:
    if requested:
        return requested
    if quick:
        return ["gcd-repeatable-canonicalize", "gcd-normal", "gcd-retime", "gcd-hier-basic"]
    return list(SCENARIOS)


def _run_scenario(scenario: RegressionScenario, work_home: str) -> RegressionResult:
    argv = [
        "--design-config",
        scenario.design_config,
        "--work-home",
        work_home,
        "--expect",
        scenario.expect,
    ]
    for override in scenario.overrides:
        argv.extend(["--set", override])
    argv.append(scenario.target)

    print(f"[orfs-yosys-regression] {scenario.name}: {scenario.description}")
    rc = yosys_ab_compare.main(argv)
    summary = _summarize_scenario(scenario, work_home)
    status = "PASS" if rc == 0 else "FAIL"
    print(f"[orfs-yosys-regression] {scenario.name}: {status}\n")
    return _result_from_summary(scenario, work_home, summary, rc == 0)


def _summarize_existing_scenario(scenario: RegressionScenario, work_home: str) -> RegressionResult:
    print(f"[orfs-yosys-regression] {scenario.name}: summarizing existing results")
    summary = _summarize_scenario(scenario, work_home)
    passed = yosys_ab_compare._expectation_ok(summary, scenario.expect)
    status = "PASS" if passed else "FAIL"
    print(f"[orfs-yosys-regression] {scenario.name}: {status}\n")
    return _result_from_summary(scenario, work_home, summary, passed)


def _result_from_summary(scenario: RegressionScenario, work_home: str, summary, passed: bool) -> RegressionResult:
    final_equivalence = _final_equivalence_summary(scenario, summary, work_home)
    final_verilog_shape = _final_verilog_shape_summary(scenario, summary)
    return RegressionResult(
        name=scenario.name,
        expect=scenario.expect,
        passed=passed,
        work_home=work_home,
        description=scenario.description,
        coverage_tags=list(scenario.coverage_tags),
        equivalent=summary.equivalent,
        direct_area=summary.direct.area,
        tcl_compatible_area=summary.tcl_compatible.area,
        artifacts=[
            RegressionArtifact(
                artifact=item.artifact,
                direct_sha256=item.direct_sha256,
                tcl_compatible_sha256=item.tcl_compatible_sha256,
                same=item.same,
            )
            for item in summary.artifacts
        ],
        techmap_order=_regression_techmap_order(summary.techmap_order),
        final_equivalence=final_equivalence,
        final_verilog_shape=final_verilog_shape,
    )


def _summarize_scenario(scenario: RegressionScenario, work_home: str):
    common_overrides = _scenario_overrides(scenario)
    common_overrides["WORK_HOME"] = work_home
    common_overrides["ORFS_YOSYS_MODE"] = "pyosys"
    direct_config = yosys_ab_compare.load_flow_config(
        scenario.design_config,
        overrides={
            **common_overrides,
            "FLOW_VARIANT": "direct",
            "ORFS_YOSYS_DIRECT_MODE": "require",
            "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1",
        },
    )
    tcl_config = yosys_ab_compare.load_flow_config(
        scenario.design_config,
        overrides={
            **common_overrides,
            "FLOW_VARIANT": "tclcompat",
            "ORFS_YOSYS_DIRECT_MODE": "off",
        },
    )
    return yosys_ab_compare._summarize(direct_config, tcl_config)


def _scenario_overrides(scenario: RegressionScenario) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in scenario.overrides:
        key, value = item.split("=", 1)
        overrides[key] = value
    return overrides


def _regression_techmap_order(summary) -> RegressionTechmapOrder | None:
    if summary is None:
        return None
    return RegressionTechmapOrder(
        all_blocks_same=summary.all_blocks_same,
        first_different_block=summary.first_different_block,
        first_type_diff_index=summary.first_type_diff_index,
        direct_type=summary.direct_type,
        tcl_compatible_type=summary.tcl_compatible_type,
    )


def _final_equivalence_summary(scenario: RegressionScenario, summary, work_home: str) -> RegressionFinalEquivalence | None:
    if not scenario.final_equivalence:
        return None
    direct_netlist = Path(summary.direct.results_dir) / "1_2_yosys.v"
    tcl_netlist = Path(summary.tcl_compatible.results_dir) / "1_2_yosys.v"
    if not direct_netlist.exists() or not tcl_netlist.exists():
        return None
    final = run_final_equiv_check(
        design_config=scenario.design_config,
        direct_netlist=direct_netlist,
        tcl_compatible_netlist=tcl_netlist,
        work_dir=Path(work_home) / "final_equivalence",
        overrides=_scenario_overrides(scenario),
    )
    return RegressionFinalEquivalence(
        observable_output_equivalence=final.observable_output_equivalence,
        full_equivalence=final.full_equivalence,
        proven=final.proven,
        unproven=final.unproven,
        unproven_outputs=final.unproven_outputs,
        unproven_internal=final.unproven_internal,
        log=final.log,
        rtlil=final.rtlil,
    )


def _final_verilog_shape_summary(scenario: RegressionScenario, summary) -> RegressionFinalVerilogShape | None:
    if not scenario.final_verilog_shape:
        return None
    direct_netlist = Path(summary.direct.results_dir) / "1_2_yosys.v"
    tcl_netlist = Path(summary.tcl_compatible.results_dir) / "1_2_yosys.v"
    if not direct_netlist.exists() or not tcl_netlist.exists():
        return None
    comparison = compare_verilog_netlists(direct_netlist, tcl_netlist)
    drift = comparison.cell_port_drift
    rename = comparison.signal_rename
    return RegressionFinalVerilogShape(
        same_shape=comparison.same_shape,
        same_type_order_by_module=comparison.same_type_order_by_module,
        same_instance_order_by_module=comparison.same_instance_order_by_module,
        same_port_connections_by_order=comparison.same_port_connections_by_order,
        cell_port_comparable_cells=drift.comparable_cells,
        cell_port_changed_cells=drift.changed_cells,
        cell_port_same_value_multiset_changed_cells=drift.same_value_multiset_changed_cells,
        cell_port_different_value_multiset_changed_cells=drift.different_value_multiset_changed_cells,
        cell_port_same_value_multiset_cell_types=_regression_count_samples(drift.same_value_multiset_cell_types),
        cell_port_different_value_multiset_cell_types=_regression_count_samples(
            drift.different_value_multiset_cell_types
        ),
        cell_port_same_value_multiset_changed_port_sets=_regression_count_samples(
            drift.same_value_multiset_changed_port_sets
        ),
        cell_port_different_value_multiset_changed_port_sets=_regression_count_samples(
            drift.different_value_multiset_changed_port_sets
        ),
        cell_port_same_value_multiset_cell_samples=[
            _regression_cell_port_drift_sample(sample) for sample in drift.same_value_multiset_cell_samples[:10]
        ],
        cell_port_different_value_multiset_cell_samples=[
            _regression_cell_port_drift_sample(sample)
            for sample in drift.different_value_multiset_cell_samples[:10]
        ],
        cell_port_drift_component_links=[
            _regression_cell_port_drift_component_link(link)
            for link in comparison.cell_port_drift_components[:10]
        ],
        consistent_signal_rename=rename.consistent_signal_rename,
        changed_connections=rename.changed_connections,
        simple_changed_connections=rename.simple_changed_connections,
        complex_changed_connections=rename.complex_changed_connections,
        left_conflict_count=rename.left_conflict_count,
        right_conflict_count=rename.right_conflict_count,
        changed_signal_pairs=[
            RegressionSignalRenamePair(
                module=sample.module,
                left_signal=sample.left_signal,
                right_signal=sample.right_signal,
                count=sample.count,
            )
            for sample in rename.changed_signal_pairs[:5]
        ],
        changed_connection_samples=[
            RegressionChangedConnection(
                module=sample.module,
                cell_index=sample.cell_index,
                cell_type=sample.cell_type,
                instance=sample.instance,
                port=sample.port,
                left_signal=sample.left_signal,
                right_signal=sample.right_signal,
            )
            for sample in rename.changed_connection_samples[:10]
        ],
        changed_modules=_regression_count_samples(rename.changed_modules),
        changed_cell_types=_regression_count_samples(rename.changed_cell_types),
        changed_ports=_regression_count_samples(rename.changed_ports),
        changed_left_signals=_regression_count_samples(rename.changed_left_signals),
        changed_right_signals=_regression_count_samples(rename.changed_right_signals),
        changed_signal_contexts=[
            RegressionSignalContext(
                module=context.module,
                left_signal=context.left_signal,
                right_signal=context.right_signal,
                left_driver_count=context.left.driver_count,
                left_load_count=context.left.load_count,
                right_driver_count=context.right.driver_count,
                right_load_count=context.right.load_count,
                same_driver_signatures=context.same_driver_signatures,
                same_load_signatures=context.same_load_signatures,
                left_driver_signatures=_regression_count_samples(context.left_driver_signatures),
                right_driver_signatures=_regression_count_samples(context.right_driver_signatures),
                left_load_signatures=_regression_count_samples(context.left_load_signatures),
                right_load_signatures=_regression_count_samples(context.right_load_signatures),
            )
            for context in rename.changed_signal_contexts[:10]
        ],
        changed_signal_components=[
            RegressionSignalComponent(
                module=component.module,
                changed_connections=component.changed_connections,
                left_signal_count=component.left_signal_count,
                right_signal_count=component.right_signal_count,
                shared_signal_count=component.shared_signal_count,
                same_signal_set=component.same_signal_set,
                left_only_signals=component.left_only_signals[:10],
                right_only_signals=component.right_only_signals[:10],
                changed_signal_pairs=[
                    RegressionSignalRenamePair(
                        module=sample.module,
                        left_signal=sample.left_signal,
                        right_signal=sample.right_signal,
                        count=sample.count,
                    )
                    for sample in component.changed_signal_pairs[:10]
                ],
                neighborhood=_regression_signal_component_neighborhood(component.neighborhood),
            )
            for component in rename.changed_signal_components[:10]
        ],
        signal_component_alignment_summary=_regression_signal_component_alignment_summary(
            comparison.signal_component_alignment_summary
        ),
        left_module_count=comparison.left.module_count,
        right_module_count=comparison.right.module_count,
        left_total_instances=comparison.left.total_instances,
        right_total_instances=comparison.right.total_instances,
        first_diff=_regression_first_verilog_diff(comparison.first_cell_diff),
    )


def _regression_count_samples(samples) -> list[RegressionCountSample]:
    return [RegressionCountSample(name=sample.name, count=sample.count) for sample in samples[:10]]


def _regression_cell_port_drift_sample(sample) -> RegressionCellPortDriftSample:
    return RegressionCellPortDriftSample(
        module=sample.module,
        cell_index=sample.cell_index,
        cell_type=sample.cell_type,
        instance=sample.instance,
        same_value_multiset=sample.same_value_multiset,
        changed_ports=sample.changed_ports,
    )


def _regression_cell_port_drift_component_link(link) -> RegressionCellPortDriftComponentLink:
    return RegressionCellPortDriftComponentLink(
        drift_class=link.drift_class,
        module=link.module,
        cell_index=link.cell_index,
        cell_type=link.cell_type,
        instance=link.instance,
        changed_ports=link.changed_ports,
        component_index=link.component_index,
        component_changed_connections=link.component_changed_connections,
        component_left_signal_count=link.component_left_signal_count,
        component_right_signal_count=link.component_right_signal_count,
        component_shared_signal_count=link.component_shared_signal_count,
        component_same_signal_set=link.component_same_signal_set,
        component_same_cell_type_counts=link.component_same_cell_type_counts,
        component_same_touch_signature_counts=link.component_same_touch_signature_counts,
        component_alignment_evaluated=link.component_alignment_evaluated,
        component_alignment_exact_mismatches=link.component_alignment_exact_mismatches,
        component_alignment_value_multiset_mismatches=link.component_alignment_value_multiset_mismatches,
        component_alignment_known_commutative_exact_mismatches=(
            link.component_alignment_known_commutative_exact_mismatches
        ),
        component_alignment_commutative_normalized_mismatches=(
            link.component_alignment_commutative_normalized_mismatches
        ),
        component_alignment_all_exact_mismatches_known_commutative=(
            link.component_alignment_all_exact_mismatches_known_commutative
        ),
        component_alignment_same_after_commutative_normalization=(
            link.component_alignment_same_after_commutative_normalization
        ),
        component_alignment_same_by_value_multiset=link.component_alignment_same_by_value_multiset,
        component_signal_pairs=[
            RegressionSignalRenamePair(
                module=sample.module,
                left_signal=sample.left_signal,
                right_signal=sample.right_signal,
                count=sample.count,
            )
            for sample in link.component_signal_pairs[:10]
        ],
    )


def _regression_signal_component_alignment_summary(summary) -> RegressionSignalComponentAlignmentSummary:
    return RegressionSignalComponentAlignmentSummary(
        component_count=summary.component_count,
        evaluated_component_count=summary.evaluated_component_count,
        unevaluated_component_count=summary.unevaluated_component_count,
        exact_mismatched_component_count=summary.exact_mismatched_component_count,
        exact_mismatched_cells=summary.exact_mismatched_cells,
        value_multiset_mismatched_cells=summary.value_multiset_mismatched_cells,
        known_commutative_exact_mismatched_cells=summary.known_commutative_exact_mismatched_cells,
        non_commutative_exact_mismatched_cells=summary.non_commutative_exact_mismatched_cells,
        commutative_normalized_mismatched_cells=summary.commutative_normalized_mismatched_cells,
        all_evaluated_exact_mismatches_known_commutative=(
            summary.all_evaluated_exact_mismatches_known_commutative
        ),
        all_evaluated_same_after_commutative_normalization=(
            summary.all_evaluated_same_after_commutative_normalization
        ),
        all_evaluated_same_by_cell_value_multiset=summary.all_evaluated_same_by_cell_value_multiset,
    )


def _regression_signal_component_neighborhood(neighborhood) -> RegressionSignalComponentNeighborhood:
    return RegressionSignalComponentNeighborhood(
        left_cell_count=neighborhood.left_cell_count,
        right_cell_count=neighborhood.right_cell_count,
        same_cell_type_counts=neighborhood.same_cell_type_counts,
        same_touch_signature_counts=neighborhood.same_touch_signature_counts,
        left_cell_types=_regression_count_samples(neighborhood.left_cell_types),
        right_cell_types=_regression_count_samples(neighborhood.right_cell_types),
        left_touch_signatures=_regression_count_samples(neighborhood.left_touch_signatures),
        right_touch_signatures=_regression_count_samples(neighborhood.right_touch_signatures),
        left_cell_samples=[
            RegressionSignalComponentCell(
                cell_index=sample.cell_index,
                cell_type=sample.cell_type,
                instance=sample.instance,
                line=sample.line,
                ports=sample.ports,
            )
            for sample in neighborhood.left_cell_samples[:10]
        ],
        right_cell_samples=[
            RegressionSignalComponentCell(
                cell_index=sample.cell_index,
                cell_type=sample.cell_type,
                instance=sample.instance,
                line=sample.line,
                ports=sample.ports,
            )
            for sample in neighborhood.right_cell_samples[:10]
        ],
        alignment=RegressionSignalComponentAlignment(
            evaluated=neighborhood.alignment.evaluated,
            signal_count=neighborhood.alignment.signal_count,
            exact_mismatched_cells=neighborhood.alignment.exact_mismatched_cells,
            value_multiset_mismatched_cells=neighborhood.alignment.value_multiset_mismatched_cells,
            known_commutative_exact_mismatched_cells=(
                neighborhood.alignment.known_commutative_exact_mismatched_cells
            ),
            commutative_normalized_mismatched_cells=(
                neighborhood.alignment.commutative_normalized_mismatched_cells
            ),
            all_exact_mismatches_known_commutative=(
                neighborhood.alignment.all_exact_mismatches_known_commutative
            ),
            same_after_commutative_normalization=(
                neighborhood.alignment.same_after_commutative_normalization
            ),
            same_by_cell_value_multiset=neighborhood.alignment.same_by_cell_value_multiset,
            right_to_left_signal_map=[
                RegressionSignalComponentPermutation(
                    right_signal=sample.right_signal,
                    left_signal=sample.left_signal,
                )
                for sample in neighborhood.alignment.right_to_left_signal_map[:10]
            ],
            exact_mismatch_samples=[
                RegressionSignalComponentAlignmentMismatch(
                    cell_index=sample.cell_index,
                    left_cell_type=sample.left_cell_type,
                    right_cell_type=sample.right_cell_type,
                    left_instance=sample.left_instance,
                    right_instance=sample.right_instance,
                    left_ports=sample.left_ports,
                    mapped_right_ports=sample.mapped_right_ports,
                    same_value_multiset=sample.same_value_multiset,
                    known_commutative_port_swap=sample.known_commutative_port_swap,
                    commutative_port_group=sample.commutative_port_group,
                )
                for sample in neighborhood.alignment.exact_mismatch_samples[:10]
            ],
        ),
    )


def _regression_first_verilog_diff(diff) -> RegressionFirstVerilogDiff | None:
    if diff is None:
        return None
    return RegressionFirstVerilogDiff(
        module=diff.module,
        index=diff.index,
        left_type=diff.left.cell_type if diff.left else "",
        right_type=diff.right.cell_type if diff.right else "",
        left_instance=diff.left.instance if diff.left else "",
        right_instance=diff.right.instance if diff.right else "",
        same_connection_multiset=diff.port_diff.same_connection_multiset if diff.port_diff else None,
        changed_ports=diff.port_diff.changed_ports if diff.port_diff else {},
    )


def _print_scenarios() -> None:
    for scenario in SCENARIOS.values():
        overrides = " ".join(f"--set {item}" for item in scenario.overrides) or "(none)"
        print(f"{scenario.name}")
        print(f"  config:      {scenario.design_config}")
        print(f"  target:      {scenario.target}")
        print(f"  expect:      {scenario.expect}")
        print(f"  overrides:   {overrides}")
        coverage = ", ".join(scenario.coverage_tags) or "(none)"
        print(f"  coverage:    {coverage}")
        print(f"  description: {scenario.description}")


def _print_summary(results: list[RegressionResult]) -> None:
    print("[orfs-yosys-regression] summary")
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        print(f"  {status} {result.name} expect={result.expect}")
        print(f"    work_home: {result.work_home}")
        print(f"    coverage: {', '.join(result.coverage_tags) or 'n/a'}")
        print(f"    equivalent: {result.equivalent}")
        print(f"    area: direct={result.direct_area or 'n/a'} tcl-compatible={result.tcl_compatible_area or 'n/a'}")
        for artifact in result.artifacts:
            if artifact.artifact not in {"1_1_yosys_canonicalize.rtlil", "1_2_yosys.v"}:
                continue
            relation = "SAME" if artifact.same else "DIFF"
            print(f"    {relation} {artifact.artifact}")
            print(f"      direct:         {artifact.direct_sha256}")
            print(f"      tcl-compatible: {artifact.tcl_compatible_sha256}")
        if result.techmap_order:
            techmap = result.techmap_order
            print(f"    techmap all blocks same: {techmap.all_blocks_same}")
            if techmap.first_different_block is not None:
                print(
                    "    first techmap diff: "
                    f"block {techmap.first_different_block}, "
                    f"index {techmap.first_type_diff_index}, "
                    f"direct {techmap.direct_type}, "
                    f"tcl-compatible {techmap.tcl_compatible_type}"
                )
        if result.final_equivalence:
            final = result.final_equivalence
            print(f"    final top-output equivalence: {final.observable_output_equivalence}")
            print(
                "      "
                f"full={final.full_equivalence} "
                f"proven={final.proven} "
                f"unproven={final.unproven} "
                f"unproven_outputs={final.unproven_outputs} "
                f"unproven_internal={final.unproven_internal}"
            )
            print(f"      log: {final.log}")
        if result.final_verilog_shape:
            shape = result.final_verilog_shape
            print(f"    final Verilog same shape: {shape.same_shape}")
            print(
                "      "
                f"modules={shape.left_module_count}/{shape.right_module_count} "
                f"instances={shape.left_total_instances}/{shape.right_total_instances} "
                f"type_order={shape.same_type_order_by_module} "
                f"port_connections={shape.same_port_connections_by_order} "
                f"consistent_rename={shape.consistent_signal_rename} "
                f"changed_connections={shape.changed_connections} "
                f"conflicts={shape.left_conflict_count}/{shape.right_conflict_count}"
            )
            print(
                "      cell port drift: "
                f"comparable={shape.cell_port_comparable_cells} "
                f"changed={shape.cell_port_changed_cells} "
                f"same_value_multiset={shape.cell_port_same_value_multiset_changed_cells} "
                f"different_value_multiset={shape.cell_port_different_value_multiset_changed_cells}"
            )
            if shape.cell_port_same_value_multiset_cell_types:
                print(
                    "      same-value-multiset cell types: "
                    f"{_regression_count_text(shape.cell_port_same_value_multiset_cell_types)}"
                )
            if shape.cell_port_different_value_multiset_cell_types:
                print(
                    "      different-value-multiset cell types: "
                    f"{_regression_count_text(shape.cell_port_different_value_multiset_cell_types)}"
                )
            if shape.cell_port_same_value_multiset_changed_port_sets:
                print(
                    "      same-value-multiset changed port sets: "
                    f"{_regression_count_text(shape.cell_port_same_value_multiset_changed_port_sets)}"
                )
            if shape.cell_port_different_value_multiset_changed_port_sets:
                print(
                    "      different-value-multiset changed port sets: "
                    f"{_regression_count_text(shape.cell_port_different_value_multiset_changed_port_sets)}"
                )
            for pair in shape.changed_signal_pairs[:3]:
                print(
                    "      signal pair: "
                    f"{pair.module}: {pair.left_signal} -> {pair.right_signal} ({pair.count})"
                )
            if shape.changed_cell_types:
                print(f"      changed cell types: {_regression_count_text(shape.changed_cell_types)}")
            if shape.changed_ports:
                print(f"      changed ports: {_regression_count_text(shape.changed_ports)}")
            if shape.changed_modules:
                print(f"      changed modules: {_regression_count_text(shape.changed_modules)}")
            for context in shape.changed_signal_contexts[:3]:
                print(
                    "      signal context: "
                    f"{context.module}: {context.left_signal} "
                    f"drivers/loads={context.left_driver_count}/{context.left_load_count} -> "
                    f"{context.right_signal} "
                    f"drivers/loads={context.right_driver_count}/{context.right_load_count} "
                    f"driver_sig={context.same_driver_signatures} "
                    f"load_sig={context.same_load_signatures}"
                )
            for component in shape.changed_signal_components[:3]:
                print(
                    "      signal component: "
                    f"{component.module} "
                    f"changed={component.changed_connections} "
                    f"signals={component.left_signal_count}/{component.right_signal_count} "
                    f"shared={component.shared_signal_count} "
                    f"same_set={component.same_signal_set} "
                    f"cells={component.neighborhood.left_cell_count}/{component.neighborhood.right_cell_count} "
                    f"type_counts={component.neighborhood.same_cell_type_counts} "
                    f"touch_sigs={component.neighborhood.same_touch_signature_counts} "
                    f"multiset_align={component.neighborhood.alignment.same_by_cell_value_multiset}"
                    f" commutative_norm="
                    f"{component.neighborhood.alignment.commutative_normalized_mismatched_cells}"
                    f" commutative_exact="
                    f"{component.neighborhood.alignment.known_commutative_exact_mismatched_cells}"
                    f" all_commutative="
                    f"{component.neighborhood.alignment.all_exact_mismatches_known_commutative}"
                    f" same_after_commutative_norm="
                    f"{component.neighborhood.alignment.same_after_commutative_normalization}"
                )
            alignment_summary = shape.signal_component_alignment_summary
            print(
                "      signal component alignment summary: "
                f"components={alignment_summary.component_count} "
                f"evaluated={alignment_summary.evaluated_component_count} "
                f"unevaluated={alignment_summary.unevaluated_component_count} "
                f"exact_components={alignment_summary.exact_mismatched_component_count} "
                f"exact={alignment_summary.exact_mismatched_cells} "
                f"multiset={alignment_summary.value_multiset_mismatched_cells} "
                f"commutative_exact={alignment_summary.known_commutative_exact_mismatched_cells} "
                f"non_commutative_exact={alignment_summary.non_commutative_exact_mismatched_cells} "
                f"commutative_norm={alignment_summary.commutative_normalized_mismatched_cells} "
                f"all_commutative={alignment_summary.all_evaluated_exact_mismatches_known_commutative} "
                f"all_commutative_norm={alignment_summary.all_evaluated_same_after_commutative_normalization} "
                f"all_multiset={alignment_summary.all_evaluated_same_by_cell_value_multiset}"
            )
            for sample in shape.changed_connection_samples[:3]:
                print(
                    "      changed connection: "
                    f"{sample.module} index={sample.cell_index} "
                    f"{sample.cell_type} {sample.instance}.{sample.port}: "
                    f"{sample.left_signal} -> {sample.right_signal}"
                )
            if shape.first_diff:
                diff = shape.first_diff
                print(
                    "      first diff: "
                    f"{diff.module} index={diff.index} "
                    f"{diff.left_type}/{diff.right_type} "
                    f"{diff.left_instance}/{diff.right_instance} "
                    f"changed_ports={diff.changed_ports}"
                )


def _regression_count_text(samples: list[RegressionCountSample]) -> str:
    return ", ".join(f"{sample.name}={sample.count}" for sample in samples[:5])


if __name__ == "__main__":
    raise SystemExit(main())
