# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import importlib.util
import contextlib
import copy
import io
import json
import os
import re
import sys
import tempfile
import types
from dataclasses import asdict
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))
fake_openroad = types.ModuleType("openroad")
fake_openroad.sta = types.SimpleNamespace()
sys.modules.setdefault("openroad", fake_openroad)

from orfs.compat import run_env_script_pair, run_python_file, run_stage_hooks, run_stage_post_hook, skip_stage_post_hook
from orfs.config import load_flow_config
from orfs.flow_stages import yosys as yosys_stage
from orfs.flow_stages import yosys_canonicalize as yosys_canonicalize_stage
from orfs.openroad_api import install_openroad_aliases
from orfs.openroad_helpers import apply_derate, apply_set_rc, place_density, read_sdc, read_sta_spef
from orfs.runner import (
    ALIASES,
    STAGES,
    bash_shell_command,
    command_shell_command,
    concat_cdl_command,
    convert_rve_command,
    correlate_rc_command,
    drc_command,
    elapsed_commands,
    gds_merge_command,
    klayout_report_command,
    klayout_tech_commands,
    klayout_view_command,
    lvs_command,
    metadata_check_command,
    metadata_generate_command,
    memory_report_commands,
    open_command,
    openroad_script_command,
    rc_csv_command,
    result_odb_files,
    rule_update_command,
    run_openroad_script_command,
    run_yosys_command,
    stage_order,
    view_cells_command,
    write_result_command,
)
from orfs.stage_entry import STAGE_HOOK_NAMES
from orfs.tools.inventory import (
    missing_flow_script_companions,
    missing_openroad_tcl_wrappers,
    missing_platform_design_companions,
    missing_yosys_tcl_wrappers,
    non_direct_yosys_tcl_wrappers,
    platform_tcl_files,
    referenced_yosys_tcl_files,
    tcl_bridge_flow_script_companions,
    tcl_bridge_platform_design_companions,
    wrapper_only_flow_script_companions,
    wrapper_only_platform_design_companions,
    yosys_direct_stage_companions,
)
from orfs.tools.artifact_compare import compare_dirs
from orfs.tools.target_coverage import coverage, missing_targets
from orfs.tools.yosys_blif_compare import compare_blif
from orfs.tools.yosys_direct_branch_coverage import branch_coverage
from orfs.tools.yosys_direct_complex_risk import assess_complex_risk
from orfs.tools.yosys_direct_observable_gate import check_observable_result
from orfs.tools.yosys_direct_readiness import (
    _auto_complex_risk_paths,
    _complex_risk_blockers,
    _complex_risk_check,
    _default_ready_blockers,
    _effective_complex_risk_policy,
    _outcome_check,
    readiness_report,
)
from orfs.tools.yosys_direct_tcl_mapping import MAPPINGS, missing_mapping_evidence
from orfs.tools.yosys_direct_outcome import KNOWN_OUTCOMES, _expectation_ok, classify_result
from orfs.tools.yosys_direct_regression import SCENARIOS
from orfs.tools.yosys_direct_synth_audit import audit_synth_coverage, missing_evidence_items
from orfs.tools.yosys_final_equiv_check import _equiv_counts, _signal_base, _top_outputs, _unproven_signals
from orfs.tools.yosys_rtlil_order_compare import compare_rtlil_order
from orfs.tools.yosys_techmap_source_audit import audit_techmap_source
from orfs.tools.yosys_techmap_log_compare import compare_techmap_logs
from orfs.tools.yosys_verilog_netlist_compare import compare_verilog_netlists
from orfs.tools.yosys_xtrace_state_compare import compare_xtrace_state
from orfs.tools.yosys_xtrace_id_order import compare_id_order
from orfs.yosys.direct_common import YosysDirectUnavailable
from orfs.yosys.direct_runtime import DirectYosysRuntime, _token, env_bool, pairs, words
from orfs.yosys.direct_synth import (
    EXPANDED_SYNTH_INTENTIONALLY_UNSUPPORTED_OPTIONS,
    EXPANDED_SYNTH_SUPPORTED_OPTIONS,
    SynthOptions,
)
from orfs.yosys_direct import DirectYosys, direct_stage_for_script, direct_unavailable_reason, run_stage
from orfs.yosys_helpers import _pyosys_pythonpath, _resolve_slang_plugin


class FakeDesign:
    def __init__(self) -> None:
        self.commands: list[str] = []

    def evalTclString(self, script: str) -> str:
        self.commands.append(script)
        return ""


class FailingTclDesign(FakeDesign):
    def evalTclString(self, script: str) -> str:
        self.commands.append(script)
        raise RuntimeError("Tcl SDC source failed")


class FakeCtx:
    def __init__(self, env: dict[str, str]) -> None:
        self.design = FakeDesign()
        self.env = env
        self.stage_hook_name = ""
        self.stage_post_hook_ran = False


def main() -> int:
    checks = [
        ("config wrappers", _check_config_wrappers),
        ("platform wrappers", _check_platform_wrappers),
        ("config load", _check_config_load),
        ("all config load", _check_all_config_load),
        ("referenced Tcl companions", _check_referenced_tcl_wrappers),
        ("Yosys Tcl companions", _check_yosys_tcl_wrappers),
        ("pyosys runner wiring", _check_pyosys_runner_wiring),
        ("pyosys import source detection", _check_pyosys_import_source_detection),
        ("direct pyosys runtime", _check_direct_pyosys_runtime),
        ("direct pyosys policy", _check_direct_pyosys_policy),
        ("direct pyosys mock memories", _check_direct_pyosys_mock_memories),
        ("cached netlist Python stage", _check_cached_netlist_python_stage),
        ("stage order", _check_stage_order),
        ("no-deps stage order", _check_no_deps_stage_order),
        ("Makefile do-step coverage", _check_makefile_do_step_coverage),
        ("explicit target coverage", _check_explicit_target_coverage),
        ("script pair auto", _check_script_pair_auto),
        ("derate script pair", _check_derate_script_pair),
        ("set rc script pair", _check_set_rc_script_pair),
        ("SDC default Tcl mode", _check_sdc_default_tcl_mode),
        ("hook script pair auto", _check_hook_script_pair_auto),
        ("hook explicit tcl and python", _check_hook_explicit_tcl_and_python),
        ("Python hook validation", _check_python_hook_validation),
        ("Tcl hook coverage", _check_tcl_hook_coverage),
        ("post hook once/skip", _check_post_hook_once_skip),
        ("synth metrics Python stage", _check_synth_metrics_python_stage),
        ("auxiliary script Python ports", _check_auxiliary_script_python_ports),
        ("GF180 PDN Python ports", _check_gf180_pdn_python_ports),
        ("open command", _check_open_command),
        ("write result command", _check_write_result_command),
        ("OpenROAD args parsing", _check_openroad_args_parsing),
        ("write all result scan", _check_write_all_result_scan),
        ("utility commands", _check_utility_commands),
        ("run-yosys script dispatch", _check_run_yosys_script_dispatch),
        ("auxiliary command coverage", _check_auxiliary_commands),
        ("gui python bridge source", _check_gui_python_bridge_source),
        ("OpenROAD PDN facade source", _check_openroad_pdn_facade_source),
        ("Yosys A/B compare tool", _check_yosys_ab_compare_tool),
        ("Yosys direct regression tool", _check_yosys_direct_regression_tool),
        ("Yosys direct outcome tool", _check_yosys_direct_outcome_tool),
        ("Yosys direct observable gate tool", _check_yosys_direct_observable_gate_tool),
        ("Yosys final equivalence tool", _check_yosys_final_equiv_tool),
        ("Yosys Verilog netlist compare tool", _check_yosys_verilog_netlist_compare_tool),
        ("Yosys direct coverage tool", _check_yosys_direct_coverage_tool),
        ("Yosys direct synth audit tool", _check_yosys_direct_synth_audit_tool),
        ("Yosys direct branch coverage tool", _check_yosys_direct_branch_coverage_tool),
        ("Yosys direct complex risk tool", _check_yosys_direct_complex_risk_tool),
        ("Yosys direct Tcl mapping tool", _check_yosys_direct_tcl_mapping_tool),
        ("Yosys direct readiness tool", _check_yosys_direct_readiness_tool),
        ("Yosys RTLIL order compare tool", _check_yosys_rtlil_order_compare_tool),
        ("Yosys BLIF compare tool", _check_yosys_blif_compare_tool),
        ("Yosys techmap log compare tool", _check_yosys_techmap_log_compare_tool),
        ("Yosys techmap source audit tool", _check_yosys_techmap_source_audit_tool),
        ("Yosys isolated techmap probe tool", _check_yosys_isolated_techmap_probe_tool),
        ("Yosys xtrace id order tool", _check_yosys_xtrace_id_order_tool),
        ("Yosys xtrace state compare tool", _check_yosys_xtrace_state_compare_tool),
        ("Tcl bridge audit tool", _check_tcl_bridge_audit_tool),
        ("artifact compare tool", _check_artifact_compare_tool),
        ("Tcl/Python A/B summary tool", _check_tcl_python_ab_summary_tool),
        ("Tcl/Python A/B matrix tool", _check_tcl_python_ab_matrix_tool),
        ("Tcl/Python A/B runner tool", _check_tcl_python_ab_run_tool),
        ("stage deliverable report tool", _check_stage_deliverable_report_tool),
        ("runtime preflight tool", _check_runtime_preflight_tool),
        ("materialize Python compatibility tool", _check_materialize_python_compat_tool),
        ("no Makefile calls", _check_no_makefile_calls),
    ]
    for name, check in checks:
        check()
        print(f"PASS {name}")
    return 0


def _check_config_wrappers() -> None:
    direct = load_flow_config("designs/nangate45/gcd/config.mk")
    if direct.get("DESIGN_NAME") != "gcd":
        raise AssertionError("config.mk should load directly without requiring config.py wrappers")


def _check_artifact_compare_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "artifact_compare.py"
    _require_text(tool, "DirectoryComparison")
    _require_text(tool, "--normalize-spef-date")
    _require_text(tool, "--fail-on-diff")


def _check_tcl_python_ab_summary_tool() -> None:
    import tempfile

    tool = PYTHON_DIR / "orfs" / "tools" / "tcl_python_ab_summary.py"
    _require_text(tool, "TclPythonAbSummary")
    _require_text(tool, "--work-home")
    _require_text(tool, "detail_route_violations")
    _require_text(tool, "pdnsim_connected_nets")
    _require_text(tool, "results_match")
    _require_text(tool, "final_artifacts_match")
    _require_text(tool, "log_error_comparison")
    _require_text(tool, "shared_error_like")
    _require_text(tool, "--fail-on-results-diff")
    _require_text(tool, "--fail-on-reports-diff")
    _require_text(tool, "--fail-on-final-artifacts-diff")
    _require_text(tool, "--fail-on-unshared-errors")
    _require_text(tool, "summary.results_match")
    _require_text(tool, "summary.reports_match")
    _require_text(tool, "summary.final_artifacts_match")

    from orfs.tools.tcl_python_ab_summary import (
        _compare_log_errors,
        _summarize_logs,
        build_summary_from_work_home,
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        work_home = Path(tmp_dir)
        rel = Path("nangate45") / "gcd" / "base"
        for side in ("tcl", "py"):
            for kind in ("results", "reports", "logs"):
                (work_home / side / kind / rel).mkdir(parents=True)
            (work_home / side / "results" / rel / "6_final.v").write_text("module gcd; endmodule\n")
            (work_home / side / "reports" / rel / "6_finish.rpt").write_text("finish\n")
            (work_home / side / "logs" / rel / "5_route.log").write_text(
                "Number of violations = 0\n"
                "Set init value: \\frame_error_reg = 1'0\n"
                "Creating register for signal `\\uart_rx.\\overrun_error_reg'\n"
            )
        summary = build_summary_from_work_home(
            work_home,
            platform="nangate45",
            design="gcd",
            variant="base",
            left_label="tcl",
            right_label="py",
            normalize_spef_date=True,
        )
        if summary.results.different or summary.results.missing:
            raise AssertionError(f"A/B summary should see matching synthetic results: {summary.results}")
        if not summary.results_match or not summary.reports_match:
            raise AssertionError(f"A/B summary should expose matching result/report flags: {summary}")
        if summary.final_artifacts_match:
            raise AssertionError("A/B summary should not report final artifacts as matching when most are absent")
        if summary.left_logs.detail_route_violations != ["5_route.log:0"]:
            raise AssertionError(f"A/B summary did not capture violation count: {summary.left_logs}")
        if summary.left_logs.error_lines or summary.right_logs.error_lines or not summary.pass_like:
            raise AssertionError(f"A/B summary should not treat *_error_reg signal names as log errors: {summary}")
        error_log_dir = work_home / "error_logs"
        error_log_dir.mkdir()
        (error_log_dir / "bad.log").write_text("ERROR: real failure\n")
        real_error = _summarize_logs(error_log_dir)
        if not real_error.error_lines:
            raise AssertionError("A/B summary should still capture real ERROR-tagged log lines")
        shared = _compare_log_errors(
            [
                "1_2_yosys.log:10: Warning: ABC: execution of command "
                '"/tmp/yosys-abc-AAA/abc.script" failed: return code 134.'
            ],
            [
                "1_2_yosys.log:12: Warning: ABC: execution of command "
                '"/tmp/yosys-abc-BBB/abc.script" failed: return code 134.'
            ],
        )
        if len(shared.shared) != 1 or shared.left_only or shared.right_only:
            raise AssertionError(f"A/B summary should classify normalized ABC warnings as shared: {shared}")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        left = root / "left"
        right = root / "right"
        left.mkdir()
        right.mkdir()
        (left / "same.txt").write_text("same\n")
        (right / "same.txt").write_text("same\n")
        (left / "diff.txt").write_text("left\n")
        (right / "diff.txt").write_text("right\n")
        (left / "only_left.txt").write_text("left only\n")
        result = compare_dirs(left, right)
        if (result.total, result.same, result.different, result.missing) != (3, 1, 1, 1):
            raise AssertionError(f"unexpected artifact comparison summary: {result}")
        if result.first_difference != "diff.txt":
            raise AssertionError(f"unexpected first difference: {result.first_difference}")


def _check_tcl_python_ab_matrix_tool() -> None:
    import tempfile

    tool = PYTHON_DIR / "orfs" / "tools" / "tcl_python_ab_matrix.py"
    _require_text(tool, "TclPythonAbMatrix")
    _require_text(tool, "--fail-on-errors")
    _require_text(tool, "--fail-on-results-diff")
    _require_text(tool, "--fail-on-reports-diff")
    _require_text(tool, "--fail-on-final-artifacts-diff")
    _require_text(tool, "--fail-on-unshared-errors")
    _require_text(tool, "--summary-list")
    _require_text(tool, "read_summary_list")
    _require_text(tool, "--auto-discover")
    _require_text(tool, "--discover-root")
    _require_text(tool, "discover_summary_specs")
    _require_text(tool, "floorplan_or_partial")
    _require_text(tool, "final_artifacts_present")
    _require_text(tool, "shared_error_like")
    _require_text(tool, "shared_error_count")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    from orfs.tools.tcl_python_ab_matrix import _merge_specs, build_matrix, discover_summary_specs, read_summary_list

    def summary(
        *,
        pass_like: bool = True,
        results_match: bool = True,
        reports_match: bool = True,
        final_artifacts_match: bool = False,
        final_present: bool = False,
        left_errors: list[str] | None = None,
        right_errors: list[str] | None = None,
        shared_errors: list[str] | None = None,
    ) -> dict:
        final = [
            {
                "name": "6_final.odb",
                "left_sha256": "a",
                "right_sha256": "a" if final_artifacts_match else "b",
                "same": final_artifacts_match,
                "left_exists": final_present,
                "right_exists": final_present,
            }
        ]
        return {
            "left_label": "tcl",
            "right_label": "py",
            "pass_like": pass_like,
            "results_match": results_match,
            "reports_match": reports_match,
            "final_artifacts_match": final_artifacts_match,
            "results": {
                "total": 2,
                "same": 2 if results_match else 1,
                "different": 0 if results_match else 1,
                "missing": 0,
                "first_difference": "" if results_match else "3_3_place_gp.odb",
                "files": [],
            },
            "reports": {
                "total": 1,
                "same": 1 if reports_match else 0,
                "different": 0 if reports_match else 1,
                "missing": 0,
                "first_difference": "" if reports_match else "6_finish.rpt",
                "files": [],
            },
            "final_artifacts": final,
            "left_logs": {
                "log_dir": "",
                "detail_route_violations": [],
                "antenna_summaries": [],
                "pdnsim_connected_nets": [],
                "error_lines": left_errors or [],
            },
            "right_logs": {
                "log_dir": "",
                "detail_route_violations": [],
                "antenna_summaries": [],
                "pdnsim_connected_nets": [],
                "error_lines": right_errors or [],
            },
            "log_error_comparison": {
                "shared": shared_errors or [],
                "left_only": [],
                "right_only": [],
            },
            "shared_error_like": bool(shared_errors),
        }

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        floorplan = root / "floorplan.json"
        finish = root / "finish.json"
        shared = root / "shared.json"
        floorplan.write_text(json.dumps(summary()))
        finish.write_text(json.dumps(summary(final_artifacts_match=True, final_present=True)))
        shared.write_text(
            json.dumps(
                summary(
                    pass_like=False,
                    left_errors=["abc warning left"],
                    right_errors=["abc warning right"],
                    shared_errors=["abc warning"],
                )
            )
        )
        matrix = build_matrix([f"floorplan={floorplan}", f"finish={finish}", f"shared={shared}"])
        if matrix.total != 3 or matrix.pass_like != 2 or matrix.results_match != 3 or matrix.reports_match != 3:
            raise AssertionError(f"unexpected A/B matrix counts: {matrix}")
        if matrix.final_artifacts_match != 1 or matrix.final_artifacts_present != 1 or matrix.floorplan_or_partial != 2:
            raise AssertionError(f"unexpected A/B matrix final-artifact counts: {matrix}")
        if matrix.shared_error_like != 1 or matrix.shared_error_count != 1 or matrix.unshared_error_count != 0:
            raise AssertionError(f"unexpected A/B matrix shared-error counts: {matrix}")

        summary_list = root / "curated.txt"
        summary_list.write_text(
            "\n".join(
                [
                    "# curated local A/B evidence",
                    "",
                    f"floorplan={floorplan}",
                    f"finish={finish}",
                ]
            )
        )
        list_specs = read_summary_list(summary_list)
        if list_specs != [f"floorplan={floorplan}", f"finish={finish}"]:
            raise AssertionError(f"unexpected summary-list specs: {list_specs}")
        list_matrix = build_matrix(list_specs)
        if list_matrix.total != 2 or list_matrix.final_artifacts_match != 1:
            raise AssertionError(f"unexpected summary-list matrix: {list_matrix}")

        legacy = root / "legacy.json"
        legacy_data = summary(
            pass_like=False,
            left_errors=[
                '1_2_yosys.log:10: Warning: ABC: execution of command "/tmp/yosys-abc-left/abc.script" failed: return code 134.'
            ],
            right_errors=[
                '1_2_yosys.log:11: Warning: ABC: execution of command "/tmp/yosys-abc-right/abc.script" failed: return code 134.'
            ],
        )
        legacy_data.pop("log_error_comparison")
        legacy_data.pop("shared_error_like")
        legacy.write_text(json.dumps(legacy_data))
        legacy_matrix = build_matrix([f"legacy={legacy}"])
        if (
            legacy_matrix.shared_error_like != 1
            or legacy_matrix.shared_error_count != 1
            or legacy_matrix.unshared_error_count != 0
        ):
            raise AssertionError(f"legacy A/B matrix should normalize shared errors: {legacy_matrix}")

        auto_case = root / "orfs_tcl_vs_python_auto_case"
        auto_case.mkdir()
        auto_summary = auto_case / "ab_summary.json"
        auto_summary.write_text(json.dumps(summary(final_artifacts_match=True, final_present=True)))
        unrelated = root / "orfs_py_yosys_ab_not_tcl_python"
        unrelated.mkdir()
        (unrelated / "ab_summary.json").write_text(json.dumps(summary()))
        discovered = discover_summary_specs(root)
        if discovered != [str(auto_summary)]:
            raise AssertionError(f"unexpected auto-discovered A/B summaries: {discovered}")
        auto_specs = _merge_specs([f"auto_named={auto_summary}"], discovered)
        auto_matrix = build_matrix(auto_specs)
        if auto_matrix.total != 1 or auto_matrix.rows[0].name != "auto_named":
            raise AssertionError(f"auto-discovery should deduplicate and preserve explicit names: {auto_matrix}")


def _check_tcl_python_ab_run_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "tcl_python_ab_run.py"
    _require_text(tool, "run_stages(tcl_config")
    _require_text(tool, "run_stages(py_config")
    _require_text(tool, '"ORFS_SCRIPT_MODE": "tcl"')
    _require_text(tool, '"ORFS_SCRIPT_MODE": "python"')
    _require_text(tool, "build_summary_from_work_home")
    _require_text(tool, "--experimental-direct-synth")
    _require_text(tool, "--summary-json-out")
    _require_text(tool, "ab_summary.json")
    _require_text(tool, "--fail-on-unshared-errors")
    _require_text(tool, "--fail-on-diff")
    _require_text(tool, "--fail-on-results-diff")
    _require_text(tool, "--fail-on-reports-diff")
    _require_text(tool, "--fail-on-final-artifacts-diff")
    _require_text(tool, "summary.results_match")
    _require_text(tool, "summary.reports_match")
    _require_text(tool, "summary.final_artifacts_match")
    _require_text(tool, "summary.log_error_comparison.left_only")
    _require_text(tool, "summary.log_error_comparison.right_only")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")


def _check_materialize_python_compat_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "materialize_python_compat.py"
    _require_text(tool, "missing OpenROAD Python companions need direct ports")
    _require_text(tool, "preserved {openroad_skipped} existing companions")
    _require_text(tool, "missing_openroad.append(py_file)")
    _require_text(tool, "--overwrite-yosys")
    _require_text(tool, "direct_stage_for_script")
    _require_text(tool, "DIRECT_STAGE = {direct_stage!r}")
    _require_text(tool, "run_yosys_stage_entry")
    _require_text(tool, "TCL_FALLBACK_SCRIPT")
    _require_text(tool, "def _yosys_template")
    _forbid_text(tool, "--compat-openroad")
    _forbid_text(tool, "OPENROAD_COMPAT_TEMPLATE")
    _forbid_text(tool, "tcl.with_suffix(\".py\").write_text(OPENROAD")


def _check_platform_wrappers() -> None:
    missing = [
        str(path.with_suffix(".py"))
        for path in platform_tcl_files()
        if not path.with_suffix(".py").exists()
    ]
    if missing:
        raise AssertionError("missing platform Python companions:\n" + "\n".join(missing))
    missing_scripts = [
        str(path.with_suffix(".py"))
        for path in sorted((FLOW / "scripts").glob("*.tcl"))
        if not path.with_suffix(".py").exists()
    ]
    inventory_missing_scripts = [str(path) for path in missing_flow_script_companions()]
    missing_scripts = sorted(set(missing_scripts + inventory_missing_scripts))
    if missing_scripts:
        raise AssertionError("missing flow/scripts Python companions:\n" + "\n".join(missing_scripts))
    wrapper_only_scripts = [str(path) for path in wrapper_only_flow_script_companions()]
    if wrapper_only_scripts:
        raise AssertionError("flow/scripts Python companions should dispatch Python stages, not Tcl wrappers:\n" + "\n".join(wrapper_only_scripts))
    tcl_bridge_scripts = [str(path) for path in tcl_bridge_flow_script_companions()]
    if tcl_bridge_scripts:
        raise AssertionError("flow/scripts Python companions should not contain Tcl bridge calls:\n" + "\n".join(tcl_bridge_scripts))
    missing_design_wrappers = [
        str(path.with_suffix(".py"))
        for path in sorted((FLOW / "designs").rglob("*.tcl"))
        if not path.with_suffix(".py").exists()
    ]
    if missing_design_wrappers:
        raise AssertionError("missing design Python companions:\n" + "\n".join(missing_design_wrappers))

    all_missing = [str(path) for path in missing_platform_design_companions()]
    if all_missing:
        raise AssertionError("missing platform/design Python companions:\n" + "\n".join(all_missing))
    wrapper_only = [str(path) for path in wrapper_only_platform_design_companions()]
    if wrapper_only:
        raise AssertionError("platform/design Python companions should be direct, not Tcl wrappers:\n" + "\n".join(wrapper_only))
    tcl_bridge_companions = [str(path) for path in tcl_bridge_platform_design_companions()]
    if tcl_bridge_companions:
        raise AssertionError("platform/design Python companions should not contain Tcl bridge calls:\n" + "\n".join(tcl_bridge_companions))


def _check_config_load() -> None:
    config_source = PYTHON_DIR / "orfs" / "config.py"
    _forbid_text(config_source, "shell=True")
    _require_text(config_source, "def _run_make_shell")
    _require_text(config_source, 'subprocess.check_output([shell, "-c"')

    config = load_flow_config("designs/nangate45/gcd/config.mk")
    expected = {
        "DESIGN_NAME": "gcd",
        "PLATFORM": "nangate45",
        "ORFS_SDC_MODE": "auto",
        "ORFS_YOSYS_MODE": "subprocess",
        "ORFS_SCRIPT_MODE": "auto",
    }
    for key, value in expected.items():
        actual = config.get(key)
        if actual != value:
            raise AssertionError(f"{key}: expected {value!r}, got {actual!r}")
    if config.get("STREAM_SYSTEM_EXT") != "gds":
        raise AssertionError(f"bad stream extension default: {config.get('STREAM_SYSTEM_EXT')}")
    if not config.get("GDS_FINAL_FILE").endswith("results/nangate45/gcd/base/6_final.gds"):
        raise AssertionError(f"bad GDS_FINAL_FILE: {config.get('GDS_FINAL_FILE')}")
    if not config.get("RULES_JSON").endswith("designs/nangate45/gcd/rules-base.json"):
        raise AssertionError(f"bad RULES_JSON: {config.get('RULES_JSON')}")
    if config.get("ADDER_MAP_FILE") != "":
        raise AssertionError("empty Make assignments must block later ?= defaults")

    asap7 = load_flow_config("designs/asap7/gcd/config.mk")
    asap7_libs = asap7.words("LIB_FILES")
    if len(asap7_libs) < 5:
        raise AssertionError(f"ASAP7 dynamic LIB_FILES did not expand: {asap7.get('LIB_FILES')!r}")
    if not all("RVT_FF_nldm" in path for path in asap7_libs):
        raise AssertionError(f"unexpected ASAP7 liberty selection: {asap7_libs}")

    ihp_aes = load_flow_config("designs/ihp-sg13g2/aes/config.mk")
    if ihp_aes.get("ABC_CLOCK_PERIOD_IN_PS") != "4500":
        raise AssertionError(f"IHP AES shell clock extraction failed: {ihp_aes.get('ABC_CLOCK_PERIOD_IN_PS')!r}")
    ihp_gcd = load_flow_config("designs/ihp-sg13g2/gcd/config.mk")
    if ihp_gcd.get("ABC_CLOCK_PERIOD_IN_PS") != "2800":
        raise AssertionError(f"IHP gcd DESIGN_NICKNAME/default clock extraction failed: {ihp_gcd.get('ABC_CLOCK_PERIOD_IN_PS')!r}")


def _check_all_config_load() -> None:
    failed = []
    for config_mk in sorted(FLOW.rglob("config.mk")):
        try:
            module = _load_module(config_mk.parent / "config.py", _module_name_for(config_mk))
            config = module.load()
            if config_mk.is_relative_to(FLOW / "designs") and not config.get("PLATFORM"):
                failed.append(f"{config_mk}: empty PLATFORM")
        except Exception as exc:
            failed.append(f"{config_mk}: {type(exc).__name__}: {exc}")
    if failed:
        raise AssertionError("config wrapper load failures:\n" + "\n".join(failed))


def _check_referenced_tcl_wrappers() -> None:
    missing = [str(path) for path in missing_openroad_tcl_wrappers()]
    if missing:
        raise AssertionError("missing Python companions for referenced Tcl files:\n" + "\n".join(missing))


def _check_yosys_tcl_wrappers() -> None:
    refs = referenced_yosys_tcl_files()
    if not refs:
        raise AssertionError("no Yosys Tcl references were discovered")
    missing = [str(path) for path in missing_yosys_tcl_wrappers()]
    if missing:
        raise AssertionError("missing Python companions for Yosys Tcl files:\n" + "\n".join(missing))
    non_direct = [str(path) for path in non_direct_yosys_tcl_wrappers()]
    if non_direct:
        raise AssertionError("Yosys Python companions should be direct-stage entries:\n" + "\n".join(non_direct))
    direct = yosys_direct_stage_companions()
    if len(direct) != len(refs):
        raise AssertionError(f"expected {len(refs)} Yosys direct-stage companions, found {len(direct)}")
    expected = {
        FLOW / "scripts" / "synth_canonicalize.tcl",
        FLOW / "scripts" / "synth.tcl",
        FLOW / "scripts" / "synth_preamble.tcl",
        FLOW / "scripts" / "synth_stdcells.tcl",
    }
    absent = [str(path) for path in expected if path.resolve() not in refs]
    if absent:
        raise AssertionError("missing expected Yosys Tcl references:\n" + "\n".join(absent))


def _check_pyosys_runner_wiring() -> None:
    runner = PYTHON_DIR / "orfs" / "pyosys_script_runner.py"
    direct_runner = PYTHON_DIR / "orfs" / "pyosys_direct_runner.py"
    direct = PYTHON_DIR / "orfs" / "yosys_direct.py"
    direct_policy = PYTHON_DIR / "orfs" / "yosys" / "direct_policy.py"
    direct_synth = PYTHON_DIR / "orfs" / "yosys" / "direct_synth.py"
    direct_common = PYTHON_DIR / "orfs" / "yosys" / "direct_common.py"
    direct_runtime = PYTHON_DIR / "orfs" / "yosys" / "direct_runtime.py"
    helpers = PYTHON_DIR / "orfs" / "yosys_helpers.py"
    _require_text(runner, "from pyosys import libyosys as ys")
    _require_text(runner, 'ys.run_pass(command, design)')
    _require_text(runner, "def _script_or_sources_import_yosys")
    _require_text(runner, "def _direct_source_files")
    _require_text(runner, "yosys -import")
    _require_text(runner, "if not _script_or_sources_import_yosys(script)")
    _require_text(runner, "$::env(SCRIPTS_DIR)")
    _require_text(runner, "source {_tcl_brace(script)}")
    _require_text(runner, "NamedTemporaryFile")
    _require_text(direct_runner, "from orfs.yosys_direct import run_stage")
    _require_text(direct_runner, "direct_stage_names()")
    _require_text(helpers, "run_yosys_python_entry")
    _require_text(helpers, "run_yosys_stage_entry")
    _require_text(helpers, "direct_stage: str | None = None")
    _require_text(helpers, "direct_stage=direct_stage")
    _require_text(direct, "DIRECT_STAGE_BY_SCRIPT")
    _require_text(direct, "direct_python_hook_for_script")
    _require_text(direct, "from .yosys.direct_runtime import")
    _require_text(direct, "from .yosys.direct_synth import SynthOptions")
    _require_text(direct, "class DirectYosys(DirectYosysRuntime)")
    _require_text(direct_common, "class YosysDirectUnavailable")
    _require_text(direct_policy, "DIRECT_STAGE_BY_SCRIPT")
    _require_text(direct_policy, "def direct_stage_names")
    _require_text(direct_policy, '"yosys_load.tcl": "yosys_load"')
    _require_text(direct_policy, '"yosys_keep.tcl": "yosys_keep"')
    _require_text(direct_policy, '"synth_canonicalize.tcl": "canonicalize"')
    _require_text(direct_policy, '"synth_stdcells.tcl": "synth_stdcells"')
    _require_text(direct_policy, '"synth_wrap_operators.tcl": "synth_wrap_operators"')
    _require_text(direct_policy, '"synth.tcl": "synth"')
    _require_text(direct_policy, "asap7_cva6_canonicalize")
    _require_text(direct_policy, "def direct_unavailable_reason")
    _require_text(direct_synth, "class SynthOptions")
    _require_text(direct_synth, "def from_args")
    _require_text(direct_runtime, "class DirectYosysRuntime")
    _require_text(direct_runtime, "def run_raw")
    _require_text(direct_runtime, "def _log_direct_note")
    _require_text(direct_runtime, "ORFS_YOSYS_DIRECT_VECTOR_CALL")
    _require_text(direct_runtime, "def env_bool")
    _require_text(direct_policy, '"util.tcl": "util"')
    _require_text(direct_policy, '"synth_preamble.tcl": "synth_preamble"')
    _require_text(direct, "def run_util")
    _require_text(direct, "def run_synth_preamble")
    _require_text(direct_runtime, "def words")
    _require_text(direct, "def run_yosys_load")
    _require_text(direct, "def run_yosys_keep")
    _require_text(direct, "def run_asap7_cva6_canonicalize")
    _require_text(direct, "def run_synth_stdcells")
    _require_text(direct, "def run_synth_wrap_operators")
    _require_text(direct, "def _run_canonicalize_hook")
    _require_text(direct, "def _run_synth_range")
    _require_text(direct, "def _wrap_operators")
    _require_text(direct, "ORFS_YOSYS_DIRECT_DIAGNOSTIC")
    _require_text(direct, "def _log_cell_type_order")
    _require_text(direct, "ORFS_YOSYS_DEBUG_RTLIL_TRACE")
    _require_text(direct, "yosys_trace_")
    _require_text(direct, '"abc_new"')
    _require_text(direct, 'self.run("check", "-assert")')
    _require_text(direct, 'delete", "t:$print"')
    _require_text(direct, "does not expose that Tcl result channel")
    stage_entries = {
        "yosys.py": "synth",
        "yosys_keep.py": "yosys_keep",
        "yosys_load.py": "yosys_load",
        "synth.py": "synth",
        "synth_canonicalize.py": "canonicalize",
        "synth_preamble.py": "synth_preamble",
        "synth_stdcells.py": "synth_stdcells",
        "synth_wrap_operators.py": "synth_wrap_operators",
        "util.py": "util",
    }
    for filename, stage in stage_entries.items():
        entry = FLOW / "scripts" / filename
        _require_text(entry, f'DIRECT_STAGE = "{stage}"')
        _require_text(entry, "run_yosys_stage_entry")
        _require_text(entry, "TCL_FALLBACK_SCRIPT")
        _forbid_text(entry, "TCL_FILE =")
    _require_text(direct, '".select.tmp"')
    _forbid_text(direct, 'self.run("synth"')
    _forbid_text(direct, "ORFS_YOSYS_DIRECT_EXPERIMENT_RENAME_FINE_REPLAY")
    _forbid_text(direct, "ORFS_YOSYS_DIRECT_ORDERED_FINE")
    _forbid_text(direct, "ORFS_YOSYS_DIRECT_NO_TEE")
    _require_text(helpers, '"orfs.pyosys_script_runner"')
    _require_text(helpers, '"orfs.pyosys_direct_runner"')
    _require_text(helpers, "ORFS_YOSYS_DIRECT_MODE")

    config = load_flow_config("designs/nangate45/gcd/config.mk")
    pythonpath = _pyosys_pythonpath(config, config.export_env())
    local_pyosys = REPO / "tools" / "yosys" / "pyosys"
    if local_pyosys.exists() and str(REPO / "tools" / "yosys") not in pythonpath.split(":"):
        raise AssertionError(f"local pyosys exists but is absent from PYTHONPATH: {pythonpath}")

    slang = _resolve_slang_plugin(config, config.export_env())
    local_slang = REPO / "tools" / "install" / "yosys" / "share" / "yosys" / "plugins" / "slang.so"
    if local_slang.exists() and slang != local_slang.resolve():
        raise AssertionError(f"local slang plugin exists but resolver returned {slang}")


def _check_pyosys_import_source_detection() -> None:
    from orfs.pyosys_script_runner import _direct_source_files, _script_or_sources_import_yosys

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        scripts_dir = root / "scripts"
        scripts_dir.mkdir()
        preamble = scripts_dir / "synth_preamble.tcl"
        preamble.write_text("yosys -import\n")
        top = root / "synth_canonicalize.tcl"
        top.write_text("source $::env(SCRIPTS_DIR)/synth_preamble.tcl\nhierarchy -check\n")
        helper = root / "synth_stdcells.tcl"
        helper.write_text("read_liberty -lib $::env(LIB_FILES)\n")

        old_scripts_dir = os.environ.get("SCRIPTS_DIR")
        os.environ["SCRIPTS_DIR"] = str(scripts_dir)
        try:
            sources = _direct_source_files(top, top.read_text())
            if sources != [preamble]:
                raise AssertionError(f"unexpected source detection: {sources}")
            if not _script_or_sources_import_yosys(top):
                raise AssertionError("failed to detect yosys -import through $::env(SCRIPTS_DIR) source")
            if _script_or_sources_import_yosys(helper):
                raise AssertionError("standalone helper without yosys -import should request wrapper import")
        finally:
            if old_scripts_dir is None:
                os.environ.pop("SCRIPTS_DIR", None)
            else:
                os.environ["SCRIPTS_DIR"] = old_scripts_dir


def _check_direct_pyosys_runtime() -> None:
    expected_supported = {
        "-top",
        "-auto-top",
        "-flatten",
        "-hieropt",
        "-encfile",
        "-lut",
        "-nofsm",
        "-noabc",
        "-booth",
        "-noalumacc",
        "-nordff",
        "-noshare",
        "-abc9",
        "-flowmap",
        "-no-rw-check",
        "-extra-map",
        "-relativeshare",
    }
    if set(EXPANDED_SYNTH_SUPPORTED_OPTIONS) != expected_supported:
        raise AssertionError(f"direct synth capability list drifted: {EXPANDED_SYNTH_SUPPORTED_OPTIONS}")
    if EXPANDED_SYNTH_INTENTIONALLY_UNSUPPORTED_OPTIONS != ("-run",):
        raise AssertionError(
            "direct synth unsupported-option list should document that -run is handled by ORFS stage orchestration"
        )

    opts = SynthOptions.from_args(
        [
            "-top",
            "gcd",
            "-flatten",
            "-noabc",
            "-extra-map",
            "foo.v",
            "-hieropt",
            "-relativeshare",
            "-nordff",
            "-no-rw-check",
        ]
    )
    if not opts.flatten or not opts.noabc or not opts.hieropt or not opts.relative_share:
        raise AssertionError(f"bad SynthOptions boolean parsing: {opts}")
    if opts.top != "gcd" or opts.extra_maps != ["foo.v"] or opts.memory_args != ["-nordff", "-no-rw-check"]:
        raise AssertionError(f"bad SynthOptions value parsing: {opts}")

    for args, needle in (
        (["-abc9"], "-abc9"),
        (["-flowmap"], "-flowmap"),
        (["-extra-map"], "-extra-map"),
        (["-unknown"], "-unknown"),
    ):
        try:
            SynthOptions.from_args(args)
        except YosysDirectUnavailable as exc:
            if needle not in str(exc):
                raise AssertionError(f"unexpected direct synth parse error for {args}: {exc}") from exc
        else:
            raise AssertionError(f"expected direct synth parse error for {args}")

    old_env = os.environ.copy()
    try:
        os.environ.pop("ORFS_YOSYS_DIRECT_VECTOR_CALL", None)
        os.environ["ORFS_SMOKE_WORDS"] = 'alpha "beta gamma"'
        os.environ["ORFS_SMOKE_PAIRS"] = "k1 v1 k2 v2"
        os.environ["ORFS_SMOKE_FALSE_ZERO"] = "0"
        os.environ["ORFS_SMOKE_FALSE_WORD"] = "false"
        os.environ["ORFS_SMOKE_FALSE_NO"] = "no"
        os.environ["ORFS_SMOKE_FALSE_OFF"] = "off"
        os.environ["ORFS_SMOKE_TRUE"] = "yes"

        if words("ORFS_SMOKE_WORDS") != ["alpha", "beta gamma"]:
            raise AssertionError("direct runtime words() did not honor shell quoting")
        if pairs("ORFS_SMOKE_PAIRS") != [("k1", "v1"), ("k2", "v2")]:
            raise AssertionError("direct runtime pairs() did not build key/value pairs")
        if (
            env_bool("ORFS_SMOKE_FALSE_ZERO")
            or env_bool("ORFS_SMOKE_FALSE_WORD")
            or env_bool("ORFS_SMOKE_FALSE_NO")
            or env_bool("ORFS_SMOKE_FALSE_OFF")
        ):
            raise AssertionError("direct runtime env_bool() accepted false values")
        if not env_bool("ORFS_SMOKE_TRUE"):
            raise AssertionError("direct runtime env_bool() rejected a true value")
        if _token("a b") != '"a b"' or _token("") != '""':
            raise AssertionError("direct runtime token quoting changed")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ys = _FakeYosysRuntime()
            design = _FakeYosysDesign()
            direct = DirectYosys(ys, design, tmp_path / "direct-techmap.log")
            if direct._techmap_cmd() != ["techmap"]:
                raise AssertionError(f"stable techmap should be default-off: {direct._techmap_cmd()}")
            os.environ["ORFS_YOSYS_DIRECT_STABLE_TECHMAP_ORDER"] = "1"
            if direct._techmap_cmd(relative_share=True) != ["techmap", "-relativeshare", "-stable_cell_order"]:
                raise AssertionError(f"bad stable techmap command: {direct._techmap_cmd(relative_share=True)}")
            os.environ["ORFS_YOSYS_DIRECT_STABLE_TECHMAP_SCOPE"] = "second_fine_replay_techmap"
            if direct._techmap_cmd(label="latch_map") != ["techmap"]:
                raise AssertionError("stable techmap scope should skip nonmatching labels")
            if direct._techmap_cmd(label="second_fine_replay_techmap") != ["techmap", "-stable_cell_order"]:
                raise AssertionError("stable techmap scope should enable matching labels")
            os.environ.pop("ORFS_YOSYS_DIRECT_STABLE_TECHMAP_ORDER", None)
            os.environ.pop("ORFS_YOSYS_DIRECT_STABLE_TECHMAP_SCOPE", None)

            runner = DirectYosysRuntime(ys, design, tmp_path / "direct.log")
            runner.run("select", "a b")
            if len(ys.run_pass_calls) != 1:
                raise AssertionError("direct runtime tee path did not call ys.run_pass exactly once")
            command, seen_design = ys.run_pass_calls[0]
            if seen_design is not design or "tee -a" not in command or '"a b"' not in command:
                raise AssertionError(f"bad direct runtime tee command: {command}")
            if "[orfs-direct-pyosys] select \"a b\"" not in runner.log_path.read_text():
                raise AssertionError("direct runtime did not append command to its log")

            os.environ["ORFS_YOSYS_DIRECT_VECTOR_CALL"] = "1"
            runner.run_raw(["check", "-assert"])
            if ys.pass_calls != [(design, ["check", "-assert"])]:
                raise AssertionError(f"direct runtime vector-call path did not call Pass.call: {ys.pass_calls}")
            os.environ.pop("ORFS_YOSYS_DIRECT_VECTOR_CALL", None)

            os.environ["RESULTS_DIR"] = str(tmp_path)
            os.environ["REPORTS_DIR"] = str(tmp_path)
            os.environ["LIB_FILES"] = ""
            yosys_keep = DirectYosys(ys, design, tmp_path / "yosys_keep.log")
            before = len(ys.run_pass_calls)
            try:
                yosys_keep.run_yosys_keep()
            except YosysDirectUnavailable as exc:
                if "LIB_FILES is empty" not in str(exc):
                    raise AssertionError(f"empty LIB_FILES direct path produced unclear error: {exc}") from exc
            else:
                raise AssertionError("direct yosys_keep should reject empty LIB_FILES before read_liberty")
            commands = [command for command, _ in ys.run_pass_calls[before:]]
            if commands:
                raise AssertionError(f"direct yosys_keep should fail before issuing Yosys commands: {commands}")

            os.environ["LIB_FILES"] = str(tmp_path / "fake.lib")
            yosys_keep.run_yosys_keep()
            commands = [command for command, _ in ys.run_pass_calls[before:]]
            joined = "\n".join(commands)
            required = ("read_liberty", "read_verilog", "1_synth.v", "keep.txt", "ls A:keep_hierarchy=1")
            missing = [needle for needle in required if needle not in joined]
            if missing:
                raise AssertionError(f"direct yosys_keep did not issue expected commands {missing}: {joined}")

            cva6_hook = DirectYosys(ys, design, tmp_path / "cva6_hook.log")
            before = len(ys.run_pass_calls)
            cva6_hook.run_asap7_cva6_canonicalize()
            hook_commands = [command for command, _ in ys.run_pass_calls[before:]]
            if len(hook_commands) != 1 or "delete cva6/o:rvfi_probes_o*" not in hook_commands[0]:
                raise AssertionError(f"direct cva6 canonicalize hook issued unexpected commands: {hook_commands}")
            bad_hook = tmp_path / "bad_hook.py"
            bad_hook.write_text("run_pyosys = 'not callable'\n")
            try:
                cva6_hook._run_python_pyosys_hook(bad_hook)
            except YosysDirectUnavailable as exc:
                if "callable" not in str(exc):
                    raise AssertionError(f"non-callable direct hook produced unclear error: {exc}") from exc
            else:
                raise AssertionError("non-callable direct hook should fail before execution")
            bad_hook.write_text("async def run_pyosys(runner):\n    runner.run('select', '-clear')\n")
            try:
                cva6_hook._run_python_pyosys_hook(bad_hook)
            except YosysDirectUnavailable as exc:
                if "synchronous" not in str(exc):
                    raise AssertionError(f"async direct hook produced unclear error: {exc}") from exc
            else:
                raise AssertionError("async direct hook should fail before execution")

            stdcells_before = len(ys.run_pass_calls)
            run_stage("synth_stdcells", ys, design, tmp_path / "synth_stdcells.log")
            stdcells_commands = [command for command, _ in ys.run_pass_calls[stdcells_before:]]
            stdcells_joined = "\n".join(stdcells_commands)
            if stdcells_joined.count("read_liberty") != 2 or "-ignore_miss_func" not in stdcells_joined:
                raise AssertionError(f"direct synth_stdcells did not mirror standard-cell loading: {stdcells_joined}")

            wrap_before = len(ys.run_pass_calls)
            run_stage("synth_wrap_operators", ys, design, tmp_path / "synth_wrap_operators.log")
            wrap_commands = [command for command, _ in ys.run_pass_calls[wrap_before:]]
            wrap_joined = "\n".join(wrap_commands)
            wrap_required = ("-dont_map $alu", "-dont_map $macc", "wrapcell", "abc9_box", "han-carlson.v")
            wrap_missing = [needle for needle in wrap_required if needle not in wrap_joined]
            if wrap_missing:
                raise AssertionError(f"direct synth_wrap_operators missing commands {wrap_missing}: {wrap_joined}")

            failing = DirectYosysRuntime(_FailingYosysRuntime(), design, tmp_path / "fail.log")
            if failing.try_run("bad_pass"):
                raise AssertionError("direct runtime try_run should report failed command")
            if "ignored failed command" not in failing.log_path.read_text():
                raise AssertionError("direct runtime try_run did not log ignored failure")
    finally:
        os.environ.clear()
        os.environ.update(old_env)


class _FakeYosysRuntime:
    def __init__(self) -> None:
        self.run_pass_calls = []
        self.pass_calls = []
        self.Pass = types.SimpleNamespace(call=self._pass_call)

    def run_pass(self, command, design) -> None:
        self.run_pass_calls.append((command, design))

    def _pass_call(self, design, args) -> None:
        self.pass_calls.append((design, list(args)))


class _FakeYosysDesign:
    def __init__(self) -> None:
        self.scratchpad = {}

    def scratchpad_unset(self, key: str) -> None:
        self.scratchpad.pop(key, None)

    def scratchpad_get_string(self, key: str) -> str:
        return self.scratchpad.get(key, "")


class _FailingYosysRuntime:
    def __init__(self) -> None:
        self.Pass = types.SimpleNamespace(call=self._pass_call)

    def run_pass(self, command, design) -> None:
        raise RuntimeError(command)

    def _pass_call(self, design, args) -> None:
        raise RuntimeError(args)


def _check_direct_pyosys_policy() -> None:
    yosys_load = FLOW / "scripts" / "yosys_load.tcl"
    yosys_keep = FLOW / "scripts" / "yosys_keep.tcl"
    cva6_hook = FLOW / "designs" / "asap7" / "cva6" / "canonicalize.tcl"
    canonicalize = FLOW / "scripts" / "synth_canonicalize.tcl"
    synth_stdcells = FLOW / "scripts" / "synth_stdcells.tcl"
    synth_wrap_operators = FLOW / "scripts" / "synth_wrap_operators.tcl"
    synth = FLOW / "scripts" / "synth.tcl"
    util = FLOW / "scripts" / "util.tcl"
    synth_preamble = FLOW / "scripts" / "synth_preamble.tcl"
    if direct_stage_for_script(yosys_load) != "yosys_load":
        raise AssertionError("yosys_load.tcl should map to direct yosys_load")
    if direct_stage_for_script(yosys_load.with_suffix(".py")) != "yosys_load":
        raise AssertionError("yosys_load.py should map to direct yosys_load")
    if direct_stage_for_script(yosys_keep) != "yosys_keep":
        raise AssertionError("yosys_keep.tcl should map to direct yosys_keep")
    if direct_stage_for_script(yosys_keep.with_suffix(".py")) != "yosys_keep":
        raise AssertionError("yosys_keep.py should map to direct yosys_keep")
    if direct_stage_for_script(cva6_hook) != "asap7_cva6_canonicalize":
        raise AssertionError("asap7/cva6 canonicalize.tcl should map to direct cva6 hook")
    cva6_py = cva6_hook.with_suffix(".py")
    cva6_py_text = cva6_py.read_text()
    if "run_yosys_direct_stage" not in cva6_py_text or "run_yosys_script" in cva6_py_text or ".tcl" in cva6_py_text:
        raise AssertionError("asap7/cva6 canonicalize.py should call the direct pyosys hook without sourcing Tcl")
    if direct_stage_for_script(canonicalize) != "canonicalize":
        raise AssertionError("synth_canonicalize.tcl should map to direct canonicalize")
    if direct_stage_for_script(canonicalize.with_suffix(".py")) != "canonicalize":
        raise AssertionError("synth_canonicalize.py should map to direct canonicalize")
    if direct_stage_for_script(synth_stdcells) != "synth_stdcells":
        raise AssertionError("synth_stdcells.tcl should map to direct synth_stdcells")
    if direct_stage_for_script(synth_wrap_operators) != "synth_wrap_operators":
        raise AssertionError("synth_wrap_operators.tcl should map to direct synth_wrap_operators")
    if direct_stage_for_script(synth) != "synth":
        raise AssertionError("synth.tcl should map to direct synth")
    if direct_stage_for_script(synth.with_suffix(".py")) != "synth":
        raise AssertionError("synth.py should map to direct synth")
    if direct_stage_for_script(util) != "util":
        raise AssertionError("util.tcl should map to direct util helper stage")
    if direct_stage_for_script(util.with_suffix(".py")) != "util":
        raise AssertionError("util.py should map to direct util helper stage")
    if direct_stage_for_script(synth_preamble) != "synth_preamble":
        raise AssertionError("synth_preamble.tcl should map to direct synth_preamble helper stage")
    if direct_stage_for_script(synth_preamble.with_suffix(".py")) != "synth_preamble":
        raise AssertionError("synth_preamble.py should map to direct synth_preamble helper stage")
    from orfs.yosys.direct_policy import direct_python_hook_for_script, direct_stage_names

    expected_stages = {
        "asap7_cva6_canonicalize",
        "canonicalize",
        "synth",
        "synth_preamble",
        "synth_stdcells",
        "synth_wrap_operators",
        "util",
        "yosys_keep",
        "yosys_load",
    }
    stage_names = set(direct_stage_names())
    if not expected_stages.issubset(stage_names):
        raise AssertionError(f"direct pyosys CLI stage choices are missing {expected_stages - stage_names}")
    if direct_python_hook_for_script(cva6_hook) != cva6_py:
        raise AssertionError("asap7/cva6 canonicalize.tcl should expose a same-path run_pyosys Python hook")
    with tempfile.TemporaryDirectory() as tmp:
        hook_tcl = Path(tmp) / "hook.tcl"
        hook_tcl.write_text("# placeholder Tcl hook\n")
        fake_hook = hook_tcl.with_suffix(".py")
        fake_hook.write_text(
            "# def run_pyosys(runner): this is only a comment\n"
            "DOC = 'def run_pyosys(runner): this is only a string'\n"
        )
        if direct_python_hook_for_script(hook_tcl) is not None:
            raise AssertionError("direct Python hook detection should ignore comments and strings")
        fake_hook.write_text("async def run_pyosys(runner):\n    runner.run('select', '-clear')\n")
        if direct_python_hook_for_script(hook_tcl) is not None:
            raise AssertionError("direct Python hook detection should reject async run_pyosys hooks")
        fake_hook.write_text("def run_pyosys(runner):\n    runner.run('select', '-clear')\n")
        if direct_python_hook_for_script(hook_tcl) != fake_hook:
            raise AssertionError("direct Python hook detection should accept a real top-level run_pyosys function")

    config = load_flow_config("designs/nangate45/gcd/config.mk")
    if config.get("ORFS_YOSYS_DIRECT_MODE") != "auto":
        raise AssertionError(f"bad default ORFS_YOSYS_DIRECT_MODE: {config.get('ORFS_YOSYS_DIRECT_MODE')}")
    if direct_unavailable_reason(config, "yosys_load"):
        raise AssertionError("nangate45/gcd yosys_load should be direct-pyosys eligible")
    if direct_unavailable_reason(config, "yosys_keep"):
        raise AssertionError("nangate45/gcd yosys_keep should be direct-pyosys eligible")
    if direct_unavailable_reason(config, "canonicalize"):
        raise AssertionError("nangate45/gcd canonicalize should be direct-pyosys eligible")
    if direct_unavailable_reason(config, "synth_stdcells"):
        raise AssertionError("nangate45/gcd synth_stdcells should be direct-pyosys eligible")
    if direct_unavailable_reason(config, "util"):
        raise AssertionError("nangate45/gcd util helper should be direct-pyosys eligible")
    if direct_unavailable_reason(config, "synth_preamble"):
        raise AssertionError("nangate45/gcd synth_preamble helper should be direct-pyosys eligible")
    if direct_unavailable_reason(config, "synth_wrap_operators"):
        raise AssertionError("nangate45/gcd synth_wrap_operators should be direct-pyosys eligible")
    cva6 = load_flow_config("designs/asap7/cva6/config.mk")
    if direct_unavailable_reason(cva6, "canonicalize"):
        raise AssertionError("asap7/cva6 canonicalize should be direct-pyosys eligible through its direct hook")
    explicit_hook = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={"SYNTH_CANONICALIZE_PY": str(cva6_py)},
    )
    if direct_unavailable_reason(explicit_hook, "canonicalize"):
        raise AssertionError("SYNTH_CANONICALIZE_PY with run_pyosys should be direct-pyosys eligible")
    bad_explicit_hook = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={"SYNTH_CANONICALIZE_PY": str(synth.with_suffix(".py"))},
    )
    bad_reason = direct_unavailable_reason(bad_explicit_hook, "canonicalize")
    if "run_pyosys" not in bad_reason:
        raise AssertionError(f"SYNTH_CANONICALIZE_PY without run_pyosys should be rejected clearly, got {bad_reason!r}")
    reason = direct_unavailable_reason(config, "synth")
    if "experimental" not in reason:
        raise AssertionError(f"nangate45/gcd normal synth should require the experimental direct-synth switch, got {reason!r}")

    enabled = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={"ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1"},
    )
    if direct_unavailable_reason(enabled, "synth"):
        raise AssertionError("nangate45/gcd normal synth should be direct-pyosys eligible when explicitly enabled")

    unsupported_expanded_args = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={
            "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1",
            "SYNTH_ARGS": "-abc9",
        },
    )
    reason = direct_unavailable_reason(unsupported_expanded_args, "synth")
    if "expanded synth args unsupported" not in reason or "-abc9" not in reason:
        raise AssertionError(f"expanded direct synth should preflight unsupported args, got {reason!r}")

    invalid_lut_args = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={
            "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1",
            "SYNTH_ARGS": "-lut not_an_int",
        },
    )
    reason = direct_unavailable_reason(invalid_lut_args, "synth")
    if "invalid integer value for -lut" not in reason:
        raise AssertionError(f"expanded direct synth should reject invalid -lut cleanly, got {reason!r}")

    native_diagnostic_args = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={
            "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1",
            "ORFS_YOSYS_DIRECT_SYNTH_STRATEGY": "native",
            "SYNTH_ARGS": "-abc9",
        },
    )
    if direct_unavailable_reason(native_diagnostic_args, "synth"):
        raise AssertionError("native diagnostic direct synth should leave uncommon synth args to the native Yosys pass")

    for key, value in {
        "SYNTH_CHECKPOINT": "$(RESULTS_DIR)/1_1_yosys_canonicalize.rtlil",
        "SYNTH_GUT": "1",
        "SYNTH_KEEP_MODULES": "GcdUnitDpathRTL_0x4d0fc71ead8d3d9e",
        "SYNTH_MOCK_LARGE_MEMORIES": "1",
        "SYNTH_RETIME_MODULES": "gcd",
    }.items():
        config_with_branch = load_flow_config(
            "designs/nangate45/gcd/config.mk",
            overrides={"ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1", key: value},
        )
        if direct_unavailable_reason(config_with_branch, "synth"):
            raise AssertionError(f"{key} should be covered by direct-pyosys synth policy")

    basic_hierarchical = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={
            "SYNTH_HIERARCHICAL": "1",
            "SYNTH_MINIMUM_KEEP_SIZE": "",
            "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1",
        },
    )
    if direct_unavailable_reason(basic_hierarchical, "synth"):
        raise AssertionError("basic SYNTH_HIERARCHICAL should be covered by direct-pyosys synth policy")

    for key in ("SYNTH_WRAPPED_OPERATORS", "SWAP_ARITH_OPERATORS"):
        wrapped = load_flow_config(
            "designs/nangate45/gcd/config.mk",
            overrides={key: "1", "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1"},
        )
        if direct_unavailable_reason(wrapped, "synth"):
            raise AssertionError(f"{key} should be covered by direct-pyosys synth policy")

    hierarchical_min_size = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={
            "SYNTH_HIERARCHICAL": "1",
            "SYNTH_MINIMUM_KEEP_SIZE": "100",
            "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1",
        },
    )
    if direct_unavailable_reason(hierarchical_min_size, "synth"):
        raise AssertionError("SYNTH_HIERARCHICAL with SYNTH_MINIMUM_KEEP_SIZE should be covered by direct-pyosys synth policy")

    disabled = load_flow_config("designs/nangate45/gcd/config.mk", overrides={"ORFS_YOSYS_DIRECT_MODE": "off"})
    if disabled.get("ORFS_YOSYS_DIRECT_MODE") != "off":
        raise AssertionError("ORFS_YOSYS_DIRECT_MODE override did not apply")


def _check_direct_pyosys_mock_memories() -> None:
    config = load_flow_config("designs/nangate45/gcd/config.mk")
    for entry in _pyosys_pythonpath(config, config.export_env()).split(":"):
        if entry and entry not in sys.path:
            sys.path.insert(0, entry)
    try:
        from pyosys import libyosys as ys
    except ImportError:
        return

    old_env = os.environ.copy()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rtl = tmp_path / "memtest.v"
            rtl.write_text(
                "module memtest(input clk, input [3:0] addr, input [7:0] din, output reg [7:0] dout);\n"
                "  reg [7:0] mem [0:15];\n"
                "  always @(posedge clk) begin\n"
                "    mem[addr] <= din;\n"
                "    dout <= mem[addr];\n"
                "  end\n"
                "endmodule\n"
            )
            reports_dir = tmp_path / "reports"
            os.environ.update(
                {
                    "REPORTS_DIR": str(reports_dir),
                    "SYNTH_MEMORY_MAX_BITS": "64",
                    "SYNTH_KEEP_MOCKED_MEMORIES": "1",
                }
            )
            design = ys.Design()
            ys.run_pass(f"read_verilog -sv {rtl}", design)
            ys.run_pass("hierarchy -top memtest", design)
            ys.run_pass("proc", design)

            runner = DirectYosys(ys, design, tmp_path / "mock.log")
            runner._mock_large_memories()

            module = design.module(r"\memtest")
            cell = module.cell(r"\mem")
            if cell.getParam(r"\WIDTH").as_int() != 8:
                raise AssertionError("mock memory changed WIDTH unexpectedly")
            if cell.getParam(r"\SIZE").as_int() != 1:
                raise AssertionError("mock memory did not shrink SIZE to 1")
            if not module.get_bool_attribute(r"\keep_hierarchy"):
                raise AssertionError("SYNTH_KEEP_MOCKED_MEMORIES did not mark keep_hierarchy")
            report = reports_dir / "synth_mocked_memories.txt"
            expected = "memtest:\n  width: 8\n  size: 16\n"
            if report.read_text() != expected:
                raise AssertionError(f"bad mocked memory report: {report.read_text()!r}")
    finally:
        os.environ.clear()
        os.environ.update(old_env)


def _check_cached_netlist_python_stage() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        flow_home = tmp_path / "flow"
        rel_dir = flow_home / "platforms" / "cached"
        rel_dir.mkdir(parents=True)
        netlist_a = rel_dir / "a.v"
        netlist_b = rel_dir / "b.v"
        report = rel_dir / "cached.rpt"
        sdc = rel_dir / "input.sdc"
        netlist_a.write_text("module a; endmodule\n")
        netlist_b.write_text("module b; endmodule\n")
        report.write_text("cached report\n")
        sdc.write_text("create_clock -period 1 clk\n")

        config = load_flow_config(
            "designs/nangate45/gcd/config.mk",
            overrides={
                "WORK_HOME": str(tmp_path / "work"),
                "SYNTH_NETLIST_FILES": "platforms/cached/a.v platforms/cached/b.v",
                "CACHED_REPORTS": "platforms/cached/cached.rpt",
                "SDC_FILE": "platforms/cached/input.sdc",
            },
        )
        config.flow_home = flow_home
        yosys_canonicalize_stage.run(config)
        yosys_stage.run(config)

        results_dir = Path(config.get("RESULTS_DIR"))
        reports_dir = Path(config.get("REPORTS_DIR"))
        canonical = results_dir / "1_1_yosys_canonicalize.rtlil"
        if canonical.exists():
            raise AssertionError("cached-netlist canonicalize stage should not create a RTLIL checkpoint")
        if (results_dir / "1_2_yosys.v").read_text() != "module a; endmodule\nmodule b; endmodule\n":
            raise AssertionError("cached-netlist stage did not concatenate SYNTH_NETLIST_FILES")
        for sdc_name in ("1_2_yosys.sdc", "1_synth.sdc"):
            if (results_dir / sdc_name).read_text() != sdc.read_text():
                raise AssertionError(f"cached-netlist stage did not copy {sdc_name}")
        if (reports_dir / report.name).read_text() != report.read_text():
            raise AssertionError("cached-netlist stage did not copy CACHED_REPORTS")


def _check_stage_order() -> None:
    names = [stage.name for stage in stage_order(["finish"])]
    if len(names) != 24:
        raise AssertionError(f"finish should expand to 24 stages, got {len(names)}")
    if names[:3] != ["1_1_yosys_canonicalize", "1_2_yosys", "1_synth"]:
        raise AssertionError(f"unexpected synthesis prefix: {names[:3]}")
    if names[-1] != "6_report":
        raise AssertionError(f"finish should end at 6_report, got {names[-1]}")
    if "3_6_place_repair_timing" in names:
        raise AssertionError("optional place repair timing stage should not be in finish")

    repair_names = [stage.name for stage in stage_order(["place_repair_timing"])]
    if repair_names[-1] != "3_6_place_repair_timing":
        raise AssertionError(f"place_repair_timing should end at 3_6_place_repair_timing, got {repair_names[-1]}")
    if "3_place" not in repair_names:
        raise AssertionError(f"place_repair_timing should create 3_place.sdc first, got {repair_names}")

    floorplan_to_place_names = [stage.name for stage in stage_order(["floorplan_to_place"])]
    if floorplan_to_place_names != repair_names:
        raise AssertionError("floorplan_to_place should mirror place_repair_timing in process-isolated Python flow")
    make_step_names = [stage.name for stage in stage_order(["1_3_floorplan_to_place"])]
    if make_step_names != repair_names:
        raise AssertionError("1_3_floorplan_to_place should mirror floorplan_to_place")

    synth_report = [stage.name for stage in stage_order(["synth-report"])]
    if synth_report[-1] != "synth_report" or "1_synth" not in synth_report:
        raise AssertionError(f"synth-report should run after 1_synth, got {synth_report}")


def _check_makefile_do_step_coverage() -> None:
    text = (FLOW / "Makefile").read_text()
    missing = []
    for match in re.finditer(r"\$\(eval \$\(call do-step,([^,]+),", text):
        target = match.group(1).strip()
        if target not in STAGES and target not in ALIASES:
            missing.append(target)
    if missing:
        raise AssertionError("Python runner is missing Makefile do-step targets:\n" + "\n".join(missing))


def _check_explicit_target_coverage() -> None:
    missing = missing_targets()
    if missing:
        raise AssertionError(
            "Python runner target coverage audit has missing targets:\n"
            + "\n".join(row.target for row in missing)
        )
    rows = {row.target: row for row in coverage()}
    build_macros = rows.get("build_macros")
    if build_macros is None or build_macros.status != "covered" or "--build-macros" not in build_macros.python_entry:
        raise AssertionError(f"build_macros should be recorded as covered by the Python runner: {build_macros}")


def _check_no_deps_stage_order() -> None:
    default_names = [stage.name for stage in stage_order(["3_5_place_dp"])]
    if default_names == ["3_5_place_dp"]:
        raise AssertionError("default stage order should include dependencies")

    no_deps_names = [stage.name for stage in stage_order(["3_5_place_dp"], include_deps=False)]
    if no_deps_names != ["3_5_place_dp"]:
        raise AssertionError(f"no-deps stage order should run only requested stage, got {no_deps_names}")

    alias_names = [stage.name for stage in stage_order(["place"], include_deps=False)]
    if alias_names != ["3_place"]:
        raise AssertionError(f"no-deps alias should only expand alias endpoints, got {alias_names}")


def _check_script_pair_auto() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tcl = Path(tmp) / "script.tcl"
        py = Path(tmp) / "script.py"
        tcl.write_text("# Tcl placeholder\n")
        py.write_text("def run(ctx):\n    ctx.env['SCRIPT_PAIR_RAN'] = '1'\n")
        ctx = FakeCtx({"ORFS_SCRIPT_MODE": "auto", "FASTROUTE_TCL": str(tcl)})
        if not run_env_script_pair(ctx, "FASTROUTE_TCL"):
            raise AssertionError("FASTROUTE_TCL script pair did not run")
        if ctx.env.get("SCRIPT_PAIR_RAN") != "1":
            raise AssertionError("same-path Python wrapper did not run")
        if ctx.design.commands:
            raise AssertionError(f"Python wrapper should avoid direct Tcl source, got {ctx.design.commands}")


def _check_derate_script_pair() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        platform_dir = Path(tmp)
        derate_tcl = platform_dir / "derate.tcl"
        derate_tcl.write_text("# Tcl derate placeholder\n")

        tcl_only = FakeCtx({"ORFS_SCRIPT_MODE": "auto", "PLATFORM_DIR": str(platform_dir)})
        apply_derate(tcl_only)
        if len(tcl_only.design.commands) != 1 or str(derate_tcl) not in tcl_only.design.commands[0]:
            raise AssertionError(f"derate.tcl should be sourced when no wrapper exists, got {tcl_only.design.commands}")

        derate_py = platform_dir / "derate.py"
        derate_py.write_text("def run(ctx):\n    ctx.env['DERATE_PY_RAN'] = '1'\n")
        wrapped = FakeCtx({"ORFS_SCRIPT_MODE": "auto", "PLATFORM_DIR": str(platform_dir)})
        apply_derate(wrapped)
        if wrapped.env.get("DERATE_PY_RAN") != "1":
            raise AssertionError("derate.py wrapper did not run in auto mode")
        if wrapped.design.commands:
            raise AssertionError(f"derate.py wrapper should avoid direct Tcl source, got {wrapped.design.commands}")


def _check_set_rc_script_pair() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        platform_dir = Path(tmp)
        set_rc_tcl = platform_dir / "setRC.tcl"
        set_rc_tcl.write_text("# Tcl setRC placeholder\n")

        ctx = FakeCtx(
            {
                "ORFS_SCRIPT_MODE": "auto",
                "PLATFORM_TCL": "",
                "LAYER_PARASITICS_FILE": "",
                "SET_RC_TCL": str(set_rc_tcl),
                "RC_FILE": "",
                "PLATFORM_DIR": str(platform_dir),
                "PLATFORM": "test",
            }
        )
        apply_set_rc(ctx)
        if len(ctx.design.commands) != 1 or str(set_rc_tcl) not in ctx.design.commands[0]:
            raise AssertionError(f"SET_RC_TCL should fall back to Tcl without wrapper, got {ctx.design.commands}")

        set_rc_py = platform_dir / "setRC.py"
        set_rc_py.write_text("def run(ctx):\n    ctx.env['SET_RC_PY_RAN'] = '1'\n")
        fallback = FakeCtx(
            {
                "ORFS_SCRIPT_MODE": "auto",
                "PLATFORM_TCL": "",
                "LAYER_PARASITICS_FILE": "",
                "SET_RC_TCL": "",
                "RC_FILE": "",
                "PLATFORM_DIR": str(platform_dir),
                "PLATFORM": "test",
            }
        )
        apply_set_rc(fallback)
        if fallback.env.get("SET_RC_PY_RAN") != "1":
            raise AssertionError("PLATFORM_DIR/setRC.py wrapper did not run")
        if fallback.design.commands:
            raise AssertionError(f"setRC.py wrapper should avoid direct Tcl source, got {fallback.design.commands}")


def _check_sdc_default_tcl_mode() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        sdc = Path(tmp) / "test.sdc"
        sdc.write_text("create_clock -period 1 [get_ports clk]\n")
        ctx = FakeCtx({"ORFS_SDC_MODE": "auto"})
        read_sdc(ctx, sdc)
        if len(ctx.design.commands) != 1 or str(sdc) not in ctx.design.commands[0]:
            raise AssertionError(f"auto SDC mode should source Tcl SDC once, got {ctx.design.commands}")

        failing = FakeCtx({"ORFS_SDC_MODE": "auto"})
        failing.design = FailingTclDesign()
        try:
            read_sdc(failing, sdc)
        except RuntimeError:
            pass
        else:
            raise AssertionError("auto SDC mode should not hide Tcl source failures with Python parser fallback")


def _check_hook_script_pair_auto() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        hook_tcl = Path(tmp) / "hook.tcl"
        hook_py = Path(tmp) / "hook.py"
        hook_tcl.write_text("# Tcl hook placeholder\n")
        hook_py.write_text("def run(ctx):\n    ctx.env['HOOK_WRAPPER_RAN'] = '1'\n")
        ctx = FakeCtx({"ORFS_SCRIPT_MODE": "auto", "PRE_TEST_TCL": str(hook_tcl)})
        run_stage_hooks(ctx, "PRE", "TEST")
        if ctx.env.get("HOOK_WRAPPER_RAN") != "1":
            raise AssertionError("PRE_TEST_TCL did not dispatch to same-path Python wrapper")
        if ctx.design.commands:
            raise AssertionError(f"wrapper dispatch should not directly source Tcl, got {ctx.design.commands}")


def _check_hook_explicit_tcl_and_python() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        hook_tcl = Path(tmp) / "hook.tcl"
        hook_py = Path(tmp) / "explicit.py"
        hook_tcl.write_text("# Tcl hook placeholder\n")
        hook_py.write_text("def run(ctx):\n    ctx.env['EXPLICIT_HOOK_PY_RAN'] = '1'\n")
        ctx = FakeCtx(
            {
                "ORFS_SCRIPT_MODE": "auto",
                "PRE_TEST_TCL": str(hook_tcl),
                "PRE_TEST_PY": str(hook_py),
            }
        )
        run_stage_hooks(ctx, "PRE", "TEST")
        if len(ctx.design.commands) != 1 or str(hook_tcl) not in ctx.design.commands[0]:
            raise AssertionError(f"explicit Tcl hook should be sourced once, got {ctx.design.commands}")
        if ctx.env.get("EXPLICIT_HOOK_PY_RAN") != "1":
            raise AssertionError("explicit Python hook did not run after Tcl hook")


def _check_python_hook_validation() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        hook = Path(tmp) / "hook.py"
        ctx = FakeCtx({})

        hook.write_text("run = 'not callable'\n")
        try:
            run_python_file(ctx, hook)
        except RuntimeError as exc:
            if "callable" not in str(exc):
                raise AssertionError(f"non-callable Python hook produced unclear error: {exc}") from exc
        else:
            raise AssertionError("non-callable Python hook should fail before execution")

        hook.write_text("async def run(ctx):\n    ctx.env['BAD_ASYNC_HOOK_RAN'] = '1'\n")
        try:
            run_python_file(ctx, hook)
        except RuntimeError as exc:
            if "synchronous" not in str(exc):
                raise AssertionError(f"async Python hook produced unclear error: {exc}") from exc
        else:
            raise AssertionError("async Python hook should fail before execution")
        if ctx.env.get("BAD_ASYNC_HOOK_RAN"):
            raise AssertionError("async Python hook should not have been executed")


def _check_tcl_hook_coverage() -> None:
    hooks: dict[str, set[str]] = {}
    for path in sorted((FLOW / "scripts").glob("*.tcl")):
        for match in re.finditer(r"\bsource_step_tcl\s+(PRE|POST)\s+([A-Z0-9_]+)", path.read_text()):
            hook_type, hook_name = match.groups()
            hooks.setdefault(hook_name, set()).add(hook_type)

    missing_pairs = [f"{name}: {sorted(types)}" for name, types in sorted(hooks.items()) if types != {"PRE", "POST"}]
    if missing_pairs:
        raise AssertionError("Tcl hooks without both PRE and POST:\n" + "\n".join(missing_pairs))

    covered = set(STAGE_HOOK_NAMES.values()) | {"REPAIR_TIMING_POST_PLACE"}
    missing = sorted(set(hooks) - covered)
    if missing:
        raise AssertionError("Python stages do not cover Tcl hook names:\n" + "\n".join(missing))


def _check_post_hook_once_skip() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        hook_tcl = Path(tmp) / "hook.tcl"
        hook_tcl.write_text("# Tcl hook placeholder\n")
        ctx = FakeCtx({"POST_TEST_TCL": str(hook_tcl)})
        ctx.stage_hook_name = "TEST"
        run_stage_post_hook(ctx)
        run_stage_post_hook(ctx)
        if len(ctx.design.commands) != 1:
            raise AssertionError(f"POST hook should run once, got {ctx.design.commands}")

        skipped = FakeCtx({"POST_TEST_TCL": str(hook_tcl)})
        skipped.stage_hook_name = "TEST"
        skip_stage_post_hook(skipped)
        run_stage_post_hook(skipped)
        if skipped.design.commands:
            raise AssertionError(f"skipped POST hook should not run, got {skipped.design.commands}")


def _check_synth_metrics_python_stage() -> None:
    stage = PYTHON_DIR / "orfs" / "stages" / "synth_metrics.py"
    helper = PYTHON_DIR / "orfs" / "stages" / "report_metrics.py"
    stage_text = stage.read_text()
    helper_text = helper.read_text()
    if "source_tcl_file" in stage_text or "synth_metrics.tcl" in stage_text:
        raise AssertionError("synth_metrics stage still sources the Tcl script")
    required_stage = ("set_metrics_stage", "common.load", "report_metrics")
    missing_stage = [needle for needle in required_stage if needle not in stage_text]
    if missing_stage:
        raise AssertionError(f"synth_metrics stage missing Python markers: {missing_stage}")
    required_helper = (
        "report_tns_metric",
        "report_tns_text",
        "report_wns_text",
        "report_worst_slack_metric",
        "report_worst_slack_text",
        "report_clock_min_period_text",
        "report_clock_skew_text",
        "report_check_types_text",
        "from_all_registers",
        "to_all_registers",
        "report_fmax_metric",
        "report_power_text",
        "ORFS_REPORT_POWER_MODE",
        "timing_erc_summary",
        "timing_report_scalar_summary",
        "_report_section",
    )
    missing_helper = [needle for needle in required_helper if needle not in helper_text]
    if missing_helper:
        raise AssertionError(f"report_metrics helper missing expected markers: {missing_helper}")
    if "eval_tcl" in helper_text:
        raise AssertionError("report_metrics helper should not use Tcl report bridges")
    from orfs.stages import report_metrics as report_metrics_module

    default_ctx = types.SimpleNamespace(env={})
    if report_metrics_module._report_power_mode(default_ctx) != "off":
        raise AssertionError("report power mode should default to off until direct power text is stable")
    finish_ctx = types.SimpleNamespace(env={"ORFS_REPORT_POWER_MODE": "finish"})
    if report_metrics_module._report_power_mode(finish_ctx) != "finish":
        raise AssertionError("report power mode should accept finish")
    bad_ctx = types.SimpleNamespace(env={"ORFS_REPORT_POWER_MODE": "bad"})
    try:
        report_metrics_module._report_power_mode(bad_ctx)
    except ValueError:
        pass
    else:
        raise AssertionError("bad ORFS_REPORT_POWER_MODE should fail")
    with tempfile.TemporaryDirectory() as tmp:
        filename = Path(tmp) / "metrics.rpt"
        report_metrics_module._append_power_section(default_ctx, filename, "finish")
        text = filename.read_text()
        if "Skipped direct report_power" not in text or "ORFS_REPORT_POWER_MODE=off" not in text:
            raise AssertionError("default report power section should record the guarded skip")


def _check_auxiliary_script_python_ports() -> None:
    direct_scripts = {
        "read_liberty.py": "read_liberties",
        "deleteRoutingObstructions.py": "dbObstruction_destroy",
        "add_routing_blk.py": "dbObstruction_create",
        "deletePowerNets.py": "destroySWires",
        "deleteNonClkNets.py": "dbWire_destroy",
        "view_cells.py": "dbChip_create",
        "write_ref_sdc.py": "write_ref_sdc",
        "load.py": "load_design",
        "open.py": "open_design",
        "save_images.py": "save_display_controls",
    }
    for filename, marker in direct_scripts.items():
        path = FLOW / "scripts" / filename
        text = path.read_text()
        if "run_tcl_compatible" in text:
            raise AssertionError(f"{path} should use a direct Python implementation")
        if marker not in text:
            raise AssertionError(f"{path} missing expected direct Python marker {marker!r}")

    remaining_wrappers = sorted(
        path.name
        for path in (FLOW / "scripts").glob("*.py")
        if "run_tcl_compatible" in path.read_text()
    )
    if remaining_wrappers:
        raise AssertionError(f"unexpected flow/scripts Tcl-compatible wrappers: {remaining_wrappers}")

    final_report = PYTHON_DIR / "orfs" / "stages" / "final_report.py"
    final_text = final_report.read_text()
    if "ord.read_spef" in final_text:
        raise AssertionError("final_report must not call OpenRCX ord.read_spef for STA SPEF annotation")
    for marker in ("extract_parasitics", "write_spef", "read_sta_spef", "analyze_power_grid"):
        if marker not in final_text:
            raise AssertionError(f"{final_report} missing expected direct Python marker {marker!r}")

    helper_text = (PYTHON_DIR / "orfs" / "openroad_helpers.py").read_text()
    if "read_sta_spef_py" not in helper_text or 'getattr(ord, "read_sta_spef", None)' not in helper_text:
        raise AssertionError("STA read_spef helper should prefer the direct OpenSTA Python binding")
    if "read_spef" not in helper_text or "OpenRCX" not in helper_text:
        raise AssertionError("STA read_spef helper must document the OpenRCX facade mismatch")
    if 'eval_tcl(ctx, f"read_spef' in helper_text:
        raise AssertionError("STA SPEF helper should not fall back to Tcl read_spef")
    if "gpl::get_global_placement_uniform_density" in helper_text:
        raise AssertionError("place_density should use the direct GPL facade, not a Tcl fallback")

    calls: list[tuple[str, object]] = []

    def facade_read_spef(_design, *, filename):
        calls.append(("facade", filename))

    fake_openroad.read_sta_spef = facade_read_spef
    fake_openroad.read_sta_spef_py = lambda *args: calls.append(("py", args))
    try:
        read_sta_spef(FakeCtx({}), Path("final.spef"))
        if calls != [("facade", "final.spef")]:
            raise AssertionError(f"STA SPEF helper should prefer facade binding: {calls}")
        calls.clear()
        del fake_openroad.read_sta_spef
        read_sta_spef(FakeCtx({}), Path("final.spef"))
        if not calls or calls[0][0] != "py" or calls[0][1][0] != "final.spef" or len(calls[0][1]) != 10:
            raise AssertionError(f"STA SPEF helper should fall back to direct _py binding: {calls}")
        calls.clear()
        del fake_openroad.read_sta_spef_py
        try:
            read_sta_spef(FakeCtx({}), Path("final.spef"))
        except RuntimeError as exc:
            if "read_sta_spef requires direct OpenROAD API" not in str(exc):
                raise
        else:
            raise AssertionError("STA SPEF helper should require a direct API when facade/raw bindings are absent")
    finally:
        if hasattr(fake_openroad, "read_sta_spef"):
            del fake_openroad.read_sta_spef
        if hasattr(fake_openroad, "read_sta_spef_py"):
            del fake_openroad.read_sta_spef_py

    fake_openroad.get_global_placement_uniform_density = (
        lambda _design, *, pad_left=None, pad_right=None: 0.40 + (pad_left or 0) * 0.01 + (pad_right or 0) * 0.01
    )
    try:
        density = place_density(
            FakeCtx(
                {
                    "PLACE_DENSITY_LB_ADDON": "0.20",
                    "CELL_PAD_IN_SITES_GLOBAL_PLACEMENT": "2",
                }
            )
        )
        if abs(density - 0.562) > 1e-9:
            raise AssertionError(f"unexpected direct place density result: {density}")
    finally:
        del fake_openroad.get_global_placement_uniform_density


def _check_gf180_pdn_python_ports() -> None:
    for filename, width in {
        "pdn_grid_strategy_7t_6M.py": "width=0.600",
        "pdn_grid_strategy_9t_6M.py": "width=0.900",
    }.items():
        path = FLOW / "platforms" / "gf180" / "openROAD" / "pdn" / filename
        text = path.read_text()
        for marker in (
            "add_global_connection",
            "set_voltage_domain",
            "define_pdn_grid",
            "add_pdn_stripe",
            "add_pdn_connect",
            width,
        ):
            if marker not in text:
                raise AssertionError(f"{path} missing expected direct PDN marker {marker!r}")


def _check_open_command() -> None:
    config = load_flow_config("designs/nangate45/gcd/config.mk")
    args, env_key, env_value = open_command(config, "3_place.odb", "open")
    if env_key != "ODB_FILE" or not env_value.endswith("results/nangate45/gcd/base/3_place.odb"):
        raise AssertionError(f"bad ODB open env: {env_key}={env_value}")
    if "-exit" in args or "-python" not in args or not args[-1].endswith("scripts/open.py"):
        raise AssertionError(f"bad open args: {args}")

    args, env_key, _ = open_command(config, "6_final.def", "gui")
    if env_key != "DEF_FILE" or "-gui" not in args:
        raise AssertionError(f"bad GUI DEF open command: {env_key}, {args}")

    args, env_key, _ = open_command(config, "6_final.v", "web")
    if env_key != "V_FILE" or "-web" not in args:
        raise AssertionError(f"bad web Verilog open command: {env_key}, {args}")


def _check_write_result_command() -> None:
    config = load_flow_config("designs/nangate45/gcd/config.mk")
    args, odb_file, output = write_result_command(config, "3_place.odb", "3_place.odb.def", "def")
    if not odb_file.endswith("results/nangate45/gcd/base/3_place.odb"):
        raise AssertionError(f"bad DEF source ODB: {odb_file}")
    if not output.endswith("DEF_FILE=results/nangate45/gcd/base/3_place.odb.def"):
        raise AssertionError(f"bad DEF output assignment: {output}")
    if args[-1] != "write_def":
        raise AssertionError(f"bad write_def stage args: {args}")

    args, odb_file, output = write_result_command(config, "3_place.odb", "custom.v", "verilog")
    if not output.endswith("VERILOG_FILE=results/nangate45/gcd/base/custom.v"):
        raise AssertionError(f"bad Verilog output assignment: {output}")
    if args[-1] != "write_verilog":
        raise AssertionError(f"bad write_verilog stage args: {args}")


def _check_openroad_args_parsing() -> None:
    config = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={"OR_ARGS": '-metrics "foo bar.json"'},
    )
    if '-metrics "foo bar.json"' not in config.get("OPENROAD_ARGS"):
        raise AssertionError(f"OPENROAD_ARGS did not include OR_ARGS: {config.get('OPENROAD_ARGS')}")
    args, _, _ = write_result_command(config, "3_place.odb", "3_place.odb.def", "def")
    if "foo bar.json" not in args:
        raise AssertionError(f"quoted OR_ARGS value was not preserved: {args}")


def _check_write_all_result_scan() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        config = load_flow_config("designs/nangate45/gcd/config.mk", overrides={"WORK_HOME": tmp})
        results_dir = Path(config.get("RESULTS_DIR"))
        results_dir.mkdir(parents=True)
        (results_dir / "2_floorplan.odb").write_text("")
        (results_dir / "1_synth.odb").write_text("")
        (results_dir / "ignore.def").write_text("")
        names = [path.name for path in result_odb_files(config)]
        if names != ["1_synth.odb", "2_floorplan.odb"]:
            raise AssertionError(f"unexpected all-result ODB scan: {names}")


def _check_utility_commands() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        config = load_flow_config("designs/nangate45/gcd/config.mk", overrides={"WORK_HOME": tmp})
        results_dir = Path(config.get("RESULTS_DIR"))
        results_dir.mkdir(parents=True)
        (results_dir / "mem_hierarchical.json").write_text("{}")

        memory = memory_report_commands(config)
        memory_files = [Path(command[-1]).name for command in memory]
        if memory_files != ["mem_hierarchical.json", "mem.json"]:
            raise AssertionError(f"unexpected memory report commands: {memory}")

        elapsed = elapsed_commands(config)
        if len(elapsed) != 1 or config.get("LOG_DIR") not in elapsed[0]:
            raise AssertionError(f"unexpected elapsed command: {elapsed}")

    class FakeResizer:
        def __init__(self) -> None:
            self.called = False

        def removeBuffersAll(self) -> None:
            self.called = True

    class FakeDesign:
        def __init__(self) -> None:
            self.resizer = FakeResizer()
            self.tcl_calls: list[str] = []

        def getResizer(self):
            return self.resizer

        def evalTclString(self, command: str) -> str:
            self.tcl_calls.append(command)
            return ""

    module = types.SimpleNamespace()
    install_openroad_aliases(module)
    design = FakeDesign()
    module.remove_buffers(design)
    if not design.resizer.called:
        raise AssertionError("remove_buffers fallback did not use Resizer.removeBuffersAll")
    if design.tcl_calls:
        raise AssertionError(f"remove_buffers fallback unexpectedly used Tcl: {design.tcl_calls}")

    class FakeResizerWithoutDirectBinding:
        pass

    class FakeDesignWithoutDirectBinding(FakeDesign):
        def __init__(self) -> None:
            super().__init__()
            self.resizer = FakeResizerWithoutDirectBinding()

    try:
        module.remove_buffers(FakeDesignWithoutDirectBinding())
    except NotImplementedError as exc:
        if "removeBuffersAll" not in str(exc):
            raise AssertionError(f"remove_buffers direct-binding error should name removeBuffersAll: {exc}") from exc
    else:
        raise AssertionError("remove_buffers must not fall back to Tcl when the direct binding is missing")


def _check_run_yosys_script_dispatch() -> None:
    config = load_flow_config("designs/nangate45/gcd/config.mk")

    default_output = io.StringIO()
    with contextlib.redirect_stdout(default_output):
        run_yosys_command(config, dry_run=True)
    default_text = default_output.getvalue()
    if "run yosys script:" not in default_text or "yosys_keep.tcl" not in default_text:
        raise AssertionError(f"default --run-yosys did not dispatch through the script helper: {default_text}")

    stdcells_output = io.StringIO()
    with contextlib.redirect_stdout(stdcells_output):
        run_yosys_command(config, "-c flow/scripts/synth_stdcells.tcl", dry_run=True)
    stdcells_text = stdcells_output.getvalue()
    if "run yosys script:" not in stdcells_text or "synth_stdcells.tcl" not in stdcells_text:
        raise AssertionError(f"explicit -c --run-yosys did not dispatch through the script helper: {stdcells_text}")

    with tempfile.TemporaryDirectory() as tmp:
        marker = Path(tmp) / "marker.txt"
        entry = Path(tmp) / "entry.py"
        entry.write_text(
            "from pathlib import Path\n"
            "def run(config, log_name=None):\n"
            f"    Path({str(marker)!r}).write_text(log_name or '')\n"
        )
        py_output = io.StringIO()
        with contextlib.redirect_stdout(py_output):
            run_yosys_command(config, f"-c {entry}")
        py_text = py_output.getvalue()
        if "run yosys Python entry:" not in py_text or str(entry) not in py_text:
            raise AssertionError(f"explicit .py --run-yosys did not dispatch through Python entry: {py_text}")
        if marker.read_text() != "yosys.log":
            raise AssertionError("Yosys Python entry did not receive the expected log_name")

    interactive_output = io.StringIO()
    with contextlib.redirect_stdout(interactive_output):
        run_yosys_command(config, "-C", dry_run=True)
    interactive_text = interactive_output.getvalue()
    if "run yosys:" not in interactive_text or "run yosys script:" in interactive_text:
        raise AssertionError(f"interactive --run-yosys should stay on the external Yosys path: {interactive_text}")


def _check_auxiliary_commands() -> None:
    config = load_flow_config("designs/nangate45/gcd/config.mk")
    tech = klayout_tech_commands(config)
    joined = " ".join(tech[0])
    if "generate_klayout_tech.py" not in joined or "klayout.lyt" not in joined:
        raise AssertionError(f"bad KLayout tech command: {tech}")

    wrap = klayout_tech_commands(config, wrap=True)
    if "klayout_wrap.lyt" not in " ".join(wrap[0]):
        raise AssertionError(f"bad KLayout wrap tech command: {wrap}")

    view = klayout_view_command(config, "6_final.gds")
    if view[-1].endswith("results/nangate45/gcd/base/6_final.gds") is False or "-nn" not in view:
        raise AssertionError(f"bad KLayout view command: {view}")

    tr = klayout_report_command(config, "tr")
    if "viewDrc.py" not in tr[-1] or not any("5_route.def" in item for item in tr):
        raise AssertionError(f"bad KLayout TR report command: {tr}")

    guides = klayout_report_command(config, "guides")
    if "viewGuide.py" not in guides[-1] or not any("route.guide" in item for item in guides):
        raise AssertionError(f"bad KLayout guides command: {guides}")

    merge = gds_merge_command(config)
    if "def2stream.py" not in merge[-1] or not any("6_final.def" in item for item in merge):
        raise AssertionError(f"bad GDS merge command: {merge}")
    if not any("6_1_merged.gds" in item for item in merge):
        raise AssertionError(f"GDS merge output missing: {merge}")

    drc = drc_command(config)
    if "run_command.py" not in drc[1] or not any("6_drc.lyrdb" in item for item in drc):
        raise AssertionError(f"bad DRC command: {drc}")

    lvs = lvs_command(config)
    if "run_command.py" not in lvs[1] or not any("6_lvs.lvsdb" in item for item in lvs):
        raise AssertionError(f"bad LVS command: {lvs}")

    convert = convert_rve_command(config)
    if "convertDrc.py" not in convert[-1] or not any("drc.json" in item for item in convert):
        raise AssertionError(f"bad convert RVE command: {convert}")

    klayout_shell_commands = [view, tr, guides, merge, drc, lvs, convert]
    shell_wrappers = [
        item
        for command in klayout_shell_commands
        for item in command
        if item.endswith("klayout.sh")
    ]
    if shell_wrappers:
        raise AssertionError(f"KLayout commands should call KLAYOUT_CMD directly, not klayout.sh: {shell_wrappers}")

    wrapped_klayout = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={"KLAYOUT_CMD": "python3 -m fake_klayout"},
    )
    wrapped_view = klayout_view_command(wrapped_klayout, "6_final.gds")
    if wrapped_view[:3] != ["python3", "-m", "fake_klayout"]:
        raise AssertionError(f"KLAYOUT_CMD should be shlex-split into argv prefix: {wrapped_view}")

    klayout_script = _load_module(FLOW / "scripts" / "klayout.py", "orfs_smoke_klayout_script")
    captured_klayout: dict[str, object] = {}
    original_run = klayout_script.subprocess.run

    def fake_klayout_run(args, *, env=None, check=False):
        captured_klayout["args"] = args
        captured_klayout["env"] = env
        captured_klayout["check"] = check

    klayout_script.subprocess.run = fake_klayout_run
    try:
        klayout_script.run(
            types.SimpleNamespace(
                env={
                    "KLAYOUT_CMD": "python3 -m fake_klayout",
                    "RESULTS_DIR": "/tmp/results",
                    "OBJECTS_DIR": "/tmp/objects",
                    "UTILS_DIR": "/tmp/utils",
                    "DESIGN_NAME": "gcd",
                    "STREAM_SYSTEM_EXT": "gds",
                    "GDSOAS_FILES": "/tmp/a.gds",
                    "WRAPPED_GDSOAS": "/tmp/wrapped.gds",
                    "FILL_CONFIG": "",
                    "SEAL_GDS": "",
                }
            )
        )
    finally:
        klayout_script.subprocess.run = original_run
    script_args = captured_klayout.get("args")
    if not isinstance(script_args, list) or script_args[:3] != ["python3", "-m", "fake_klayout"]:
        raise AssertionError(f"klayout.py should shlex-split KLAYOUT_CMD: {script_args}")
    if "klayout.sh" in script_args or captured_klayout.get("check") is not True:
        raise AssertionError(f"bad direct klayout.py invocation: {captured_klayout}")

    cdl_inputs, cdl_output = concat_cdl_command(config)
    if cdl_output.name != "6_final_concat.cdl" or not any(path.name == "NangateOpenCellLibrary.cdl" for path in cdl_inputs):
        raise AssertionError(f"bad concat CDL command: {cdl_inputs} -> {cdl_output}")

    metadata, metadata_output = metadata_generate_command(config)
    if metadata_output.name != "metadata.json" or "genMetrics.py" not in metadata[1]:
        raise AssertionError(f"bad metadata generate command: {metadata} -> {metadata_output}")

    metadata_at, metadata_at_output = metadata_generate_command(config, autotuner=True)
    if "-x" not in metadata_at or not metadata_at_output.name.endswith("-at.json"):
        raise AssertionError(f"bad autotuner metadata command: {metadata_at} -> {metadata_at_output}")

    metadata_check = metadata_check_command(config)
    if "checkMetadata.py" not in metadata_check[1] or not any("rules-base.json" in item for item in metadata_check):
        raise AssertionError(f"bad metadata check command: {metadata_check}")

    rules = rule_update_command(config)
    if "genRuleFile.py" not in rules[1] or "--tighten" not in rules:
        raise AssertionError(f"bad update rules command: {rules}")

    rules_force = rule_update_command(config, force=True)
    if "--update" not in rules_force or "--tighten" in rules_force:
        raise AssertionError(f"bad forced update rules command: {rules_force}")

    net_rc = rc_csv_command(config, "net")
    if "write_net_rc" not in net_rc[-1] or "-python" not in net_rc or not any("6_write_net_rc.log" in item for item in net_rc):
        raise AssertionError(f"bad net RC command: {net_rc}")

    tcl_net_rc_config = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={"ORFS_WRITE_NET_RC_MODE": "tcl", "ORFS_SCRIPT_MODE": "auto"},
    )
    tcl_net_rc = rc_csv_command(tcl_net_rc_config, "net")
    if (
        "write_net_rc_script.tcl" not in tcl_net_rc[-1]
        or "-python" in tcl_net_rc
        or "stage_entry.py" in tcl_net_rc
    ):
        raise AssertionError(f"bad Tcl-compatible net RC command: {tcl_net_rc}")

    bad_net_rc_config = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={"ORFS_WRITE_NET_RC_MODE": "unexpected"},
    )
    try:
        rc_csv_command(bad_net_rc_config, "net")
    except ValueError as exc:
        if "ORFS_WRITE_NET_RC_MODE" not in str(exc):
            raise
    else:
        raise AssertionError("invalid ORFS_WRITE_NET_RC_MODE should fail")

    segment_rc = rc_csv_command(config, "segment")
    if "write_segment_rc" not in segment_rc[-1] or "-python" not in segment_rc or not any("6_write_segment_rc.log" in item for item in segment_rc):
        raise AssertionError(f"bad segment RC command: {segment_rc}")

    aux_py = openroad_script_command(config, config.flow_home / "scripts" / "view_cells.py", log_name="view_cells.log")
    if "-python" not in aux_py or not any(item.endswith("script_entry.py") for item in aux_py) or not aux_py[-1].endswith("view_cells.py"):
        raise AssertionError(f"bad auxiliary Python OpenROAD command: {aux_py}")

    aux_auto = openroad_script_command(config, config.flow_home / "scripts" / "view_cells.tcl", log_name="view_cells.log")
    if "-python" not in aux_auto or not aux_auto[-1].endswith("view_cells.py"):
        raise AssertionError(f"auxiliary Tcl/Python script pair should prefer Python in auto mode: {aux_auto}")

    tcl_mode_config = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={"ORFS_SCRIPT_MODE": "tcl"},
    )
    aux_tcl_mode = openroad_script_command(
        tcl_mode_config,
        tcl_mode_config.flow_home / "scripts" / "view_cells.tcl",
        log_name="view_cells.log",
    )
    if "-python" in aux_tcl_mode or not aux_tcl_mode[-1].endswith("view_cells.tcl"):
        raise AssertionError(f"bad auxiliary Tcl OpenROAD command in tcl mode: {aux_tcl_mode}")

    run_script_auto = run_openroad_script_command(config, config.flow_home / "scripts" / "open.tcl")
    if (
        "-python" not in run_script_auto
        or not any(item.endswith("script_entry.py") for item in run_script_auto)
        or not run_script_auto[-1].endswith("open.py")
    ):
        raise AssertionError(f"--run-script should prefer same-path Python companion in auto mode: {run_script_auto}")

    run_script_tcl = run_openroad_script_command(
        tcl_mode_config,
        tcl_mode_config.flow_home / "scripts" / "open.tcl",
    )
    if "-python" in run_script_tcl or not run_script_tcl[-1].endswith("open.tcl"):
        raise AssertionError(f"--run-script should keep Tcl in tcl mode: {run_script_tcl}")

    correlate = correlate_rc_command(config)
    if "correlateRC.py" not in correlate[1] or not correlate[-1].endswith("6_net_rc.csv"):
        raise AssertionError(f"bad correlate RC command: {correlate}")

    view_cells = view_cells_command(config, mode="web")
    if "-web" not in view_cells or "-python" not in view_cells or not view_cells[-1].endswith("view_cells.py"):
        raise AssertionError(f"bad view cells command: {view_cells}")

    shell = command_shell_command(config)
    if shell[0] != config.get("OPENROAD_EXE") or any(item.endswith(".tcl") for item in shell):
        raise AssertionError(f"bad command shell command: {shell}")

    bash_shell = bash_shell_command()
    if bash_shell[0] != "bash" or "--init-file" not in bash_shell or "<python-generated-orfs-rc>" not in bash_shell:
        raise AssertionError(f"bad bash shell command: {bash_shell}")
    runner_text = (PYTHON_DIR / "orfs" / "runner.py").read_text()
    if "shell=True" in runner_text or 'subprocess.run(" ".join(args)' in runner_text:
        raise AssertionError("Python runner should use argv subprocess calls, not shell=True command strings")
    ihp_lvs = FLOW / "platforms" / "ihp-sg13g2" / "lvs" / "run_lvs.py"
    _require_text(ihp_lvs, "build_switches_args")
    _require_text(ihp_lvs, 'run(["klayout", "-b", "-v"]')
    _require_text(ihp_lvs, "check_call(run_args)")
    _forbid_text(ihp_lvs, "build_switches_string")
    _forbid_text(ihp_lvs, "shell=True")
    _forbid_text(ihp_lvs, "os.popen")

    convert = convert_rve_command(load_flow_config("designs/nangate45/gcd/config.mk", overrides={"DRC_FILE": "foo.lyrdb"}))
    if "convertDrc.py" not in convert[-1] or not any("foo.lyrdb" in item for item in convert):
        raise AssertionError(f"bad convert RVE command: {convert}")


def _check_gui_python_bridge_source() -> None:
    main_cc = REPO / "tools" / "OpenROAD" / "src" / "Main.cc"
    gui_input = REPO / "tools" / "OpenROAD" / "src" / "gui" / "src" / "tclCmdInputWidget.cpp"
    openroad_i = REPO / "tools" / "OpenROAD" / "src" / "OpenRoad-py.i"
    commands_py = REPO / "tools" / "OpenROAD" / "python" / "openroad" / "commands.py"
    core_py = REPO / "tools" / "OpenROAD" / "python" / "openroad" / "core.py"
    preflight_py = PYTHON_DIR / "orfs" / "tools" / "runtime_preflight.py"

    _require_text(main_cc, 'Tcl_CreateCommand(interp, "python", pythonTclCmd')
    _require_text(main_cc, 'Tcl_CreateCommand(interp, "py", pythonTclCmd')
    _require_text(main_cc, "tclEvalFromPython")
    _require_text(main_cc, "ScopedPythonGil")
    _require_text(main_cc, "PyGILState_Ensure")
    _require_text(main_cc, 'value_chars ? value_chars : "Python error"')
    _require_text(main_cc, 'PyDict_SetItemString(globals, "tcl", tcl_func)')
    _require_text(main_cc, "ord.current_design_handle()")
    _require_text(gui_input, "pythonCodeForEvaluation")
    _require_text(gui_input, 'startsWith(command, "py:")')
    _require_text(gui_input, 'startsWith(command, "python:")')
    _require_text(gui_input, 'startsWith(command, "%%python")')
    _require_text(gui_input, "InputMode::Python")
    _require_text(gui_input, 'Tcl_NewStringObj("python", -1)')
    _require_text(gui_input, "Tcl_EvalObjv(interp_, 2, objv, TCL_EVAL_GLOBAL)")
    _require_text(openroad_i, "current_design_handle_py")
    _require_text(openroad_i, "gui_set_display_controls_py")
    _require_text(openroad_i, "gui_save_display_controls_py")
    _require_text(openroad_i, "gui_select_clockviewer_clock_py")
    _require_text(openroad_i, "gui_select_marker_category_py")
    _require_text(openroad_i, "gui_set_heatmap_number_py")
    _require_text(openroad_i, "gui_show_worst_path_py")
    _require_text(openroad_i, "timing_erc_summary_py")
    _require_text(openroad_i, "timing_report_scalar_summary_py")
    _require_text(openroad_i, "report_power_text_py")
    _require_text(openroad_i, "report_tns_text_py")
    _require_text(openroad_i, "report_wns_text_py")
    _require_text(openroad_i, "report_worst_slack_text_py")
    _require_text(openroad_i, "report_clock_min_period_text_py")
    _require_text(openroad_i, "report_clock_skew_text_py")
    _require_text(openroad_i, "report_checks_text_py")
    _require_text(openroad_i, "from_all_registers")
    _require_text(openroad_i, "to_all_registers")
    _require_text(openroad_i, "report_check_types_text_py")
    _require_text(openroad_i, "read_sta_spef_py")
    _require_text(openroad_i, 'Tcl_GetAssocData(interp, "design", nullptr)')
    _require_text(commands_py, '"current_design_handle"')
    _require_text(commands_py, 'def current_design_handle():')
    _require_text(commands_py, '"set_display_controls"')
    _require_text(commands_py, '"save_display_controls"')
    _require_text(commands_py, '"select_clockviewer_clock"')
    _require_text(commands_py, '"select_marker_category"')
    _require_text(commands_py, '"set_heatmap"')
    _require_text(commands_py, '"show_worst_path"')
    _require_text(commands_py, '"timing_erc_summary"')
    _require_text(commands_py, '"timing_report_scalar_summary"')
    _require_text(commands_py, '"report_power_text"')
    _require_text(commands_py, '"report_tns_text"')
    _require_text(commands_py, '"report_wns_text"')
    _require_text(commands_py, '"report_worst_slack_text"')
    _require_text(commands_py, '"report_clock_min_period_text"')
    _require_text(commands_py, '"report_clock_skew_text"')
    _require_text(commands_py, '"report_checks_text"')
    _require_text(commands_py, '"report_check_types_text"')
    _require_text(commands_py, '"read_sta_spef"')
    _require_text(commands_py, "def set_display_controls(")
    _require_text(commands_py, "def set_heatmap(")
    _require_text(commands_py, "def timing_erc_summary(")
    _require_text(commands_py, "def timing_report_scalar_summary(")
    _require_text(commands_py, "def report_power_text(")
    _require_text(commands_py, "def report_tns_text(")
    _require_text(commands_py, "def report_wns_text(")
    _require_text(commands_py, "def report_worst_slack_text(")
    _require_text(commands_py, "def report_clock_min_period_text(")
    _require_text(commands_py, "def report_clock_skew_text(")
    _require_text(commands_py, "def report_checks_text(")
    _require_text(commands_py, "from_all_registers")
    _require_text(commands_py, "to_all_registers")
    _require_text(commands_py, "def report_check_types_text(")
    _require_text(commands_py, "def read_sta_spef(")
    _require_text(core_py, '"current_design_handle"')
    _require_text(core_py, '"timing_erc_summary"')
    _require_text(core_py, '"timing_report_scalar_summary"')
    _require_text(core_py, '"report_power_text"')
    _require_text(core_py, '"report_tns_text"')
    _require_text(core_py, '"report_wns_text"')
    _require_text(core_py, '"report_worst_slack_text"')
    _require_text(core_py, '"report_clock_min_period_text"')
    _require_text(core_py, '"report_clock_skew_text"')
    _require_text(core_py, '"report_checks_text"')
    _require_text(core_py, '"report_check_types_text"')
    _require_text(core_py, '"read_sta_spef"')
    _require_text(preflight_py, "_check_openroad_tcl_python_command")
    _require_text(preflight_py, "_check_openroad_build_dependencies")
    _require_text(preflight_py, "OR-Tools CMake package")
    _require_text(preflight_py, "tcl-python-command-ok")


def _check_openroad_pdn_facade_source() -> None:
    commands_py = REPO / "tools" / "OpenROAD" / "python" / "openroad" / "commands.py"
    text = commands_py.read_text()
    pdn_pos = text.find("\n        import pdn\n")
    pdngen_pos = text.find("\n        from . import pdngen\n")
    if pdn_pos < 0:
        raise AssertionError("_pdn_module should try the current pdn Python module")
    if pdngen_pos < 0:
        raise AssertionError("_pdn_module should retain pdngen compatibility fallback")
    if pdn_pos > pdngen_pos:
        raise AssertionError("_pdn_module should prefer pdn before pdngen for kPower/kGround enums")


def _check_yosys_ab_compare_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_ab_compare.py"
    _require_text(tool, "run_stages(direct_config")
    _require_text(tool, "run_stages(tcl_config")
    _require_text(tool, 'common_overrides["ORFS_YOSYS_MODE"] = "pyosys"')
    _require_text(tool, '"ORFS_YOSYS_DIRECT_MODE": "require"')
    _require_text(tool, '"ORFS_YOSYS_DIRECT_MODE": "off"')
    _require_text(tool, 'direct_overrides["ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH"] = "1"')
    _require_text(tool, "--fail-on-diff")
    _require_text(tool, "--expect")
    _require_text(tool, "--debug-dumps")
    _require_text(tool, "--blif-debug-dumps")
    _require_text(tool, "--trace-dumps")
    _require_text(tool, "--abc-debug")
    _require_text(tool, "has_difference")
    _require_text(tool, 'expectation == "same"')
    _require_text(tool, 'expectation == "different"')
    _require_text(tool, "1_1_yosys_canonicalize.rtlil")
    _require_text(tool, "1_2_yosys.v")
    _require_text(tool, "yosys_debug_preabc.rtlil")
    _require_text(tool, "yosys_debug_postabc.blif")
    _require_text(tool, "yosys_trace_*.rtlil")
    _require_text(tool, "objects_dir")
    _require_text(tool, "compare_techmap_logs")
    _require_text(tool, "compare_id_order")
    _require_text(tool, "compare_blif")
    _require_text(tool, "techmap_order")
    _require_text(tool, "xtrace_id_order")
    _require_text(tool, "blif_shapes")
    _require_text(tool, "_copy_new_abc_tmp_dirs")
    _require_text(tool, "_tmp_yosys-abc-*")
    _require_text(tool, "abc_debug")
    _require_text(tool, "order_or_name_only")
    _require_text(tool, "first_different_block")
    _require_text(tool, "all_blocks_same")
    _require_text(tool, "same_name_order")
    _require_text(tool, r"^\$auto\$simplemap\.cc:")
    _require_text(tool, 'common_overrides["ORFS_YOSYS_DEBUG_RTLIL_DUMPS"] = "1"')
    _require_text(tool, 'common_overrides["ORFS_YOSYS_DEBUG_DUMPS"] = "1"')
    _require_text(tool, 'common_overrides["ORFS_YOSYS_DEBUG_RTLIL_TRACE"] = "1"')
    _require_text(tool, 'common_overrides["ORFS_YOSYS_ABC_DEBUG"] = "1"')
    _require_text(tool, "Chip area for top module")
    _require_text(tool, "first_module_area")
    _require_text(tool, "_stable_yosys_artifact_bytes")
    _require_text(tool, 'replace(b"-dirty", b"")')
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    from orfs.tools.yosys_ab_compare import _sha256

    with tempfile.TemporaryDirectory() as tmp:
        clean = Path(tmp) / "clean.v"
        dirty = Path(tmp) / "dirty.v"
        clean.write_text("/* Generated by Yosys 0.64 (git sha1 abc) */\nmodule a; endmodule\n")
        dirty.write_text("/* Generated by Yosys 0.64 (git sha1 abc-dirty) */\nmodule a; endmodule\n")
        if _sha256(clean) != _sha256(dirty):
            raise AssertionError("Yosys artifact hash should ignore only the local -dirty banner marker")

        changed = Path(tmp) / "changed.v"
        changed.write_text("/* Generated by Yosys 0.64 (git sha1 abc-dirty) */\nmodule b; endmodule\n")
        if _sha256(clean) == _sha256(changed):
            raise AssertionError("Yosys artifact hash should still catch real body changes")


def _check_yosys_direct_regression_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_direct_regression.py"
    _require_text(tool, "yosys_ab_compare.main")
    _require_text(tool, "gcd-normal")
    _require_text(tool, "gcd-repeatable-canonicalize")
    _require_text(tool, "gcd-stable-techmap")
    _require_text(tool, "gcd-retime")
    _require_text(tool, "gcd-hier-basic")
    _require_text(tool, "gcd-hier-mincost")
    _require_text(tool, "gcd-keep-modules-separator")
    _require_text(tool, "asap7-mock-cpu-mock-mem")
    _require_text(tool, "sky130hd-gcd-swap")
    _require_text(tool, "nangate45-gcd-wrapped")
    _require_text(tool, "gf180-ibex-slang-canonicalize")
    _require_text(tool, "1_1_yosys_canonicalize")
    _require_text(tool, "--quick")
    _require_text(tool, "--keep-going")
    _require_text(tool, "--summarize-existing")
    _require_text(tool, "redirect_stdout")
    _require_text(tool, "direct_area")
    _require_text(tool, "tcl_compatible_area")
    _require_text(tool, "coverage_tags")
    _require_text(tool, "RegressionArtifact")
    _require_text(tool, "RegressionTechmapOrder")
    _require_text(tool, "RegressionFinalVerilogShape")
    _require_text(tool, "RegressionSignalRenamePair")
    _require_text(tool, "RegressionChangedConnection")
    _require_text(tool, "RegressionCountSample")
    _require_text(tool, "RegressionSignalContext")
    _require_text(tool, "RegressionSignalComponent")
    _require_text(tool, "RegressionSignalComponentNeighborhood")
    _require_text(tool, "RegressionSignalComponentAlignment")
    _require_text(tool, "same_driver_signatures")
    _require_text(tool, "left_driver_signatures")
    _require_text(tool, "compare_verilog_netlists")
    _require_text(tool, "final_verilog_shape")
    _require_text(tool, "consistent_signal_rename")
    _require_text(tool, "_summarize_existing_scenario")
    _require_text(tool, "_expectation_ok")
    _require_text(tool, 'expect="same"')
    _require_text(tool, 'expect="different"')
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")
    audit_names = {item.name for item in audit_synth_coverage().items}
    regression_tags = {tag for scenario in SCENARIOS.values() for tag in scenario.coverage_tags}
    unknown_tags = sorted(regression_tags - audit_names)
    if unknown_tags:
        raise AssertionError(f"Yosys direct regression coverage tags are not audit items: {unknown_tags}")
    for scenario in SCENARIOS.values():
        if not scenario.coverage_tags:
            raise AssertionError(f"Yosys direct regression scenario has no coverage tags: {scenario.name}")
    expected_tags = {
        "canonicalize source/hierarchy/write_rtlil",
        "repeatable canonical RTLIL src cleanup",
        "default Verilog frontend",
        "slang frontend",
        "synth -run range expansion",
        "hierarchical keep_hierarchy and min-cost",
        "keep modules and hierarchy separator",
        "mock large memories and mem.json",
        "retime branch",
        "wrapped and swapped arithmetic operators",
        "second fine replay trace and noabc path",
        "final clean, reports, checks, outputs",
    }
    missing_tags = sorted(expected_tags - regression_tags)
    if missing_tags:
        raise AssertionError(f"Yosys direct regression matrix lacks expected coverage tags: {missing_tags}")


def _check_yosys_direct_outcome_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_direct_outcome.py"
    _require_text(tool, "classify_result")
    _require_text(tool, "KNOWN_OUTCOMES")
    _require_text(tool, "known-equivalent-unchanged")
    _require_text(tool, "equivalent-new-shape")
    _require_text(tool, "known-blocker-unchanged")
    _require_text(tool, "known-rejected-experiment-unchanged")
    _require_text(tool, "expected-different-new-shape")
    _require_text(tool, "--summary-json")
    _require_text(tool, "--scenario")
    _require_text(tool, "--expect")
    _require_text(tool, "observable-ready")
    _require_text(tool, "default-ready")
    _require_text(tool, "yosys_direct_regression._summarize_scenario")
    _require_text(tool, "final_verilog_shape")
    _require_text(tool, "final_verilog_alignment_summary")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    normal_result = {
        "name": "gcd-normal",
        "expect": "same",
        "passed": True,
        "equivalent": True,
        "work_home": "probe/gcd-normal",
        "direct_area": "641.060000",
        "tcl_compatible_area": "641.060000",
        "artifacts": [
            {
                "artifact": "1_2_yosys.v",
                "direct_sha256": "90b09ace27193a491e5081db6094eaa6b58cdfea867c8647dbd7cd0832d6376b",
                "tcl_compatible_sha256": "90b09ace27193a491e5081db6094eaa6b58cdfea867c8647dbd7cd0832d6376b",
                "same": True,
            }
        ],
        "techmap_order": {
            "all_blocks_same": True,
            "first_different_block": None,
            "first_type_diff_index": None,
            "direct_type": None,
            "tcl_compatible_type": None,
        },
    }
    outcome = classify_result(normal_result)
    if outcome.outcome != "known-equivalent-unchanged":
        raise AssertionError(f"known gcd-normal baseline should classify as unchanged equivalent: {outcome}")

    keep_modules_result = {
        **normal_result,
        "name": "gcd-keep-modules-separator",
        "direct_area": "641.060000",
        "tcl_compatible_area": "641.060000",
        "artifacts": [
            {
                "artifact": "1_2_yosys.v",
                "direct_sha256": "5aa3df655009d58862794a83135ee8c19decf1b822ffd72c038b7c343ee7d3be",
                "tcl_compatible_sha256": "5aa3df655009d58862794a83135ee8c19decf1b822ffd72c038b7c343ee7d3be",
                "same": True,
            }
        ],
    }
    keep_modules = classify_result(keep_modules_result)
    if keep_modules.outcome != "known-equivalent-unchanged":
        raise AssertionError(f"known keep-modules baseline should classify as unchanged equivalent: {keep_modules}")

    mock_mem_result = {
        **normal_result,
        "name": "asap7-mock-cpu-mock-mem",
        "expect": "different",
        "equivalent": False,
        "direct_area": "6280.203780",
        "tcl_compatible_area": "6280.203780",
        "artifacts": [
            {
                "artifact": "1_2_yosys.v",
                "direct_sha256": "33b7a0f8787d8d1ff493a167e731a099da8b51479b93278467643f4d4358297d",
                "tcl_compatible_sha256": "8f31a68a4a2e7225938575273baef7f3eddb320a1554422dd95429a16c73999d",
                "same": False,
            }
        ],
        "techmap_order": {
            "all_blocks_same": True,
            "first_different_block": None,
            "first_type_diff_index": None,
            "direct_type": None,
            "tcl_compatible_type": None,
        },
    }
    mock_mem = classify_result(mock_mem_result)
    if mock_mem.outcome != "expected-different-new-shape":
        raise AssertionError(f"mock-memory baseline without final-shape evidence should be called out: {mock_mem}")

    mock_mem_result["final_equivalence"] = {
        "observable_output_equivalence": True,
        "full_equivalence": False,
        "proven": 37549,
        "unproven": 15,
        "unproven_outputs": 0,
        "unproven_internal": 15,
    }
    mock_mem_result["final_verilog_shape"] = {
        "same_shape": True,
        "same_type_order_by_module": True,
        "same_instance_order_by_module": True,
        "same_port_connections_by_order": False,
        "cell_port_comparable_cells": 37574,
        "cell_port_changed_cells": 9,
        "cell_port_same_value_multiset_changed_cells": 5,
        "cell_port_different_value_multiset_changed_cells": 4,
        "cell_port_same_value_multiset_cell_types": [{"name": "HAxp5_ASAP7_75t_R", "count": 5}],
        "cell_port_different_value_multiset_cell_types": [
            {"name": "INVx1_ASAP7_75t_R", "count": 1},
            {"name": "AND2x2_ASAP7_75t_R", "count": 1},
            {"name": "HAxp5_ASAP7_75t_R", "count": 1},
            {"name": "DFFASRHQNx1_ASAP7_75t_R", "count": 1},
        ],
        "cell_port_same_value_multiset_changed_port_sets": [
            {"name": "HAxp5_ASAP7_75t_R(A,B)", "count": 5}
        ],
        "cell_port_different_value_multiset_changed_port_sets": [
            {"name": "INVx1_ASAP7_75t_R(A)", "count": 1},
            {"name": "AND2x2_ASAP7_75t_R(Y)", "count": 1},
            {"name": "HAxp5_ASAP7_75t_R(A,B)", "count": 1},
            {"name": "DFFASRHQNx1_ASAP7_75t_R(QN)", "count": 1},
        ],
        "consistent_signal_rename": False,
        "changed_connections": 15,
        "simple_changed_connections": 15,
        "complex_changed_connections": 0,
        "left_conflict_count": 13,
        "right_conflict_count": 13,
        "changed_signal_pairs": [
            {
                "module": r"\$paramod$2e476bda300a1642fccc3c20eb78784624e104be\fifo1",
                "left_signal": "_080_",
                "right_signal": "_079_",
                "count": 2,
            }
        ],
        "changed_connection_samples": [
            {
                "module": r"\$paramod$2e476bda300a1642fccc3c20eb78784624e104be\fifo1",
                "cell_index": 48,
                "cell_type": "INVx1_ASAP7_75t_R",
                "instance": "_355_",
                "port": "A",
                "left_signal": "_080_",
                "right_signal": "_079_",
            }
        ],
        "changed_modules": [
            { "name": r"\$paramod$69be88f88d5b8555e38e706f06729c07fb8e6c27\fifo1", "count": 8 },
            { "name": r"\$paramod$2e476bda300a1642fccc3c20eb78784624e104be\fifo1", "count": 7 },
        ],
        "changed_cell_types": [{"name": "HAxp5_ASAP7_75t_R", "count": 12}],
        "changed_ports": [{"name": "A", "count": 7}, {"name": "B", "count": 6}],
        "changed_left_signals": [{"name": "_080_", "count": 2}],
        "changed_right_signals": [{"name": "_079_", "count": 2}],
        "changed_signal_contexts": [
            {
                "module": r"\$paramod$2e476bda300a1642fccc3c20eb78784624e104be\fifo1",
                "left_signal": "_080_",
                "right_signal": "_079_",
                "left_driver_count": 1,
                "left_load_count": 2,
                "right_driver_count": 1,
                "right_load_count": 2,
                "same_driver_signatures": True,
                "same_load_signatures": False,
                "left_driver_signatures": [{"name": "DFFASRHQNx1_ASAP7_75t_R.QN", "count": 1}],
                "right_driver_signatures": [{"name": "DFFASRHQNx1_ASAP7_75t_R.QN", "count": 1}],
                "left_load_signatures": [
                    {"name": "INVx1_ASAP7_75t_R.A", "count": 1},
                    {"name": "HAxp5_ASAP7_75t_R.B", "count": 1},
                ],
                "right_load_signatures": [
                    {"name": "INVx1_ASAP7_75t_R.A", "count": 1},
                    {"name": "HAxp5_ASAP7_75t_R.A", "count": 1},
                ],
            }
        ],
        "changed_signal_components": [
            {
                "module": r"\$paramod$2e476bda300a1642fccc3c20eb78784624e104be\fifo1",
                "changed_connections": 5,
                "left_signal_count": 3,
                "right_signal_count": 3,
                "shared_signal_count": 3,
                "same_signal_set": True,
                "left_only_signals": [],
                "right_only_signals": [],
                "changed_signal_pairs": [
                    {
                        "module": r"\$paramod$2e476bda300a1642fccc3c20eb78784624e104be\fifo1",
                        "left_signal": "_080_",
                        "right_signal": "_079_",
                        "count": 2,
                    }
                ],
                "neighborhood": {
                    "left_cell_count": 5,
                    "right_cell_count": 5,
                    "same_cell_type_counts": True,
                    "same_touch_signature_counts": True,
                    "left_cell_types": [{"name": "HAxp5_ASAP7_75t_R", "count": 2}],
                    "right_cell_types": [{"name": "HAxp5_ASAP7_75t_R", "count": 2}],
                    "left_touch_signatures": [{"name": "HAxp5_ASAP7_75t_R(A,B)", "count": 2}],
                    "right_touch_signatures": [{"name": "HAxp5_ASAP7_75t_R(A,B)", "count": 2}],
                    "left_cell_samples": [],
                    "right_cell_samples": [],
                    "alignment": {
                        "evaluated": True,
                        "signal_count": 3,
                        "exact_mismatched_cells": 2,
                        "value_multiset_mismatched_cells": 0,
                        "known_commutative_exact_mismatched_cells": 2,
                        "commutative_normalized_mismatched_cells": 0,
                        "all_exact_mismatches_known_commutative": True,
                        "same_after_commutative_normalization": True,
                        "same_by_cell_value_multiset": True,
                        "right_to_left_signal_map": [
                            {"right_signal": "_079_", "left_signal": "_080_"},
                            {"right_signal": "_080_", "left_signal": "_079_"},
                        ],
                        "exact_mismatch_samples": [
                            {
                                "cell_index": 272,
                                "left_cell_type": "HAxp5_ASAP7_75t_R",
                                "right_cell_type": "HAxp5_ASAP7_75t_R",
                                "left_instance": "_579_",
                                "right_instance": "_579_",
                                "left_ports": {"A": "_079_", "B": "_080_"},
                                "mapped_right_ports": {"A": "_080_", "B": "_079_"},
                                "same_value_multiset": True,
                                "known_commutative_port_swap": True,
                                "commutative_port_group": ["A", "B"],
                            }
                        ],
                    },
                },
            }
        ],
        "signal_component_alignment_summary": {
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
        "cell_port_drift_component_links": [
            {
                "drift_class": "different-value-multiset",
                "module": r"\$paramod$2e476bda300a1642fccc3c20eb78784624e104be\fifo1",
                "cell_index": 48,
                "cell_type": "INVx1_ASAP7_75t_R",
                "instance": "_355_",
                "changed_ports": {"A": ["_080_", "_079_"]},
                "component_index": 0,
                "component_changed_connections": 5,
                "component_left_signal_count": 3,
                "component_right_signal_count": 3,
                "component_shared_signal_count": 3,
                "component_same_signal_set": True,
                "component_same_cell_type_counts": True,
                "component_same_touch_signature_counts": True,
                "component_alignment_evaluated": True,
                "component_alignment_exact_mismatches": 2,
                "component_alignment_value_multiset_mismatches": 0,
                "component_alignment_known_commutative_exact_mismatches": 2,
                "component_alignment_commutative_normalized_mismatches": 0,
                "component_alignment_all_exact_mismatches_known_commutative": True,
                "component_alignment_same_after_commutative_normalization": True,
                "component_alignment_same_by_value_multiset": True,
                "component_signal_pairs": [
                    {
                        "module": r"\$paramod$2e476bda300a1642fccc3c20eb78784624e104be\fifo1",
                        "left_signal": "_080_",
                        "right_signal": "_079_",
                        "count": 2,
                    }
                ],
            }
        ],
        "left_module_count": 3,
        "right_module_count": 3,
        "left_total_instances": 37574,
        "right_total_instances": 37574,
        "first_diff": {
            "module": r"\$paramod$2e476bda300a1642fccc3c20eb78784624e104be\fifo1",
            "index": 48,
            "left_type": "INVx1_ASAP7_75t_R",
            "right_type": "INVx1_ASAP7_75t_R",
            "left_instance": "_355_",
            "right_instance": "_355_",
            "same_connection_multiset": False,
            "changed_ports": {"A": ["_080_", "_079_"]},
        },
    }
    mock_mem_observable = classify_result(mock_mem_result)
    if mock_mem_observable.outcome != "known-blocker-unchanged":
        raise AssertionError(f"known mock-memory observable baseline should classify as unchanged: {mock_mem_observable}")
    if "top-output equivalence" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory final equivalence evidence missing: {mock_mem_observable}")
    if "driver_sig=True" not in mock_mem_observable.message or "load_sig=False" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory signal signature evidence missing: {mock_mem_observable}")
    if "first signal component" not in mock_mem_observable.message or "same_set=True" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory signal component evidence missing: {mock_mem_observable}")
    if "cells=5/5" not in mock_mem_observable.message or "touch_sigs=True" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory signal component neighborhood missing: {mock_mem_observable}")
    if "multiset_align=True" not in mock_mem_observable.message or "multiset_mismatches=0" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory signal component alignment missing: {mock_mem_observable}")
    if "first_exact_mismatch=HAxp5_ASAP7_75t_R/HAxp5_ASAP7_75t_R same_values=True" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory signal component exact mismatch sample missing: {mock_mem_observable}")
    if "commutative=True group=A,B" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory commutative-port evidence missing: {mock_mem_observable}")
    if "commutative_exact=2 all_commutative=True" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory commutative alignment summary missing: {mock_mem_observable}")
    if "commutative_norm=0" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory commutative-normalized summary missing: {mock_mem_observable}")
    if "signal component alignment summary components=6 evaluated=6 unevaluated=0" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory component alignment summary missing: {mock_mem_observable}")
    if "non_commutative_exact=0 commutative_norm=0 all_commutative=True" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory non-commutative residual summary missing: {mock_mem_observable}")
    if "final Verilog same_shape=True" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory final Verilog shape evidence missing: {mock_mem_observable}")
    if "cell_port_drift comparable=37574 changed=9" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory cell-port drift summary missing: {mock_mem_observable}")
    if "same-value cell types: HAxp5_ASAP7_75t_R=5" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory same-value cell-port drift types missing: {mock_mem_observable}")
    if "different-value cell types: INVx1_ASAP7_75t_R=1" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory different-value cell-port drift types missing: {mock_mem_observable}")
    if "same-value changed port sets: HAxp5_ASAP7_75t_R(A,B)=5" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory same-value changed-port sets missing: {mock_mem_observable}")
    if "different-value changed port sets: INVx1_ASAP7_75t_R(A)=1" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory different-value changed-port sets missing: {mock_mem_observable}")
    if "DFFASRHQNx1_ASAP7_75t_R(QN)=1" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory different-value changed-port set was truncated: {mock_mem_observable}")
    if "first drift component link different-value-multiset INVx1_ASAP7_75t_R _355_" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory drift component link missing: {mock_mem_observable}")
    if "align=True exact=2 multiset=0 commutative_norm=0" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory drift component alignment missing: {mock_mem_observable}")
    if "consistent_rename=False" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory signal rename evidence missing: {mock_mem_observable}")
    if "first changed connection" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory changed-connection sample missing: {mock_mem_observable}")
    if "changed cell_types: HAxp5_ASAP7_75t_R=12" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory changed cell-type summary missing: {mock_mem_observable}")
    if "first signal context" not in mock_mem_observable.message:
        raise AssertionError(f"mock-memory signal context summary missing: {mock_mem_observable}")

    changed_shape_result = copy.deepcopy(mock_mem_result)
    changed_shape_result["final_verilog_shape"]["signal_component_alignment_summary"][
        "non_commutative_exact_mismatched_cells"
    ] = 1
    changed_shape = classify_result(changed_shape_result)
    if changed_shape.outcome != "expected-different-new-shape":
        raise AssertionError(f"changed mock-memory residual summary should be called out: {changed_shape}")

    changed_result = dict(mock_mem_result)
    changed_result["direct_area"] = "1.000000"
    changed = classify_result(changed_result)
    if changed.outcome != "expected-different-new-shape":
        raise AssertionError(f"changed known blocker should be called out: {changed}")

    equivalent_result = dict(normal_result)
    equivalent_result["name"] = "unbaselined-equivalent"
    equivalent_result.update({"expect": "same", "equivalent": True})
    equivalent_result["artifacts"] = [
        {
            "artifact": "1_2_yosys.v",
            "direct_sha256": "abc",
            "tcl_compatible_sha256": "abc",
            "same": True,
        }
    ]
    equivalent = classify_result(equivalent_result)
    if equivalent.outcome != "equivalent":
        raise AssertionError(f"equivalent branch should classify as equivalent: {equivalent}")

    retime_result = {
        "name": "gcd-retime",
        "expect": "same",
        "passed": True,
        "equivalent": True,
        "work_home": "probe/gcd-retime",
        "direct_area": "604.618000",
        "tcl_compatible_area": "604.618000",
        "artifacts": [
            {
                "artifact": "1_2_yosys.v",
                "direct_sha256": "3cc5377f42cccc9104596f0eecd62acb7bac03dfc317756a07d7efe8a1c40b45",
                "tcl_compatible_sha256": "3cc5377f42cccc9104596f0eecd62acb7bac03dfc317756a07d7efe8a1c40b45",
                "same": True,
            }
        ],
    }
    retime = classify_result(retime_result)
    if retime.outcome != "known-equivalent-unchanged":
        raise AssertionError(f"known gcd-retime baseline should classify as unchanged equivalent: {retime}")

    retime_changed_result = dict(retime_result)
    retime_changed_result["artifacts"] = [
        {
            "artifact": "1_2_yosys.v",
            "direct_sha256": "abc",
            "tcl_compatible_sha256": "abc",
            "same": True,
        }
    ]
    retime_changed = classify_result(retime_changed_result)
    if retime_changed.outcome != "equivalent-new-shape":
        raise AssertionError(f"changed known-equivalent baseline should be called out: {retime_changed}")
    if _expectation_ok([retime_changed], "stable"):
        raise AssertionError("stable expectation should reject changed known-equivalent baselines")

    unbaselined_different_result = dict(normal_result)
    unbaselined_different_result.update(
        {
            "name": "unbaselined-different",
            "expect": "different",
            "equivalent": False,
            "direct_area": "1.000000",
            "tcl_compatible_area": "2.000000",
            "artifacts": [
                {
                    "artifact": "1_2_yosys.v",
                    "direct_sha256": "abc",
                    "tcl_compatible_sha256": "def",
                    "same": False,
                }
            ],
        }
    )
    unbaselined_different = classify_result(unbaselined_different_result)
    if unbaselined_different.outcome != "expected-different-unbaselined":
        raise AssertionError(f"unknown expected-different should remain visible: {unbaselined_different}")
    if _expectation_ok([unbaselined_different], "stable"):
        raise AssertionError("stable expectation should reject unbaselined expected-different results")
    if not _expectation_ok([unbaselined_different], "no-regression"):
        raise AssertionError("no-regression expectation should allow unbaselined expected-different results")


def _check_yosys_direct_observable_gate_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_direct_observable_gate.py"
    _require_text(tool, "ObservableGateResult")
    _require_text(tool, "observable-equivalent-text-different")
    _require_text(tool, "signal_component_alignment_summary")
    _require_text(tool, "non_commutative_exact_mismatched_cells")
    _require_text(tool, "value_multiset_mismatched_cells")
    _require_text(tool, "commutative_normalized_mismatched_cells")
    _require_text(tool, "--summary-json")
    _require_text(tool, "--scenario")
    _require_text(tool, "--refresh-missing-evidence")
    _require_text(tool, "refreshed_from_work_home")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    base = {
        "name": "asap7-mock-cpu-mock-mem",
        "equivalent": False,
        "direct_area": "6280.203780",
        "tcl_compatible_area": "6280.203780",
        "artifacts": [
            {
                "artifact": "1_2_yosys.v",
                "direct_sha256": "direct-sha",
                "tcl_compatible_sha256": "tcl-sha",
                "same": False,
            }
        ],
        "final_equivalence": {
            "observable_output_equivalence": True,
            "full_equivalence": False,
            "unproven_outputs": 0,
            "unproven_internal": 15,
        },
        "final_verilog_shape": {
            "same_shape": True,
            "same_type_order_by_module": True,
            "same_port_connections_by_order": False,
            "signal_component_alignment_summary": {
                "component_count": 6,
                "evaluated_component_count": 6,
                "unevaluated_component_count": 0,
                "exact_mismatched_cells": 7,
                "value_multiset_mismatched_cells": 0,
                "known_commutative_exact_mismatched_cells": 7,
                "non_commutative_exact_mismatched_cells": 0,
                "commutative_normalized_mismatched_cells": 0,
                "all_evaluated_exact_mismatches_known_commutative": True,
                "all_evaluated_same_after_commutative_normalization": True,
                "all_evaluated_same_by_cell_value_multiset": True,
            },
        },
    }
    ok = check_observable_result(copy.deepcopy(base))
    if not ok.passed or ok.status != "observable-equivalent-text-different":
        raise AssertionError(f"observable gate should accept known commutative residual: {ok}")
    refreshed = check_observable_result(copy.deepcopy(base), refreshed_from_work_home=True)
    if not refreshed.passed or not refreshed.refreshed_from_work_home:
        raise AssertionError(f"observable gate should preserve refreshed marker: {refreshed}")

    missing_shape = copy.deepcopy(base)
    missing_shape["final_verilog_shape"].pop("signal_component_alignment_summary")
    missing = check_observable_result(missing_shape)
    if missing.passed or not any("missing signal_component_alignment_summary" in reason for reason in missing.reasons):
        raise AssertionError(f"observable gate should reject missing alignment evidence: {missing}")

    non_commutative = copy.deepcopy(base)
    summary = non_commutative["final_verilog_shape"]["signal_component_alignment_summary"]
    summary["non_commutative_exact_mismatched_cells"] = 1
    summary["known_commutative_exact_mismatched_cells"] = 6
    summary["all_evaluated_exact_mismatches_known_commutative"] = False
    changed = check_observable_result(non_commutative)
    if changed.passed or not any("non-commutative" in reason for reason in changed.reasons):
        raise AssertionError(f"observable gate should reject new non-commutative residual: {changed}")

    commutative_normalized = copy.deepcopy(base)
    summary = commutative_normalized["final_verilog_shape"]["signal_component_alignment_summary"]
    summary["commutative_normalized_mismatched_cells"] = 1
    summary["all_evaluated_same_after_commutative_normalization"] = False
    changed = check_observable_result(commutative_normalized)
    if changed.passed or not any("commutative-normalized" in reason for reason in changed.reasons):
        raise AssertionError(f"observable gate should reject commutative-normalized residual: {changed}")


def _check_yosys_final_equiv_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_final_equiv_check.py"
    _require_text(tool, "run_final_equiv_check")
    _require_text(tool, "equiv_make gold gate equiv")
    _require_text(tool, "equiv_simple -seq")
    _require_text(tool, "equiv_induct -seq")
    _require_text(tool, "observable_output_equivalence")
    _require_text(tool, "--expect")
    _require_text(tool, "--timeout-seconds")
    _require_text(tool, 'log_path.open("w")')
    _require_text(tool, "timed_out")
    _require_text(tool, "tools/install/yosys/bin/yosys")
    _forbid_text(tool, "stdout=subprocess.PIPE")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    with tempfile.TemporaryDirectory() as tmp:
        netlist = Path(tmp) / "top.v"
        netlist.write_text(
            "module top(y, bus, a);\n"
            "  output y;\n"
            "  output [1:0] bus;\n"
            "  input a;\n"
            "endmodule\n"
        )
        outputs = _top_outputs(netlist, "top")
    if outputs != {"y", "bus"}:
        raise AssertionError(f"bad final equivalence top-output parser: {outputs}")

    log = (
        "  Of those cells 12 are proven and 2 are unproven.\n"
        "  Unproven $equiv $x: \\fifo._1_.A_gold \\fifo._1_.A_gate\n"
        "  Unproven $equiv $y: \\bus [0] \\bus_gate [0]\n"
    )
    if _equiv_counts(log) != (12, 2):
        raise AssertionError("bad final equivalence count parser")
    if _unproven_signals(log) != ["\\fifo._1_.A_gold", "\\bus"]:
        raise AssertionError("bad final equivalence unproven-signal parser")
    if _signal_base("\\bus [0]") != "bus":
        raise AssertionError("bad final equivalence signal-base parser")


def _check_yosys_verilog_netlist_compare_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_verilog_netlist_compare.py"
    _require_text(tool, "compare_verilog_netlists")
    _require_text(tool, "same_shape")
    _require_text(tool, "same_connection_multiset")
    _require_text(tool, "--expect")
    _require_text(tool, "same-shape")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        left = tmp_path / "left.v"
        right = tmp_path / "right.v"
        left.write_text(
            "module top(input a, input b, output y);\n"
            "  wire _000_;\n"
            "  INV_X1 _001_ (.A(a), .Y(_000_));\n"
            "  HA_X1 _002_ (.A(_000_), .B(b), .S(y));\n"
            "endmodule\n"
        )
        right.write_text(
            "module top(input a, input b, output y);\n"
            "  wire _010_;\n"
            "  INV_X1 _011_ (.A(a), .Y(_010_));\n"
            "  HA_X1 _012_ (.B(b), .A(_010_), .S(y));\n"
            "endmodule\n"
        )
        summary = compare_verilog_netlists(left, right)
        if not summary.same_shape:
            raise AssertionError(f"Verilog netlist compare should classify same cell shape: {summary}")
        if not summary.same_type_order_by_module:
            raise AssertionError(f"Verilog netlist compare should preserve type order: {summary}")
        if summary.same_instance_order_by_module:
            raise AssertionError(f"Verilog netlist compare should detect instance-name drift: {summary}")
        if summary.same_port_connections_by_order:
            raise AssertionError(f"Verilog netlist compare should detect connection drift: {summary}")
        first = summary.first_cell_diff
        if not first or first.module != "top" or first.index != 0:
            raise AssertionError(f"unexpected first Verilog cell diff: {first}")
        if not first.port_diff or first.port_diff.same_connection_multiset:
            raise AssertionError(f"first diff should show renamed connection, not only port swap: {first}")
        if not summary.signal_rename.consistent_signal_rename:
            raise AssertionError(f"consistent net rename should be classified as consistent: {summary.signal_rename}")
        if summary.signal_rename.left_conflict_count != 0 or summary.signal_rename.right_conflict_count != 0:
            raise AssertionError(f"consistent net rename should not report conflicts: {summary.signal_rename}")
        if not summary.signal_rename.changed_connection_samples:
            raise AssertionError(f"changed connection samples should be recorded: {summary.signal_rename}")
        sample = summary.signal_rename.changed_connection_samples[0]
        if sample.instance != "_001_" or sample.port != "Y":
            raise AssertionError(f"unexpected changed connection sample: {sample}")
        cell_type_counts = {item.name: item.count for item in summary.signal_rename.changed_cell_types}
        if cell_type_counts.get("INV_X1") != 1 or cell_type_counts.get("HA_X1") != 1:
            raise AssertionError(f"bad changed cell-type aggregation: {summary.signal_rename.changed_cell_types}")
        contexts = summary.signal_rename.changed_signal_contexts
        if not contexts:
            raise AssertionError("changed signal contexts should be recorded")
        components = summary.signal_rename.changed_signal_components
        if not components:
            raise AssertionError("changed signal components should be recorded")
        if components[0].changed_connections != 2 or components[0].same_signal_set:
            raise AssertionError(f"plain rename component should not be a same-name set: {components[0]}")
        if (
            components[0].neighborhood.left_cell_count != 2
            or components[0].neighborhood.right_cell_count != 2
            or not components[0].neighborhood.same_cell_type_counts
            or not components[0].neighborhood.same_touch_signature_counts
            or components[0].neighborhood.alignment.evaluated
        ):
            raise AssertionError(f"bad plain rename neighborhood: {components[0].neighborhood}")
        first_context = contexts[0]
        if first_context.left.driver_count != 1 or first_context.left.load_count != 1:
            raise AssertionError(f"bad left signal context: {first_context.left}")
        if first_context.right.driver_count != 1 or first_context.right.load_count != 1:
            raise AssertionError(f"bad right signal context: {first_context.right}")
        if not first_context.same_driver_signatures or not first_context.same_load_signatures:
            raise AssertionError(f"consistent net rename should preserve connectivity signatures: {first_context}")
        left_driver_signatures = {item.name: item.count for item in first_context.left_driver_signatures}
        right_driver_signatures = {item.name: item.count for item in first_context.right_driver_signatures}
        left_load_signatures = {item.name: item.count for item in first_context.left_load_signatures}
        right_load_signatures = {item.name: item.count for item in first_context.right_load_signatures}
        if left_driver_signatures != {"INV_X1.Y": 1} or right_driver_signatures != {"INV_X1.Y": 1}:
            raise AssertionError(f"bad driver signatures: {first_context}")
        if left_load_signatures != {"HA_X1.A": 1} or right_load_signatures != {"HA_X1.A": 1}:
            raise AssertionError(f"bad load signatures: {first_context}")

        swapped_left = tmp_path / "swapped_left.v"
        swapped_right = tmp_path / "swapped_right.v"
        swapped_left.write_text(
            "module top(input a, input b, output y);\n"
            "  HA_X1 _001_ (.A(a), .B(b), .S(y));\n"
            "endmodule\n"
        )
        swapped_right.write_text(
            "module top(input a, input b, output y);\n"
            "  HA_X1 _001_ (.A(b), .B(a), .S(y));\n"
            "endmodule\n"
        )
        swapped = compare_verilog_netlists(swapped_left, swapped_right)
        if not swapped.first_cell_diff or not swapped.first_cell_diff.port_diff:
            raise AssertionError(f"Verilog netlist compare should report port diff: {swapped}")
        if not swapped.first_cell_diff.port_diff.same_connection_multiset:
            raise AssertionError(f"Verilog netlist compare should notice symmetric port swap: {swapped}")
        if not swapped.signal_rename.consistent_signal_rename:
            raise AssertionError(f"symmetric two-net port swap should be a consistent rename map: {swapped.signal_rename}")
        if not swapped.signal_rename.changed_signal_components:
            raise AssertionError(f"symmetric port swap should have a signal component: {swapped.signal_rename}")
        swapped_component = swapped.signal_rename.changed_signal_components[0]
        if (
            swapped_component.changed_connections != 2
            or not swapped_component.same_signal_set
            or swapped_component.shared_signal_count != 2
        ):
            raise AssertionError(f"bad symmetric port-swap component: {swapped_component}")
        if (
            swapped_component.neighborhood.left_cell_count != 1
            or swapped_component.neighborhood.right_cell_count != 1
            or not swapped_component.neighborhood.same_touch_signature_counts
            or swapped_component.neighborhood.alignment.exact_mismatched_cells != 0
            or swapped_component.neighborhood.alignment.value_multiset_mismatched_cells != 0
        ):
            raise AssertionError(f"bad symmetric port-swap neighborhood: {swapped_component.neighborhood}")

        conflict_left = tmp_path / "conflict_left.v"
        conflict_right = tmp_path / "conflict_right.v"
        conflict_left.write_text(
            "module top(input a, output y1, output y2);\n"
            "  BUF_X1 _001_ (.A(a), .Y(y1));\n"
            "  BUF_X1 _002_ (.A(a), .Y(y2));\n"
            "endmodule\n"
        )
        conflict_right.write_text(
            "module top(input a, input b, output y1, output y2);\n"
            "  BUF_X1 _001_ (.A(a), .Y(y1));\n"
            "  BUF_X1 _002_ (.A(b), .Y(y2));\n"
            "endmodule\n"
        )
        conflict = compare_verilog_netlists(conflict_left, conflict_right)
        if conflict.signal_rename.consistent_signal_rename:
            raise AssertionError(f"conflicting rename map should not be consistent: {conflict.signal_rename}")
        if conflict.signal_rename.left_conflict_count != 1:
            raise AssertionError(f"conflicting rename map should report one left conflict: {conflict.signal_rename}")


def _check_yosys_direct_complex_risk_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_direct_complex_risk.py"
    _require_text(tool, "assess_complex_risk")
    _require_text(tool, "equivalence-timeout")
    _require_text(tool, "--expect")
    _require_text(tool, "byte-identical")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        same_left = tmp_path / "same_left.v"
        same_right = tmp_path / "same_right.v"
        same_left.write_text(
            "module top(input a, output y);\n"
            "  BUF_X1 _001_ (.A(a), .Y(y));\n"
            "endmodule\n"
        )
        same_right.write_text(same_left.read_text())
        same_json = tmp_path / "same.json"
        same_json.write_text(json.dumps(asdict(compare_verilog_netlists(same_left, same_right))))
        same_summary = assess_complex_risk(comparison_json=same_json, name="same")
        if same_summary.status != "byte-identical" or same_summary.risk:
            raise AssertionError(f"identical netlists should not be a complex direct risk: {same_summary}")

        diff_left = tmp_path / "diff_left.v"
        diff_right = tmp_path / "diff_right.v"
        diff_left.write_text(
            "module top(input a, input b, output y);\n"
            "  BUF_X1 _001_ (.A(a), .Y(y));\n"
            "endmodule\n"
        )
        diff_right.write_text(
            "module top(input a, input b, output y);\n"
            "  INV_X1 _001_ (.A(a), .Y(_000_));\n"
            "  BUF_X1 _002_ (.A(_000_), .Y(y));\n"
            "endmodule\n"
        )
        diff_json = tmp_path / "diff.json"
        diff_json.write_text(json.dumps(asdict(compare_verilog_netlists(diff_left, diff_right))))
        equiv_log = tmp_path / "final_equiv.log"
        equiv_log.write_text("[orfs-yosys-final-equiv] timed out after 1.0 seconds\n")
        diff_summary = assess_complex_risk(
            comparison_json=diff_json,
            final_equivalence_log=equiv_log,
            name="timeout",
        )
        if diff_summary.status != "equivalence-timeout" or not diff_summary.risk:
            raise AssertionError(f"timeout structural diff should be a complex direct risk: {diff_summary}")
        if diff_summary.left_instances != 1 or diff_summary.right_instances != 2 or diff_summary.instance_delta != -1:
            raise AssertionError(f"bad instance delta in complex risk summary: {diff_summary}")
        if not diff_summary.final_equivalence_timed_out:
            raise AssertionError(f"complex risk summary should record final equivalence timeout: {diff_summary}")


def _check_yosys_direct_coverage_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_direct_coverage.py"
    _require_text(tool, "referenced_yosys_tcl_files")
    _require_text(tool, "config_mks")
    _require_text(tool, "direct_stage_for_script")
    _require_text(tool, "direct_unavailable_reason")
    _require_text(tool, "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH")
    _require_text(tool, "missing-wrapper")
    _require_text(tool, "tcl-compatible-wrapper")
    _require_text(tool, "direct-covered-helper")
    _require_text(tool, "_direct_covered_helper")
    _require_text(tool, "direct-stage")
    _require_text(tool, "DirectModuleCoverage")
    _require_text(tool, "ConfigKnobSummary")
    _require_text(tool, "config direct-synth knob scan")
    _require_text(tool, "unknown_canonicalize_tcl_configs")
    _require_text(tool, "direct_modules")
    _require_text(tool, "_direct_module_coverage")
    _require_text(tool, "Direct pyosys implementation modules")
    _require_text(tool, "direct_runtime.py")
    _require_text(tool, "direct_synth.py")
    _require_text(tool, "yosys_ab_compare.py")
    _require_text(tool, "yosys_direct_outcome.py")
    _require_text(tool, "yosys_final_equiv_check.py")
    _require_text(tool, "yosys_verilog_netlist_compare.py")
    _require_text(tool, "yosys_direct_complex_risk.py")
    _require_text(tool, "yosys_direct_synth_audit.py")
    _require_text(tool, "yosys_direct_branch_coverage.py")
    _require_text(tool, "yosys_direct_readiness.py")
    _require_text(tool, "yosys_techmap_source_audit.py")
    _require_text(tool, "yosys_blif_compare.py")
    _require_text(tool, "yosys_xtrace_state_compare.py")
    _require_text(tool, "smoke_test.py")
    _require_text(tool, "--strict")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")


def _check_yosys_direct_synth_audit_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_direct_synth_audit.py"
    _require_text(tool, "SynthAuditSpec")
    _require_text(tool, "canonicalize source/hierarchy/write_rtlil")
    _require_text(tool, "repeatable canonical RTLIL src cleanup")
    _require_text(tool, "synth -run range expansion")
    _require_text(tool, "wrapped and swapped arithmetic operators")
    _require_text(tool, "second fine replay trace and noabc path")
    _require_text(tool, "ABC args, constraint file, and debug flags")
    _require_text(tool, "tcl-compatible-fallback")
    _require_text(tool, "python-stage")
    _require_text(tool, "audit_synth_coverage")
    _require_text(tool, "missing_evidence_items")
    _require_text(tool, "--strict")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")
    report = audit_synth_coverage()
    missing = missing_evidence_items(report)
    if missing:
        details = "\n".join(
            f"{item.name}: Tcl missing={item.tcl_missing}, Python missing={item.python_missing}"
            for item in missing
        )
        raise AssertionError(f"Yosys direct synth audit has missing evidence:\n{details}")


def _check_yosys_direct_branch_coverage_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_direct_branch_coverage.py"
    _require_text(tool, "BranchCoverageItem")
    _require_text(tool, "branch_coverage")
    _require_text(tool, "unknown_regression_tags")
    _require_text(tool, "missing_source_evidence")
    _require_text(tool, "direct_source_without_regression")
    _require_text(tool, "a/b-covered")
    _require_text(tool, "source-only")
    _require_text(tool, "not-direct-a/b")
    _require_text(tool, "--strict")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")
    report = branch_coverage()
    if report.unknown_regression_tags:
        raise AssertionError(f"Yosys direct branch coverage has unknown tags: {report.unknown_regression_tags}")
    if report.missing_source_evidence:
        raise AssertionError(f"Yosys direct branch coverage has missing source evidence: {report.missing_source_evidence}")
    if report.direct_source_without_regression:
        raise AssertionError(
            "Yosys direct branch coverage has direct items without A/B evidence: "
            f"{report.direct_source_without_regression}"
        )
    covered = {item.name for item in report.items if item.regression_status == "a/b-covered"}
    for required in (
        "keep modules and hierarchy separator",
        "mock large memories and mem.json",
        "retime branch",
        "wrapped and swapped arithmetic operators",
        "slang frontend",
    ):
        if required not in covered:
            raise AssertionError(f"Yosys direct branch coverage lacks A/B evidence for {required}")


def _check_yosys_direct_tcl_mapping_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_direct_tcl_mapping.py"
    _require_text(tool, "TclToPythonMapping")
    _require_text(tool, "flow/scripts/synth.tcl")
    _require_text(tool, "flow/scripts/synth_preamble.tcl")
    _require_text(tool, "flow/scripts/synth_wrap_operators.tcl")
    _require_text(tool, "flow/scripts/synth_stdcells.tcl")
    _require_text(tool, "flow/scripts/synth_canonicalize.tcl")
    _require_text(tool, "asap7-mock-cpu-mock-mem")
    _require_text(tool, "missing_mapping_evidence")
    _require_text(tool, "--strict")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")
    if len(MAPPINGS) < 20:
        raise AssertionError(f"expected detailed synth Tcl mapping coverage, got {len(MAPPINGS)} items")
    missing = missing_mapping_evidence()
    if missing:
        raise AssertionError("Yosys direct Tcl mapping evidence is missing:\n" + "\n".join(missing))


def _check_yosys_direct_readiness_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_direct_readiness.py"
    _require_text(tool, "ReadinessCheck")
    _require_text(tool, "ReadinessBlocker")
    _require_text(tool, "blockers")
    _require_text(tool, "next_step")
    _require_text(tool, "_default_ready_next_step")
    _require_text(tool, "_complex_risk_next_step")
    _require_text(tool, "readiness_report")
    _require_text(tool, "direct pyosys coverage")
    _require_text(tool, "synth Tcl source audit")
    _require_text(tool, "synth branch coverage")
    _require_text(tool, "synth Tcl-to-Python mapping")
    _require_text(tool, "existing regression outcome")
    _require_text(tool, "observable byte-different gate")
    _require_text(tool, "config_knobs=")
    _require_text(tool, "unknown canonicalize Tcl hook config")
    _require_text(tool, "--summary-json")
    _require_text(tool, "--allow-partial-summary")
    _require_text(tool, "--complex-risk-json")
    _require_text(tool, "--auto-complex-risk")
    _require_text(tool, "--complex-risk-policy")
    _require_text(tool, "observable-ready")
    _require_text(tool, "default-ready")
    _require_text(tool, "default-ready blocker")
    _require_text(tool, "missing scenario")
    _require_text(tool, "--observable-refresh-missing-evidence")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")
    report = readiness_report(
        types.SimpleNamespace(
            summary_json=None,
            outcome_expect="stable",
            observable_select=[],
            observable_refresh_missing_evidence=False,
            complex_risk_json=[],
            auto_complex_risk=False,
            complex_risk_policy="auto",
        )
    )
    if not report.passed:
        raise AssertionError(f"Yosys direct readiness source gate failed: {report}")
    if report.blockers:
        raise AssertionError(f"source-only readiness should not report blockers without evidence: {report.blockers}")
    names = {item.name for item in report.checks}
    required = {
        "direct pyosys coverage",
        "synth Tcl source audit",
        "synth branch coverage",
        "synth Tcl-to-Python mapping",
        "existing regression outcome",
        "observable byte-different gate",
        "complex direct-synth risk evidence",
    }
    if required - names:
        raise AssertionError(f"Yosys direct readiness missing checks: {required - names}")

    with tempfile.TemporaryDirectory() as tmp:
        risk_path = Path(tmp) / "complex_risk.json"
        risk_path.write_text(
            json.dumps(
                {
                    "name": "complex-probe",
                    "status": "structural-different",
                    "risk": True,
                    "left_instances": 2,
                    "right_instances": 3,
                    "changed_connections": 4,
                    "reasons": ["mapped netlists differ structurally"],
                }
            )
        )
        report_only = _complex_risk_check([risk_path], policy="report")
        if not report_only.passed or report_only.status != "reported-risk":
            raise AssertionError(f"complex risk report mode should pass while reporting risk: {report_only}")
        no_risk = _complex_risk_check([risk_path], policy="no-risk")
        if no_risk.passed or not any("complex-probe: structural-different" in item for item in no_risk.details):
            raise AssertionError(f"complex risk no-risk policy should fail and name the probe: {no_risk}")
        if _effective_complex_risk_policy(types.SimpleNamespace(complex_risk_policy="auto", outcome_expect="stable")) != "report":
            raise AssertionError("complex-risk auto policy should report for stable readiness")
        if (
            _effective_complex_risk_policy(
                types.SimpleNamespace(complex_risk_policy="auto", outcome_expect="observable-ready")
            )
            != "report"
        ):
            raise AssertionError("complex-risk auto policy should report for observable readiness")
        if (
            _effective_complex_risk_policy(
                types.SimpleNamespace(complex_risk_policy="auto", outcome_expect="default-ready")
            )
            != "no-risk"
        ):
            raise AssertionError("complex-risk auto policy should hard-fail for default-ready readiness")
        auto_root = Path(tmp) / "auto"
        auto_path = auto_root / "orfs_pyosys_ab_probe" / "complex_risk.json"
        auto_path.parent.mkdir(parents=True)
        auto_path.write_text(risk_path.read_text())
        if _auto_complex_risk_paths(auto_root) != [auto_path]:
            raise AssertionError("readiness auto complex-risk discovery did not find the expected probe")
        risk_blockers = _complex_risk_blockers([risk_path])
        if len(risk_blockers) != 1 or risk_blockers[0].category != "complex-direct-synth-risk":
            raise AssertionError(f"complex risk blocker summary missing risk probe: {risk_blockers}")
        if not risk_blockers[0].next_step:
            raise AssertionError(f"complex risk blocker summary should include a next step: {risk_blockers}")

    gcd_sha = "90b09ace27193a491e5081db6094eaa6b58cdfea867c8647dbd7cd0832d6376b"
    partial_summary = [
        {
            "name": "gcd-normal",
            "expect": "same",
            "passed": True,
            "equivalent": True,
            "direct_area": "641.060000",
            "tcl_compatible_area": "641.060000",
            "artifacts": [
                {
                    "artifact": "1_2_yosys.v",
                    "direct_sha256": gcd_sha,
                    "tcl_compatible_sha256": gcd_sha,
                    "same": True,
                }
            ],
        }
    ]
    partial = _outcome_check(partial_summary, "stable")
    if partial.passed or not any("missing scenario" in detail for detail in partial.details):
        raise AssertionError(f"readiness should reject partial curated matrix summaries: {partial}")
    allowed_partial = _outcome_check(partial_summary, "stable", allow_partial_summary=True)
    if not allowed_partial.passed:
        raise AssertionError(f"readiness should allow partial summaries only when explicitly requested: {allowed_partial}")
    unknown_summary = copy.deepcopy(partial_summary)
    unknown_summary[0]["name"] = "not-a-curated-scenario"
    unknown_partial = _outcome_check(unknown_summary, "stable", allow_partial_summary=True)
    if unknown_partial.passed or not any("unknown scenario" in detail for detail in unknown_partial.details):
        raise AssertionError(f"readiness should reject unknown scenarios even in partial mode: {unknown_partial}")

    blocker_summary = [
        {
            "name": "asap7-mock-cpu-mock-mem",
            "expect": "different",
            "passed": True,
            "equivalent": False,
            "direct_area": "6280.203780",
            "tcl_compatible_area": "6280.203780",
            "artifacts": [
                {
                    "artifact": "1_2_yosys.v",
                    "direct_sha256": "33b7a0f8787d8d1ff493a167e731a099da8b51479b93278467643f4d4358297d",
                    "tcl_compatible_sha256": "8f31a68a4a2e7225938575273baef7f3eddb320a1554422dd95429a16c73999d",
                    "same": False,
                }
            ],
        }
    ]
    fixed = _outcome_check(blocker_summary, "fixed", allow_partial_summary=True)
    if fixed.passed:
        raise AssertionError(f"readiness fixed mode should fail on byte-different blocker: {fixed}")
    if not any("not fixed: asap7-mock-cpu-mock-mem" in detail for detail in fixed.details):
        raise AssertionError(f"readiness fixed mode should name the byte-different blocker: {fixed.details}")
    default_ready = _outcome_check(blocker_summary, "default-ready", allow_partial_summary=True)
    if default_ready.passed:
        raise AssertionError(f"readiness default-ready mode should fail on byte-different blocker: {default_ready}")
    if not any("default-ready blocker: asap7-mock-cpu-mock-mem" in detail for detail in default_ready.details):
        raise AssertionError(
            f"readiness default-ready mode should name the byte-different blocker: {default_ready.details}"
        )
    default_blockers = _default_ready_blockers(blocker_summary)
    if (
        len(default_blockers) != 1
        or default_blockers[0].category != "direct-pyosys-default-ready"
        or default_blockers[0].name != "asap7-mock-cpu-mock-mem"
    ):
        raise AssertionError(f"default-ready blocker summary should name mock memory: {default_blockers}")
    if not default_blockers[0].next_step or "byte" not in default_blockers[0].next_step:
        raise AssertionError(f"default-ready blocker summary should include a byte-identity next step: {default_blockers}")
    observable_blocker_summary = copy.deepcopy(blocker_summary)
    observable_blocker_summary[0]["final_verilog_shape"] = {
        "signal_component_alignment_summary": KNOWN_OUTCOMES[
            "asap7-mock-cpu-mock-mem"
        ].final_verilog_alignment_summary
    }
    observable_ready = _outcome_check(observable_blocker_summary, "observable-ready", allow_partial_summary=True)
    if not observable_ready.passed:
        raise AssertionError(
            "readiness observable-ready outcome check should accept the stable known blocker "
            f"baseline before the separate observable gate: {observable_ready}"
        )
    if not any("observable byte-different gate" in detail for detail in observable_ready.details):
        raise AssertionError(f"observable-ready details should point to the observable gate: {observable_ready.details}")

    rejected_summary = [
        {
            "name": "gcd-stable-techmap",
            "expect": "different",
            "passed": True,
            "equivalent": False,
            "direct_area": "658.084000",
            "tcl_compatible_area": "641.060000",
            "artifacts": [
                {
                    "artifact": "1_2_yosys.v",
                    "direct_sha256": "75e5dec62f9c016fc45793d49f1a64667b77bf2026b539ad9449813a6b049a61",
                    "tcl_compatible_sha256": "90b09ace27193a491e5081db6094eaa6b58cdfea867c8647dbd7cd0832d6376b",
                    "same": False,
                }
            ],
            "techmap_order": {
                "all_blocks_same": False,
                "first_different_block": 0,
                "first_type_diff_index": 0,
                "direct_type": "$and",
                "tcl_compatible_type": "$reduce_or",
            },
        }
    ]
    rejected_default_ready = _outcome_check(rejected_summary, "default-ready", allow_partial_summary=True)
    if not rejected_default_ready.passed:
        raise AssertionError(
            "readiness default-ready mode should allow rejected diagnostics "
            f"when no real blocker is present: {rejected_default_ready}"
        )
    rejected_observable_ready = _outcome_check(rejected_summary, "observable-ready", allow_partial_summary=True)
    if not rejected_observable_ready.passed:
        raise AssertionError(
            "readiness observable-ready mode should allow rejected diagnostics "
            f"when no real blocker is present: {rejected_observable_ready}"
        )


def _check_yosys_rtlil_order_compare_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_rtlil_order_compare.py"
    _require_text(tool, "compare_rtlil_order")
    _require_text(tool, "same_type_counts")
    _require_text(tool, "same_type_order")
    _require_text(tool, "order_only_difference")
    _require_text(tool, "same_autoidx")
    _require_text(tool, "--expect")
    _require_text(tool, "order-only")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        left = tmp_path / "left.rtlil"
        right = tmp_path / "right.rtlil"
        left.write_text("autoidx 12\nmodule \\m\n  wire $auto$w$1\n  cell $and $auto$c$1\n  end\nend\n")
        right.write_text("autoidx 12\nmodule \\m\n  wire $auto$w$2\n  cell $or $auto$c$2\n  end\nend\n")
        summary = compare_rtlil_order(left, right)
        if not summary.same_autoidx or summary.left_autoidx != 12 or summary.right_autoidx != 12:
            raise AssertionError(f"bad RTLIL autoidx comparison: {summary}")
        if summary.auto_cells.left_only_total != 1 or summary.auto_cells.right_only_total != 1:
            raise AssertionError(f"bad RTLIL auto-cell multiset comparison: {summary}")
        if summary.auto_wires.left_only_total != 1 or summary.auto_wires.right_only_total != 1:
            raise AssertionError(f"bad RTLIL auto-wire multiset comparison: {summary}")


def _check_yosys_blif_compare_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_blif_compare.py"
    _require_text(tool, "compare_blif")
    _require_text(tool, "order_or_name_only")
    _require_text(tool, "signature_counts")
    _require_text(tool, "--expect")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        left = tmp_path / "left.blif"
        right = tmp_path / "right.blif"
        left.write_text(
            ".model m\n"
            ".inputs a b c\n"
            ".outputs y z\n"
            ".names a b y\n"
            "11 1\n"
            ".names b c z\n"
            "1- 1\n"
            "-1 1\n"
            ".end\n"
        )
        right.write_text(
            ".model m\n"
            ".inputs c b a\n"
            ".outputs z y\n"
            ".names b c z\n"
            "1- 1\n"
            "-1 1\n"
            ".names a b y\n"
            "11 1\n"
            ".end\n"
        )
        summary = compare_blif(left, right)
        if not summary.order_or_name_only:
            raise AssertionError(f"BLIF compare should classify same-shape reorder: {summary}")
        if summary.same_node_signatures_order:
            raise AssertionError(f"BLIF compare should detect node order difference: {summary}")
        if summary.left.node_count != 2 or summary.right.node_count != 2:
            raise AssertionError(f"BLIF compare should count .names nodes: {summary}")


def _check_yosys_techmap_log_compare_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_techmap_log_compare.py"
    _require_text(tool, "compare_techmap_logs")
    _require_text(tool, "parse_techmap_blocks")
    _require_text(tool, "Using extmapper")
    _require_text(tool, "Using template")
    _require_text(tool, "first_different_block")
    _require_text(tool, "--all-blocks")
    _require_text(tool, "--expect")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        left = tmp_path / "left.log"
        right = tmp_path / "right.log"
        left.write_text(
            "1. Executing TECHMAP pass (map to technology primitives).\n"
            "Using extmapper simplemap for cells of type $and.\n"
            "No more expansions possible.\n"
            "2. Executing TECHMAP pass (map to technology primitives).\n"
            "Using extmapper simplemap for cells of type $not.\n"
            "Using extmapper simplemap for cells of type $pos.\n"
            "Using template $paramod\\_90_fa for cells of type $fa.\n"
            "No more expansions possible.\n"
        )
        right.write_text(
            "1. Executing TECHMAP pass (map to technology primitives).\n"
            "Using extmapper simplemap for cells of type $and.\n"
            "No more expansions possible.\n"
            "2. Executing TECHMAP pass (map to technology primitives).\n"
            "Using extmapper simplemap for cells of type $not.\n"
            "Using template $paramod\\_90_fa for cells of type $fa.\n"
            "Using extmapper simplemap for cells of type $pos.\n"
            "No more expansions possible.\n"
        )
        summary = compare_techmap_logs(left, right)
        if summary.has_difference:
            raise AssertionError("default selected block should remain identical")
        if summary.all_use_tuples_same:
            raise AssertionError("all-block comparison should detect type-order differences")
        if not summary.first_different_block or summary.first_different_block.index != 1:
            raise AssertionError(f"unexpected first different techmap block: {summary.first_different_block}")
        diff = summary.first_different_block.first_type_diff
        if not diff or diff.left != "$pos" or diff.right != "$fa":
            raise AssertionError(f"unexpected first techmap type diff: {diff}")


def _check_yosys_techmap_source_audit_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_techmap_source_audit.py"
    _require_text(tool, "audit_techmap_source")
    _require_text(tool, "compare_ptr_by_name")
    _require_text(tool, "IdString::operator<")
    _require_text(tool, "global IdString indexes")
    _require_text(tool, "lt_by_name")
    _require_text(tool, "global_free_idx_list_")
    _require_text(tool, "YOSYS_SORT_ID_FREE_LIST")
    _require_text(tool, "local Yosys build enables deterministic IdString free-list sorting")
    _require_text(tool, "$fsm_unconnect")
    _require_text(tool, "-stable_cell_order")
    _require_text(tool, "ORFS_YOSYS_DIRECT_STABLE_TECHMAP_ORDER")
    _require_text(tool, "ORFS_YOSYS_DIRECT_STABLE_TECHMAP_SCOPE")
    _require_text(tool, "--strict")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")
    report = audit_techmap_source()
    if not report.passed:
        missing = [f"{item.path}: {item.token}" for item in report.evidence if not item.present]
        raise AssertionError("Yosys techmap source audit is missing evidence:\n" + "\n".join(missing))


def _check_yosys_isolated_techmap_probe_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_isolated_techmap_probe.py"
    _require_text(tool, "run_probe")
    _require_text(tool, "--child-mode")
    _require_text(tool, "compare_techmap_logs")
    _require_text(tool, "read_rtlil")
    _require_text(tool, "write_rtlil")
    _require_text(tool, "techmap")
    _require_text(tool, "tclcompat")
    _require_text(tool, "_pyosys_pythonpath")
    _require_text(tool, "--run-tail")
    _require_text(tool, "opt\", \"-fast")
    _require_text(tool, "--expect")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")


def _check_yosys_xtrace_id_order_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_xtrace_id_order.py"
    debug = PYTHON_DIR / "orfs" / "pyosys_debug.py"
    direct_runner = PYTHON_DIR / "orfs" / "pyosys_direct_runner.py"
    script_runner = PYTHON_DIR / "orfs" / "pyosys_script_runner.py"
    _require_text(debug, "ORFS_YOSYS_XTRACE")
    _require_text(debug, "_ZN5Yosys12yosys_xtraceE")
    _require_text(direct_runner, "enable_xtrace_from_env")
    _require_text(script_runner, "enable_xtrace_from_env")
    _require_text(tool, "extract_id_order")
    _require_text(tool, "compare_id_order")
    _require_text(tool, "right_log")
    _require_text(tool, "same_name_order")
    _require_text(tool, "first_name_diff")
    _require_text(tool, "--expect")
    _require_text(tool, "New IdString")
    _require_text(tool, "--pattern")
    _require_text(tool, "simplemap")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        left = tmp_path / "left.log"
        right = tmp_path / "right.log"
        left.write_text(
            "#X# New IdString '$auto$simplemap.cc:189:logic_reduce$1[0]' with index 10.\n"
            "#X# New IdString '$auto$simplemap.cc:189:logic_reduce$1[1]' with index 11.\n"
        )
        right.write_text(
            "#X# New IdString '$auto$simplemap.cc:189:logic_reduce$2[0]' with index 20.\n"
            "#X# New IdString '$auto$simplemap.cc:189:logic_reduce$1[0]' with index 21.\n"
        )
        summary = compare_id_order(left, right, [], [r"^\$auto\$simplemap\.cc:"], limit=4)
        if summary.same_name_order:
            raise AssertionError("xtrace comparison should detect first auto-name order difference")
        if not summary.first_name_diff or summary.first_name_diff.index != 0:
            raise AssertionError(f"unexpected xtrace first diff: {summary.first_name_diff}")


def _check_yosys_xtrace_state_compare_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "yosys_xtrace_state_compare.py"
    _require_text(tool, "compare_xtrace_state")
    _require_text(tool, "anchor_occurrence")
    _require_text(tool, "same_name_order")
    _require_text(tool, "largest_rank_deltas")
    _require_text(tool, "DEFAULT_WATCH_NAMES")
    _require_text(tool, "--anchor")
    _require_text(tool, "--watch")
    _require_text(tool, "--expect")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        left = tmp_path / "left.log"
        right = tmp_path / "right.log"
        left.write_text(
            "#X# New IdString '\\common0' with index 10.\n"
            "#X# New IdString '\\left_first' with index 11.\n"
            "#X# New IdString '\\watch' with index 12.\n"
            "ANCHOR\n"
            "#X# New IdString '\\ignored' with index 13.\n"
        )
        right.write_text(
            "#X# New IdString '\\common0' with index 10.\n"
            "#X# New IdString '\\watch' with index 11.\n"
            "#X# New IdString '\\left_first' with index 12.\n"
            "ANCHOR\n"
            "#X# New IdString '\\ignored' with index 13.\n"
        )
        summary = compare_xtrace_state(left, right, anchor_pattern="ANCHOR", watch_names=[r"\watch"])
        if summary.same_name_order:
            raise AssertionError("xtrace state comparison should detect rank-order drift")
        if summary.left.anchor_line != 4 or summary.right.anchor_line != 4:
            raise AssertionError(f"xtrace state comparison did not stop at anchor: {summary}")
        if summary.left_only_count or summary.right_only_count:
            raise AssertionError(f"xtrace state comparison should see the same pre-anchor names: {summary}")
        watch = summary.watched_names[0]
        if watch.rank_delta != 1 or watch.index_delta != 1:
            raise AssertionError(f"unexpected watched-name drift: {watch}")


def _check_tcl_bridge_audit_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "tcl_bridge_audit.py"
    _require_text(tool, "audit_bridges")
    _require_text(tool, "ALLOWED_BRIDGES")
    _require_text(tool, "evalTclString(")
    _require_text(tool, "OPENROAD_PYTHON_DIR")
    _require_text(tool, 'OPENROAD_PYTHON_DIR.rglob("*.py")')
    _require_text(tool, "rc-csv-tcl")
    _require_text(tool, "--strict")
    _forbid_text(tool, "make -C")
    _forbid_text(tool, "OPENROAD_CMD")

    from orfs.tools import tcl_bridge_audit
    from orfs.tools.tcl_bridge_audit import audit_bridges

    report = audit_bridges()
    if report.unknown_count:
        unknown = [f"{use.path}:{use.line}: {use.text}" for use in report.uses if use.status == "unknown"]
        raise AssertionError("unexpected unaudited Tcl bridge uses:\n" + "\n".join(unknown))
    categories = {use.category for use in report.uses}
    required = {"script-pair-compat", "sdc-compat", "rc-csv-tcl"}
    if not required.issubset(categories):
        raise AssertionError(f"Tcl bridge audit missing categories: {required - categories}")
    for use in report.uses:
        if use.path == "flow/python/orfs/compat.py" and use.text == "source_tcl_file(ctx, tcl_value)":
            if use.category != "script-pair-compat":
                raise AssertionError("specific script-pair Tcl fallback was classified too broadly")
            break
    else:
        raise AssertionError("Tcl bridge audit did not report script-pair fallback in compat.py")
    known = tcl_bridge_audit._match_allowed(
        "flow/python/orfs/compat.py",
        "source_tcl_file(ctx, tcl_value)",
        "source_tcl_file(",
        tcl_bridge_audit.ALLOWED_BRIDGES,
    )
    if known is None or known.category != "script-pair-compat":
        raise AssertionError("Tcl bridge audit should match exact allowed script-pair marker")
    unknown = tcl_bridge_audit._match_allowed(
        "flow/python/orfs/compat.py",
        "source_tcl_file(ctx, extra_value)",
        "source_tcl_file(",
        tcl_bridge_audit.ALLOWED_BRIDGES,
    )
    if unknown is not None:
        raise AssertionError("Tcl bridge audit should not allow unlisted compat.py Tcl source calls")
    raw_eval = [
        use
        for use in report.uses
        if use.path == "flow/python/orfs/compat.py"
        and use.text == "return ctx.design.evalTclString(script)"
    ]
    if len(raw_eval) != 1 or raw_eval[0].category != "compat-infrastructure":
        raise AssertionError(f"raw evalTclString bridge should be audited once in compat.py: {raw_eval}")
    if "sta-report-compat" in categories:
        raise AssertionError("STA report Tcl bridges should not remain in Python runtime")
    if "sta-spef-compat" in categories:
        raise AssertionError("STA SPEF Tcl bridges should not remain in Python runtime")


def _check_stage_deliverable_report_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "stage_deliverable_report.py"
    _require_text(tool, "DeliverableReport")
    _require_text(tool, "DEFAULT_CURATED_SUMMARIES")
    _require_text(tool, "DEFAULT_DIRECT_SUMMARY")
    _require_text(tool, "build_report")
    _require_text(tool, "audit_bridges")
    _require_text(tool, "readiness_report")
    _require_text(tool, "branch_coverage")
    _require_text(tool, "direct_source_without_regression")
    _require_text(tool, "discover_summary_specs")
    _require_text(tool, "--skip-auto-discover")
    _require_text(tool, "--strict")
    _require_text(tool, "--require-default-ready")
    _require_text(tool, "args.require_default_ready")

    from orfs.tools import stage_deliverable_report

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        summary = root / "ab_summary.json"
        summary.write_text(
            json.dumps(
                {
                    "left_label": "tcl",
                    "right_label": "python",
                    "pass_like": True,
                    "results_match": True,
                    "reports_match": True,
                    "final_artifacts_match": False,
                    "results": {"total": 1, "same": 1, "different": 0, "missing": 0, "files": []},
                    "reports": {"total": 1, "same": 1, "different": 0, "missing": 0, "files": []},
                    "final_artifacts": [],
                    "left_logs": {"error_lines": []},
                    "right_logs": {"error_lines": []},
                    "log_error_comparison": {"shared": [], "left_only": [], "right_only": []},
                    "shared_error_like": False,
                }
            )
        )
        summary_list = root / "summaries.txt"
        summary_list.write_text(f"smoke={summary}\n")
        args = types.SimpleNamespace(
            curated_summary_list=str(summary_list),
            direct_summary_json="",
            direct_outcome_expect="observable-ready",
            allow_partial_direct_summary=False,
            skip_auto_discover=True,
        )
        report = stage_deliverable_report.build_report(args)
    if not report.inventory or "config_mk_count" not in report.inventory:
        raise AssertionError("stage deliverable report did not include inventory")
    if not report.workflow_audit:
        raise AssertionError("stage deliverable report did not include workflow audit")
    if report.tcl_bridge_audit.get("unknown") != 0:
        raise AssertionError("stage deliverable report should surface zero unknown Tcl bridges")
    if report.curated_ab_matrix.get("total", 0) == 0:
        raise AssertionError("stage deliverable report did not load curated A/B manifest")
    branch = report.direct_pyosys_branch_coverage
    if not branch or branch.get("direct_source_without_regression"):
        raise AssertionError(f"stage deliverable report should include clean direct branch coverage: {branch}")
    if report.direct_pyosys_readiness.get("status") != "skipped":
        raise AssertionError("stage deliverable report should skip optional direct summary when none is requested")
    if not report.hard_pass:
        raise AssertionError("stage deliverable report should not fail hard_pass when optional direct summary is skipped")
    if report.default_ready:
        raise AssertionError("stage deliverable report should not be default-ready without direct summary evidence")

    missing_args = types.SimpleNamespace(
        curated_summary_list="",
        direct_summary_json=str(REPO / "does_not_exist_direct_summary.json"),
        direct_outcome_expect="observable-ready",
        allow_partial_direct_summary=False,
        skip_auto_discover=True,
    )
    missing_report = stage_deliverable_report.build_report(missing_args)
    if missing_report.direct_pyosys_readiness.get("status") != "missing":
        raise AssertionError("stage deliverable report should mark requested missing direct summary explicitly")
    missing_blockers = missing_report.direct_pyosys_readiness.get("blockers", [])
    if not missing_blockers or not missing_blockers[0].get("next_step"):
        raise AssertionError("stage deliverable report missing-evidence blocker should include next_step")


def _check_runtime_preflight_tool() -> None:
    tool = PYTHON_DIR / "orfs" / "tools" / "runtime_preflight.py"
    _require_text(tool, "_check_direct_pyosys_policy")
    _require_text(tool, "direct_unavailable_reason")
    _require_text(tool, "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH")
    _require_text(tool, "synth with experimental direct")
    _require_text(tool, "ORFS_YOSYS_DIRECT_MODE")
    _forbid_text(tool, "shell=True")

    from orfs.tools import runtime_preflight

    config = load_flow_config("designs/nangate45/gcd/config.mk")
    result = runtime_preflight._check_direct_pyosys_policy(config)
    if result.status != "pass":
        raise AssertionError(f"gcd should be direct-pyosys eligible with experimental synth enabled: {result}")
    if "synth default=fallback" not in result.detail or "synth with experimental direct=direct" not in result.detail:
        raise AssertionError(f"direct-pyosys policy detail should show default and experimental synth states: {result}")

    required_config = load_flow_config(
        "designs/nangate45/gcd/config.mk",
        overrides={
            "ORFS_YOSYS_DIRECT_MODE": "require",
            "SYNTH_HDL_FRONTEND": "verific",
            "ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH": "1",
        },
    )
    required = runtime_preflight._check_direct_pyosys_policy(required_config)
    if required.status != "fail" or "verific frontend is kept on Tcl-compatible Yosys" not in required.detail:
        raise AssertionError(f"direct require mode should fail when policy must fall back: {required}")


def _check_no_makefile_calls() -> None:
    workflow_audit = PYTHON_DIR / "orfs" / "tools" / "workflow_audit.py"
    _require_text(workflow_audit, "_audit_subprocess_hygiene")
    _require_text(workflow_audit, "Python runtime avoids shell-string subprocess")
    _require_text(workflow_audit, '(FLOW / "platforms").rglob("*.py")')
    _require_text(workflow_audit, '(FLOW / "designs").rglob("*.py")')
    _require_text(workflow_audit, "ast.parse")
    _require_text(workflow_audit, "_is_shell_true_call")
    _require_text(workflow_audit, "_is_os_popen_call")

    needles = ("OPENROAD_CMD", "UNSET_AND_MAKE", " make ", "\tmake ")
    skip = {
        Path(__file__).resolve(),
        workflow_audit,
    }
    offenders: list[str] = []
    for path in sorted((PYTHON_DIR / "orfs").rglob("*.py")) + [PYTHON_DIR / "orfs_flow.py"]:
        if path in skip:
            continue
        text = path.read_text()
        for needle in needles:
            if needle in text:
                offenders.append(f"{path}: {needle.strip()}")
    if offenders:
        raise AssertionError("unexpected Makefile invocation markers:\n" + "\n".join(offenders))


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module_name_for(path: Path) -> str:
    rel = path.relative_to(FLOW).with_suffix("")
    safe = "_".join(part.replace("-", "_") for part in rel.parts)
    return f"orfs_smoke_{safe}"


def _require_text(path: Path, needle: str) -> None:
    if needle not in path.read_text():
        raise AssertionError(f"{path} does not contain {needle!r}")


def _forbid_text(path: Path, needle: str) -> None:
    if needle in path.read_text():
        raise AssertionError(f"{path} contains experimental text {needle!r}")


if __name__ == "__main__":
    raise SystemExit(main())
