# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.tools import yosys_direct_regression


STABLE_OUTCOMES = {
    "equivalent",
    "known-equivalent-unchanged",
    "known-blocker-unchanged",
    "known-rejected-experiment-unchanged",
}

DEFAULT_READY_OUTCOMES = {
    "equivalent",
    "known-equivalent-unchanged",
    "known-rejected-experiment-unchanged",
}

OBSERVABLE_READY_OUTCOMES = STABLE_OUTCOMES


@dataclass(frozen=True)
class KnownScenarioOutcome:
    scenario: str
    kind: str
    direct_yosys_sha256: str
    tcl_compatible_yosys_sha256: str
    direct_area: str
    tcl_compatible_area: str
    first_techmap_direct_type: str | None = None
    first_techmap_tcl_compatible_type: str | None = None
    final_verilog_alignment_summary: dict[str, Any] | None = None


@dataclass
class OutcomeSummary:
    name: str
    expect: str
    passed: bool
    equivalent: bool
    outcome: str
    message: str
    direct_area: str
    tcl_compatible_area: str
    direct_yosys_sha256: str
    tcl_compatible_yosys_sha256: str
    techmap_first_diff: str | None
    final_equivalence: str | None
    final_verilog_shape: str | None
    work_home: str


KNOWN_OUTCOMES: dict[str, KnownScenarioOutcome] = {
    "gcd-repeatable-canonicalize": KnownScenarioOutcome(
        scenario="gcd-repeatable-canonicalize",
        kind="known-equivalent-unchanged",
        direct_yosys_sha256="0324103fa5d7b30ec877c147620ed3b284826ab3300b01ddb33aaad6121257db",
        tcl_compatible_yosys_sha256="0324103fa5d7b30ec877c147620ed3b284826ab3300b01ddb33aaad6121257db",
        direct_area="",
        tcl_compatible_area="",
    ),
    "gcd-normal": KnownScenarioOutcome(
        scenario="gcd-normal",
        kind="known-equivalent-unchanged",
        direct_yosys_sha256="90b09ace27193a491e5081db6094eaa6b58cdfea867c8647dbd7cd0832d6376b",
        tcl_compatible_yosys_sha256="90b09ace27193a491e5081db6094eaa6b58cdfea867c8647dbd7cd0832d6376b",
        direct_area="641.060000",
        tcl_compatible_area="641.060000",
    ),
    "asap7-cva6-canonicalize-hook": KnownScenarioOutcome(
        scenario="asap7-cva6-canonicalize-hook",
        kind="known-equivalent-unchanged",
        direct_yosys_sha256="f602ff50c41cb2f77066fc23cdc6286341a4143eb2fa067fad26440d02919e83",
        tcl_compatible_yosys_sha256="f602ff50c41cb2f77066fc23cdc6286341a4143eb2fa067fad26440d02919e83",
        direct_area="",
        tcl_compatible_area="",
    ),
    "gcd-stable-techmap": KnownScenarioOutcome(
        scenario="gcd-stable-techmap",
        kind="known-rejected-experiment-unchanged",
        direct_yosys_sha256="75e5dec62f9c016fc45793d49f1a64667b77bf2026b539ad9449813a6b049a61",
        tcl_compatible_yosys_sha256="90b09ace27193a491e5081db6094eaa6b58cdfea867c8647dbd7cd0832d6376b",
        direct_area="658.084000",
        tcl_compatible_area="641.060000",
        first_techmap_direct_type="$and",
        first_techmap_tcl_compatible_type="$reduce_or",
    ),
    "gcd-hier-mincost": KnownScenarioOutcome(
        scenario="gcd-hier-mincost",
        kind="known-equivalent-unchanged",
        direct_yosys_sha256="bf5509406205d9c208f0e21d9e763992ce2138635a12c3020c5f47602fafa012",
        tcl_compatible_yosys_sha256="bf5509406205d9c208f0e21d9e763992ce2138635a12c3020c5f47602fafa012",
        direct_area="775.922000",
        tcl_compatible_area="775.922000",
    ),
    "gcd-keep-modules-separator": KnownScenarioOutcome(
        scenario="gcd-keep-modules-separator",
        kind="known-equivalent-unchanged",
        direct_yosys_sha256="5aa3df655009d58862794a83135ee8c19decf1b822ffd72c038b7c343ee7d3be",
        tcl_compatible_yosys_sha256="5aa3df655009d58862794a83135ee8c19decf1b822ffd72c038b7c343ee7d3be",
        direct_area="641.060000",
        tcl_compatible_area="641.060000",
    ),
    "asap7-mock-cpu-mock-mem": KnownScenarioOutcome(
        scenario="asap7-mock-cpu-mock-mem",
        kind="known-blocker-unchanged",
        direct_yosys_sha256="33b7a0f8787d8d1ff493a167e731a099da8b51479b93278467643f4d4358297d",
        tcl_compatible_yosys_sha256="8f31a68a4a2e7225938575273baef7f3eddb320a1554422dd95429a16c73999d",
        direct_area="6280.203780",
        tcl_compatible_area="6280.203780",
        final_verilog_alignment_summary={
            "component_count": 6,
            "evaluated_component_count": 6,
            "unevaluated_component_count": 0,
            "exact_mismatched_component_count": 6,
            "exact_mismatched_cells": 7,
            "value_multiset_mismatched_cells": 0,
            "known_commutative_exact_mismatched_cells": 7,
            "non_commutative_exact_mismatched_cells": 0,
            "commutative_normalized_mismatched_cells": 0,
            "all_evaluated_exact_mismatches_known_commutative": True,
            "all_evaluated_same_after_commutative_normalization": True,
            "all_evaluated_same_by_cell_value_multiset": True,
        },
    ),
    "gcd-retime": KnownScenarioOutcome(
        scenario="gcd-retime",
        kind="known-equivalent-unchanged",
        direct_yosys_sha256="3cc5377f42cccc9104596f0eecd62acb7bac03dfc317756a07d7efe8a1c40b45",
        tcl_compatible_yosys_sha256="3cc5377f42cccc9104596f0eecd62acb7bac03dfc317756a07d7efe8a1c40b45",
        direct_area="604.618000",
        tcl_compatible_area="604.618000",
    ),
    "gcd-hier-basic": KnownScenarioOutcome(
        scenario="gcd-hier-basic",
        kind="known-equivalent-unchanged",
        direct_yosys_sha256="119fac3f7377958b6720797d6a4e0b58cca77ad9de9711f585bfd6fbdff29682",
        tcl_compatible_yosys_sha256="119fac3f7377958b6720797d6a4e0b58cca77ad9de9711f585bfd6fbdff29682",
        direct_area="946.162000",
        tcl_compatible_area="946.162000",
    ),
    "sky130hd-gcd-swap": KnownScenarioOutcome(
        scenario="sky130hd-gcd-swap",
        kind="known-equivalent-unchanged",
        direct_yosys_sha256="36b5508d1c6b96d68b27783c50a00054395fe7a1f1e0773bf025203fd35ff8d0",
        tcl_compatible_yosys_sha256="36b5508d1c6b96d68b27783c50a00054395fe7a1f1e0773bf025203fd35ff8d0",
        direct_area="2313.468800",
        tcl_compatible_area="2313.468800",
    ),
    "nangate45-gcd-wrapped": KnownScenarioOutcome(
        scenario="nangate45-gcd-wrapped",
        kind="known-equivalent-unchanged",
        direct_yosys_sha256="82d8179378ea481b6318ec346043b3089a9969022596a66ae2e8e1e99648603d",
        tcl_compatible_yosys_sha256="82d8179378ea481b6318ec346043b3089a9969022596a66ae2e8e1e99648603d",
        direct_area="466.032000",
        tcl_compatible_area="466.032000",
    ),
    "gf180-ibex-slang-canonicalize": KnownScenarioOutcome(
        scenario="gf180-ibex-slang-canonicalize",
        kind="known-equivalent-unchanged",
        direct_yosys_sha256="caaa00f925dbee370631c718b9ee30f3d8c0a7a1d059982f8587dd815806cd6a",
        tcl_compatible_yosys_sha256="caaa00f925dbee370631c718b9ee30f3d8c0a7a1d059982f8587dd815806cd6a",
        direct_area="",
        tcl_compatible_area="",
    ),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Classify existing direct-pyosys regression results against known expected outcomes."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--summary-json",
        help="JSON produced by yosys_direct_regression.py --json.",
    )
    source.add_argument(
        "--scenario",
        choices=sorted(yosys_direct_regression.SCENARIOS),
        help="Scenario to summarize from an existing work directory.",
    )
    parser.add_argument(
        "--work-home",
        default="orfs_py_yosys_direct_regression",
        help="Regression work_home base or a single scenario work_home when --scenario is used.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--expect",
        choices=("any", "stable", "observable-ready", "default-ready", "no-regression", "fixed"),
        default="any",
        help=(
            "Optional expectation. stable requires all known expected-different scenarios to match their "
            "recorded baseline and expected-same scenarios to be equivalent; observable-ready keeps the "
            "stable outcome baseline and is intended to be paired with yosys_direct_readiness.py's "
            "observable gate for known byte-different scenarios; default-ready additionally rejects "
            "known real byte-identical blockers while allowing rejected diagnostic scenarios; "
            "no-regression also accepts unbaselined expected-different results; fixed requires every "
            "scenario to be equivalent."
        ),
    )
    args = parser.parse_args(argv)

    outcomes = _load_outcomes(args)
    if args.json:
        print(json.dumps([asdict(item) for item in outcomes], indent=2, sort_keys=True))
    else:
        _print_outcomes(outcomes)

    return 0 if _expectation_ok(outcomes, args.expect) else 1


def _load_outcomes(args: argparse.Namespace) -> list[OutcomeSummary]:
    if args.summary_json:
        return [classify_result(item) for item in _load_summary_json(Path(args.summary_json))]

    scenario = yosys_direct_regression.SCENARIOS[args.scenario]
    work_home = _scenario_work_home(Path(args.work_home), scenario.name)
    summary = yosys_direct_regression._summarize_scenario(scenario, str(work_home))
    result = yosys_direct_regression._result_from_summary(
        scenario,
        str(work_home),
        summary,
        passed=True,
    )
    result.passed = yosys_direct_regression.yosys_ab_compare._expectation_ok(summary, scenario.expect)
    return [classify_result(asdict(result))]


def classify_result(result: dict[str, Any]) -> OutcomeSummary:
    name = str(result["name"])
    expect = str(result["expect"])
    equivalent = bool(result["equivalent"])
    direct_sha, tcl_sha = _artifact_sha_pair(result, "1_2_yosys.v")
    if not direct_sha and not tcl_sha:
        direct_sha, tcl_sha = _artifact_sha_pair(result, "1_1_yosys_canonicalize.rtlil")
    direct_area = str(result.get("direct_area", ""))
    tcl_area = str(result.get("tcl_compatible_area", ""))
    techmap_first_diff = _techmap_first_diff(result.get("techmap_order"))
    final_equivalence = _final_equivalence(result.get("final_equivalence"))
    final_verilog_shape = _final_verilog_shape(result.get("final_verilog_shape"))

    known = KNOWN_OUTCOMES.get(name)
    if equivalent:
        if known and known.kind == "known-equivalent-unchanged":
            if _matches_known(
                known,
                direct_sha,
                tcl_sha,
                direct_area,
                tcl_area,
                result.get("techmap_order"),
                result.get("final_verilog_shape"),
            ):
                outcome = known.kind
                message = "matches recorded expected-same baseline"
            else:
                outcome = "equivalent-new-shape"
                message = "still equivalent, but SHA/area evidence no longer matches the recorded baseline"
        else:
            outcome = "equivalent"
            message = "direct and Tcl-compatible artifacts match"
    elif expect == "same":
        outcome = "regression"
        message = "scenario is expected-same but artifacts differ"
    else:
        if known and _matches_known(
            known,
            direct_sha,
            tcl_sha,
            direct_area,
            tcl_area,
            result.get("techmap_order"),
            result.get("final_verilog_shape"),
        ):
            outcome = known.kind
            message = "matches recorded expected-different baseline"
            if final_equivalence:
                message += f"; {final_equivalence}"
            if final_verilog_shape:
                message += f"; {final_verilog_shape}"
        elif known:
            outcome = "expected-different-new-shape"
            message = "still different, but SHA/area/techmap evidence no longer matches the recorded baseline"
            if final_equivalence:
                message += f"; {final_equivalence}"
            if final_verilog_shape:
                message += f"; {final_verilog_shape}"
        else:
            outcome = "expected-different-unbaselined"
            message = "different as expected, with no fixed baseline recorded in this classifier"
            if final_equivalence:
                message += f"; {final_equivalence}"
            if final_verilog_shape:
                message += f"; {final_verilog_shape}"

    passed = bool(result.get("passed", False))
    return OutcomeSummary(
        name=name,
        expect=expect,
        passed=passed,
        equivalent=equivalent,
        outcome=outcome,
        message=message,
        direct_area=direct_area,
        tcl_compatible_area=tcl_area,
        direct_yosys_sha256=direct_sha,
        tcl_compatible_yosys_sha256=tcl_sha,
        techmap_first_diff=techmap_first_diff,
        final_equivalence=final_equivalence,
        final_verilog_shape=final_verilog_shape,
        work_home=str(result.get("work_home", "")),
    )


def _load_summary_json(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text())
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        raise ValueError(f"expected list or dict in {path}")
    return data


def _scenario_work_home(work_home: Path, scenario_name: str) -> Path:
    if (work_home / "direct").exists() and (work_home / "tclcompat").exists():
        return work_home.resolve()
    return (work_home / scenario_name).resolve()


def _artifact_sha_pair(result: dict[str, Any], artifact_name: str) -> tuple[str, str]:
    for artifact in result.get("artifacts", []):
        if artifact.get("artifact") == artifact_name:
            return str(artifact.get("direct_sha256", "")), str(artifact.get("tcl_compatible_sha256", ""))
    return "", ""


def _matches_known(
    known: KnownScenarioOutcome,
    direct_sha: str,
    tcl_sha: str,
    direct_area: str,
    tcl_area: str,
    techmap_order: Any,
    final_verilog_shape: Any = None,
) -> bool:
    if direct_sha != known.direct_yosys_sha256 or tcl_sha != known.tcl_compatible_yosys_sha256:
        return False
    if direct_area != known.direct_area or tcl_area != known.tcl_compatible_area:
        return False
    if known.final_verilog_alignment_summary is not None:
        if not isinstance(final_verilog_shape, dict):
            return False
        if (
            final_verilog_shape.get("signal_component_alignment_summary")
            != known.final_verilog_alignment_summary
        ):
            return False
    if known.first_techmap_direct_type is None and known.first_techmap_tcl_compatible_type is None:
        return True
    if not isinstance(techmap_order, dict):
        return False
    return (
        techmap_order.get("direct_type") == known.first_techmap_direct_type
        and techmap_order.get("tcl_compatible_type") == known.first_techmap_tcl_compatible_type
    )


def _techmap_first_diff(techmap_order: Any) -> str | None:
    if not isinstance(techmap_order, dict):
        return None
    if techmap_order.get("first_different_block") is None:
        return None
    return (
        f"block {techmap_order.get('first_different_block')} "
        f"index {techmap_order.get('first_type_diff_index')}: "
        f"direct {techmap_order.get('direct_type')} vs "
        f"tcl-compatible {techmap_order.get('tcl_compatible_type')}"
    )


def _final_equivalence(final: Any) -> str | None:
    if not isinstance(final, dict):
        return None
    observable = bool(final.get("observable_output_equivalence"))
    full = bool(final.get("full_equivalence"))
    proven = final.get("proven")
    unproven = final.get("unproven")
    unproven_outputs = final.get("unproven_outputs")
    unproven_internal = final.get("unproven_internal")
    if full:
        return f"final netlists fully equivalent ({proven} proven, {unproven} unproven)"
    if observable:
        return (
            "final netlists have proven top-output equivalence "
            f"({proven} proven, {unproven} unproven; "
            f"outputs={unproven_outputs}, internal={unproven_internal})"
        )
    return (
        "final netlist equivalence not proven "
        f"({proven} proven, {unproven} unproven; "
        f"outputs={unproven_outputs}, internal={unproven_internal})"
    )


def _final_verilog_shape(shape: Any) -> str | None:
    if not isinstance(shape, dict):
        return None
    same_shape = bool(shape.get("same_shape"))
    same_type_order = bool(shape.get("same_type_order_by_module"))
    same_ports = bool(shape.get("same_port_connections_by_order"))
    consistent_rename = bool(shape.get("consistent_signal_rename"))
    changed_connections = shape.get("changed_connections")
    left_conflicts = shape.get("left_conflict_count")
    right_conflicts = shape.get("right_conflict_count")
    left_modules = shape.get("left_module_count")
    right_modules = shape.get("right_module_count")
    left_instances = shape.get("left_total_instances")
    right_instances = shape.get("right_total_instances")
    comparable_cells = shape.get("cell_port_comparable_cells")
    changed_cells = shape.get("cell_port_changed_cells")
    same_value_multiset_cells = shape.get("cell_port_same_value_multiset_changed_cells")
    different_value_multiset_cells = shape.get("cell_port_different_value_multiset_changed_cells")
    message = (
        "final Verilog "
        f"same_shape={same_shape} "
        f"modules={left_modules}/{right_modules} "
        f"instances={left_instances}/{right_instances} "
        f"type_order={same_type_order} "
        f"port_connections={same_ports} "
        f"consistent_rename={consistent_rename} "
        f"changed_connections={changed_connections} "
        f"conflicts={left_conflicts}/{right_conflicts}"
    )
    if comparable_cells is not None:
        message += (
            "; cell_port_drift "
            f"comparable={comparable_cells} "
            f"changed={changed_cells} "
            f"same_value_multiset={same_value_multiset_cells} "
            f"different_value_multiset={different_value_multiset_cells}"
        )
        same_value_types = _count_list(shape.get("cell_port_same_value_multiset_cell_types"), limit=5)
        different_value_types = _count_list(
            shape.get("cell_port_different_value_multiset_cell_types"), limit=5
        )
        if same_value_types:
            message += f"; same-value cell types: {same_value_types}"
        if different_value_types:
            message += f"; different-value cell types: {different_value_types}"
        same_value_ports = _count_list(
            shape.get("cell_port_same_value_multiset_changed_port_sets"), limit=5
        )
        different_value_ports = _count_list(
            shape.get("cell_port_different_value_multiset_changed_port_sets"), limit=5
        )
        if same_value_ports:
            message += f"; same-value changed port sets: {same_value_ports}"
        if different_value_ports:
            message += f"; different-value changed port sets: {different_value_ports}"
        component_links = shape.get("cell_port_drift_component_links")
        if isinstance(component_links, list) and component_links:
            link = _first_component_link(component_links, drift_class="different-value-multiset")
            if link is None:
                link = _first_component_link(component_links)
            if link is not None:
                message += f"; first drift component link {_component_link_text(link)}"
    for label, key in (
        ("cell_types", "changed_cell_types"),
        ("ports", "changed_ports"),
        ("modules", "changed_modules"),
    ):
        text = _count_list(shape.get(key))
        if text:
            message += f"; changed {label}: {text}"
    first = shape.get("first_diff")
    if isinstance(first, dict):
        changed_ports = first.get("changed_ports")
        message += (
            "; first parsed diff "
            f"{first.get('module')} index={first.get('index')} "
            f"{first.get('left_type')}/{first.get('right_type')} "
            f"{first.get('left_instance')}/{first.get('right_instance')} "
            f"changed_ports={changed_ports}"
        )
    samples = shape.get("changed_connection_samples")
    if isinstance(samples, list) and samples:
        sample = samples[0]
        if isinstance(sample, dict):
            message += (
                "; first changed connection "
                f"{sample.get('module')} index={sample.get('cell_index')} "
                f"{sample.get('cell_type')} {sample.get('instance')}.{sample.get('port')} "
                f"{sample.get('left_signal')}->{sample.get('right_signal')}"
            )
    contexts = shape.get("changed_signal_contexts")
    if isinstance(contexts, list) and contexts:
        context = contexts[0]
        if isinstance(context, dict):
            message += (
                "; first signal context "
                f"{context.get('left_signal')} "
                f"d/l={context.get('left_driver_count')}/{context.get('left_load_count')} -> "
                f"{context.get('right_signal')} "
                f"d/l={context.get('right_driver_count')}/{context.get('right_load_count')} "
                f"driver_sig={context.get('same_driver_signatures')} "
                f"load_sig={context.get('same_load_signatures')}"
            )
    components = shape.get("changed_signal_components")
    if isinstance(components, list) and components:
        component = components[0]
        if isinstance(component, dict):
            neighborhood = component.get("neighborhood")
            neighborhood_text = ""
            if isinstance(neighborhood, dict):
                alignment = neighborhood.get("alignment")
                alignment_text = ""
                if isinstance(alignment, dict):
                    mismatch_text = ""
                    mismatches = alignment.get("exact_mismatch_samples")
                    if isinstance(mismatches, list) and mismatches and isinstance(mismatches[0], dict):
                        mismatch = mismatches[0]
                        mismatch_text = (
                            f" first_exact_mismatch="
                            f"{mismatch.get('left_cell_type')}/{mismatch.get('right_cell_type')}"
                            f" same_values={mismatch.get('same_value_multiset')}"
                            f" commutative={mismatch.get('known_commutative_port_swap')}"
                            f" group={','.join(mismatch.get('commutative_port_group') or [])}"
                        )
                    alignment_text = (
                        f" multiset_align={alignment.get('same_by_cell_value_multiset')}"
                        f" exact_mismatches={alignment.get('exact_mismatched_cells')}"
                        f" multiset_mismatches={alignment.get('value_multiset_mismatched_cells')}"
                        f" commutative_norm={alignment.get('commutative_normalized_mismatched_cells')}"
                        f" commutative_exact={alignment.get('known_commutative_exact_mismatched_cells')}"
                        f" all_commutative={alignment.get('all_exact_mismatches_known_commutative')}"
                        f" same_after_commutative_norm="
                        f"{alignment.get('same_after_commutative_normalization')}"
                        f"{mismatch_text}"
                    )
                neighborhood_text = (
                    f" cells={neighborhood.get('left_cell_count')}/{neighborhood.get('right_cell_count')}"
                    f" type_counts={neighborhood.get('same_cell_type_counts')}"
                    f" touch_sigs={neighborhood.get('same_touch_signature_counts')}"
                    f"{alignment_text}"
                )
            message += (
                "; first signal component "
                f"{component.get('module')} "
                f"changed={component.get('changed_connections')} "
                f"signals={component.get('left_signal_count')}/{component.get('right_signal_count')} "
                f"shared={component.get('shared_signal_count')} "
                f"same_set={component.get('same_signal_set')}"
                f"{neighborhood_text}"
            )
    alignment_summary = shape.get("signal_component_alignment_summary")
    if isinstance(alignment_summary, dict):
        message += (
            "; signal component alignment summary "
            f"components={alignment_summary.get('component_count')} "
            f"evaluated={alignment_summary.get('evaluated_component_count')} "
            f"unevaluated={alignment_summary.get('unevaluated_component_count')} "
            f"exact={alignment_summary.get('exact_mismatched_cells')} "
            f"multiset={alignment_summary.get('value_multiset_mismatched_cells')} "
            f"commutative_exact={alignment_summary.get('known_commutative_exact_mismatched_cells')} "
            f"non_commutative_exact={alignment_summary.get('non_commutative_exact_mismatched_cells')} "
            f"commutative_norm={alignment_summary.get('commutative_normalized_mismatched_cells')} "
            f"all_commutative="
            f"{alignment_summary.get('all_evaluated_exact_mismatches_known_commutative')} "
            f"all_commutative_norm="
            f"{alignment_summary.get('all_evaluated_same_after_commutative_normalization')} "
            f"all_multiset={alignment_summary.get('all_evaluated_same_by_cell_value_multiset')}"
        )
    return message


def _count_list(value: Any, *, limit: int = 3) -> str:
    if not isinstance(value, list):
        return ""
    rows = []
    for item in value[:limit]:
        if isinstance(item, dict):
            rows.append(f"{item.get('name')}={item.get('count')}")
    return ", ".join(rows)


def _first_component_link(value: list[Any], *, drift_class: str | None = None) -> dict[str, Any] | None:
    for item in value:
        if not isinstance(item, dict):
            continue
        if drift_class is not None and item.get("drift_class") != drift_class:
            continue
        return item
    return None


def _component_link_text(link: dict[str, Any]) -> str:
    return (
        f"{link.get('drift_class')} "
        f"{link.get('cell_type')} {link.get('instance')} "
        f"component={link.get('component_index')} "
        f"changed={link.get('component_changed_connections')} "
        f"same_set={link.get('component_same_signal_set')} "
        f"type_counts={link.get('component_same_cell_type_counts')} "
        f"touch_sigs={link.get('component_same_touch_signature_counts')} "
        f"align={link.get('component_alignment_same_by_value_multiset')} "
        f"exact={link.get('component_alignment_exact_mismatches')} "
        f"multiset={link.get('component_alignment_value_multiset_mismatches')} "
        f"commutative_norm={link.get('component_alignment_commutative_normalized_mismatches')} "
        f"commutative_exact={link.get('component_alignment_known_commutative_exact_mismatches')} "
        f"all_commutative={link.get('component_alignment_all_exact_mismatches_known_commutative')} "
        f"same_after_commutative_norm="
        f"{link.get('component_alignment_same_after_commutative_normalization')}"
    )


def _print_outcomes(outcomes: list[OutcomeSummary]) -> None:
    print("[orfs-yosys-direct-outcome] summary")
    for outcome in outcomes:
        status = "PASS" if outcome.passed else "FAIL"
        print(f"  {status} {outcome.name}: {outcome.outcome}")
        print(f"    {outcome.message}")
        print(f"    equivalent: {outcome.equivalent}")
        print(f"    area: direct={outcome.direct_area or 'n/a'} tcl-compatible={outcome.tcl_compatible_area or 'n/a'}")
        if outcome.direct_yosys_sha256 or outcome.tcl_compatible_yosys_sha256:
            print(f"    direct:         {outcome.direct_yosys_sha256}")
            print(f"    tcl-compatible: {outcome.tcl_compatible_yosys_sha256}")
        if outcome.techmap_first_diff:
            print(f"    first techmap diff: {outcome.techmap_first_diff}")
        if outcome.final_equivalence:
            print(f"    final equivalence: {outcome.final_equivalence}")
        if outcome.final_verilog_shape:
            print(f"    final Verilog shape: {outcome.final_verilog_shape}")


def _expectation_ok(outcomes: list[OutcomeSummary], expectation: str) -> bool:
    if expectation == "any":
        return True
    if expectation == "fixed":
        return bool(outcomes) and all(item.equivalent for item in outcomes)
    if expectation == "no-regression":
        return bool(outcomes) and all(item.outcome != "regression" for item in outcomes)
    if expectation == "stable":
        return bool(outcomes) and all(item.outcome in STABLE_OUTCOMES for item in outcomes)
    if expectation == "observable-ready":
        return bool(outcomes) and all(item.outcome in OBSERVABLE_READY_OUTCOMES for item in outcomes)
    if expectation == "default-ready":
        return bool(outcomes) and all(_default_ready_outcome_ok(item) for item in outcomes)
    raise ValueError(f"unknown expectation {expectation!r}")


def _default_ready_outcome_ok(outcome: OutcomeSummary) -> bool:
    return outcome.outcome in DEFAULT_READY_OUTCOMES


if __name__ == "__main__":
    raise SystemExit(main())
