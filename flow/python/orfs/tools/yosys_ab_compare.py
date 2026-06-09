# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.config import load_flow_config
from orfs.runner import run_stages
from orfs.tools.yosys_blif_compare import compare_blif
from orfs.tools.yosys_techmap_log_compare import compare_techmap_logs
from orfs.tools.yosys_xtrace_id_order import compare_id_order


@dataclass
class RunSummary:
    label: str
    results_dir: str
    reports_dir: str
    log_dir: str
    objects_dir: str
    area: str
    check_ok: bool


@dataclass
class ArtifactComparison:
    artifact: str
    direct_sha256: str
    tcl_compatible_sha256: str
    same: bool


@dataclass
class TechmapOrderComparison:
    direct_log: str
    tcl_compatible_log: str
    selected_block_same: bool
    all_blocks_same: bool
    first_different_block: int | None
    first_type_diff_index: int | None
    direct_type: str | None
    tcl_compatible_type: str | None


@dataclass
class XtraceIdOrderComparison:
    direct_log: str
    tcl_compatible_log: str
    pattern: str
    direct_total_matches: int
    tcl_compatible_total_matches: int
    same_name_order: bool
    first_name_diff_index: int | None
    direct_name: str | None
    tcl_compatible_name: str | None
    direct_id_index: int | None
    tcl_compatible_id_index: int | None
    direct_line: int | None
    tcl_compatible_line: int | None


@dataclass
class BlifShapeComparison:
    artifact: str
    direct_blif: str
    tcl_compatible_blif: str
    same_sha256: bool
    order_or_name_only: bool
    same_signature_counts: bool
    same_signature_order: bool
    direct_inputs: int
    tcl_compatible_inputs: int
    direct_outputs: int
    tcl_compatible_outputs: int
    direct_nodes: int
    tcl_compatible_nodes: int


@dataclass
class CompareSummary:
    direct: RunSummary
    tcl_compatible: RunSummary
    artifacts: list[ArtifactComparison]
    techmap_order: TechmapOrderComparison | None
    xtrace_id_order: XtraceIdOrderComparison | None
    blif_shapes: list[BlifShapeComparison]

    @property
    def equivalent(self) -> bool:
        return bool(self.artifacts) and all(item.same for item in self.artifacts)

    @property
    def has_difference(self) -> bool:
        return bool(self.artifacts) and any(not item.same for item in self.artifacts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run and compare direct-pyosys and Tcl-compatible pyosys ORFS Yosys stages."
    )
    parser.add_argument(
        "target_arg",
        nargs="?",
        help="Optional target alias for --target, for example 1_2_yosys.",
    )
    parser.add_argument(
        "--design-config",
        default="designs/nangate45/gcd/config.mk",
        help="Design config.mk path, relative to flow/ unless absolute.",
    )
    parser.add_argument(
        "--target",
        default="1_2_yosys",
        help="Python ORFS Yosys target to run, normally 1_1_yosys_canonicalize or 1_2_yosys.",
    )
    parser.add_argument(
        "--work-home",
        default="orfs_py_yosys_ab_compare",
        help="WORK_HOME used for both variants. Variants are named direct and tclcompat.",
    )
    parser.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Override one flow variable for both runs. May be passed multiple times.",
    )
    parser.add_argument(
        "--no-experimental-direct-synth",
        action="store_true",
        help="Do not set ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH=1 for the direct run.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON.",
    )
    parser.add_argument(
        "--fail-on-diff",
        action="store_true",
        help="Return nonzero if generated artifacts differ. Equivalent to --expect same.",
    )
    parser.add_argument(
        "--expect",
        choices=("any", "same", "different"),
        default="any",
        help="Assert the expected artifact relation. Use same for equivalent branches and different for known blockers.",
    )
    parser.add_argument(
        "--debug-dumps",
        action="store_true",
        help="Enable ORFS_YOSYS_DEBUG_RTLIL_DUMPS=1 and compare pre/post-ABC RTLIL debug artifacts when present.",
    )
    parser.add_argument(
        "--blif-debug-dumps",
        action="store_true",
        help="Enable ORFS_YOSYS_DEBUG_DUMPS=1 and compare BLIF debug artifacts too. This can perturb Yosys object/order-sensitive results.",
    )
    parser.add_argument(
        "--trace-dumps",
        action="store_true",
        help="Enable ORFS_YOSYS_DEBUG_RTLIL_TRACE=1 and compare stage-level yosys_trace_*.rtlil artifacts.",
    )
    parser.add_argument(
        "--abc-debug",
        action="store_true",
        help="Enable ORFS_YOSYS_ABC_DEBUG=1 so Yosys keeps and prints ABC temporary files.",
    )
    args = parser.parse_args(argv)
    target = args.target_arg or args.target

    common_overrides = _parse_overrides(args.overrides)
    work_home = str(Path(args.work_home).resolve())
    common_overrides["WORK_HOME"] = work_home
    common_overrides["ORFS_YOSYS_MODE"] = "pyosys"
    if args.debug_dumps:
        common_overrides["ORFS_YOSYS_DEBUG_RTLIL_DUMPS"] = "1"
    if args.blif_debug_dumps:
        common_overrides["ORFS_YOSYS_DEBUG_DUMPS"] = "1"
    if args.trace_dumps:
        common_overrides["ORFS_YOSYS_DEBUG_RTLIL_TRACE"] = "1"
    if args.abc_debug:
        common_overrides["ORFS_YOSYS_ABC_DEBUG"] = "1"

    direct_overrides = {
        **common_overrides,
        "FLOW_VARIANT": "direct",
        "ORFS_YOSYS_DIRECT_MODE": "require",
    }
    if not args.no_experimental_direct_synth:
        direct_overrides["ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH"] = "1"

    tcl_overrides = {
        **common_overrides,
        "FLOW_VARIANT": "tclcompat",
        "ORFS_YOSYS_DIRECT_MODE": "off",
    }

    direct_config = load_flow_config(args.design_config, overrides=direct_overrides)
    tcl_config = load_flow_config(args.design_config, overrides=tcl_overrides)

    if args.abc_debug:
        _clear_copied_abc_debug(direct_config)
        _clear_copied_abc_debug(tcl_config)

    abc_tmp_before = _abc_tmp_dirs() if args.abc_debug else set()

    with _json_stdout_guard(args.json):
        print(f"[orfs-yosys-ab] running direct pyosys target {target}")
        run_stages(direct_config, [target])
        abc_tmp_after_direct = _abc_tmp_dirs() if args.abc_debug else set()
        if args.abc_debug:
            _copy_new_abc_tmp_dirs(abc_tmp_before, abc_tmp_after_direct, direct_config)

        print(f"[orfs-yosys-ab] running Tcl-compatible pyosys target {target}")
        run_stages(tcl_config, [target])
        if args.abc_debug:
            abc_tmp_after_tcl = _abc_tmp_dirs()
            _copy_new_abc_tmp_dirs(abc_tmp_after_direct, abc_tmp_after_tcl, tcl_config)

        summary = _summarize(direct_config, tcl_config)
    if args.json:
        print(json.dumps(asdict(summary), indent=2, sort_keys=True))
    else:
        _print_summary(summary)

    expectation = "same" if args.fail_on_diff else args.expect
    expectation_ok = _expectation_ok(summary, expectation)
    if expectation != "any":
        status = "PASS" if expectation_ok else "FAIL"
        print(
            f"[orfs-yosys-ab] expectation {expectation}: {status}",
            file=sys.stderr if args.json else sys.stdout,
        )

    if not expectation_ok:
        return 1
    return 0


@contextlib.contextmanager
def _json_stdout_guard(enabled: bool):
    if not enabled:
        yield
        return
    sys.stdout.flush()
    sys.stderr.flush()
    saved_stdout = os.dup(1)
    try:
        os.dup2(2, 1)
        yield
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(saved_stdout, 1)
        os.close(saved_stdout)


def _parse_overrides(items: list[str]) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"--set expects KEY=VALUE, got {item!r}")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"--set expects non-empty KEY, got {item!r}")
        overrides[key] = value
    return overrides


def _summarize(direct_config, tcl_config) -> CompareSummary:
    artifacts = []
    for name, direct_file, tcl_file in _artifact_paths(direct_config, tcl_config):
        direct_sha = _sha256(direct_file)
        tcl_sha = _sha256(tcl_file)
        artifacts.append(
            ArtifactComparison(
                artifact=name,
                direct_sha256=direct_sha,
                tcl_compatible_sha256=tcl_sha,
                same=direct_sha == tcl_sha,
            )
        )

    return CompareSummary(
        direct=_run_summary("direct", direct_config),
        tcl_compatible=_run_summary("tcl-compatible", tcl_config),
        artifacts=artifacts,
        techmap_order=_techmap_order_summary(direct_config, tcl_config),
        xtrace_id_order=_xtrace_id_order_summary(direct_config, tcl_config),
        blif_shapes=_blif_shape_summaries(direct_config, tcl_config),
    )


def _run_summary(label: str, config) -> RunSummary:
    results_dir = Path(config.get("RESULTS_DIR"))
    reports_dir = Path(config.get("REPORTS_DIR"))
    log_dir = Path(config.get("LOG_DIR"))
    return RunSummary(
        label=label,
        results_dir=str(results_dir),
        reports_dir=str(reports_dir),
        log_dir=str(log_dir),
        objects_dir=str(Path(config.get("OBJECTS_DIR"))),
        area=_extract_area(reports_dir / "synth_stat.txt"),
        check_ok=_check_ok(reports_dir / "synth_check.txt", log_dir / "1_2_yosys.log"),
    )


def _artifact_paths(direct_config, tcl_config) -> list[tuple[str, Path, Path]]:
    groups = [
        (
            Path(direct_config.get("RESULTS_DIR")),
            Path(tcl_config.get("RESULTS_DIR")),
            [
                "1_1_yosys_canonicalize.rtlil",
                "1_2_yosys.v",
                "1_2_yosys.sdc",
                "1_synth.sdc",
            ],
        ),
        (
            Path(direct_config.get("OBJECTS_DIR")),
            Path(tcl_config.get("OBJECTS_DIR")),
            [
                "yosys_debug_preabc.rtlil",
                "yosys_debug_preabc.blif",
                "yosys_debug_postabc.rtlil",
                "yosys_debug_postabc.blif",
            ],
        ),
    ]
    artifacts: list[tuple[str, Path, Path]] = []
    for direct_dir, tcl_dir, names in groups:
        for name in names:
            direct_file = direct_dir / name
            tcl_file = tcl_dir / name
            if direct_file.exists() and tcl_file.exists():
                artifacts.append((name, direct_file, tcl_file))
    artifacts.extend(_common_glob_artifacts(Path(direct_config.get("OBJECTS_DIR")), Path(tcl_config.get("OBJECTS_DIR")), "yosys_trace_*.rtlil"))
    artifacts.extend(_common_abc_debug_artifacts(Path(direct_config.get("OBJECTS_DIR")), Path(tcl_config.get("OBJECTS_DIR"))))
    return artifacts


def _common_glob_artifacts(direct_dir: Path, tcl_dir: Path, pattern: str) -> list[tuple[str, Path, Path]]:
    direct_names = {path.name for path in direct_dir.glob(pattern)}
    tcl_names = {path.name for path in tcl_dir.glob(pattern)}
    return [(name, direct_dir / name, tcl_dir / name) for name in sorted(direct_names & tcl_names)]


def _common_abc_debug_artifacts(direct_dir: Path, tcl_dir: Path) -> list[tuple[str, Path, Path]]:
    direct_root = direct_dir / "abc_debug"
    tcl_root = tcl_dir / "abc_debug"
    if not direct_root.exists() or not tcl_root.exists():
        return []
    direct_files = {
        path.relative_to(direct_root).as_posix()
        for path in direct_root.rglob("*")
        if path.is_file() and path.name in {"input.blif", "output.blif", "abc.script"}
    }
    tcl_files = {
        path.relative_to(tcl_root).as_posix()
        for path in tcl_root.rglob("*")
        if path.is_file() and path.name in {"input.blif", "output.blif", "abc.script"}
    }
    return [
        (f"abc_debug/{name}", direct_root / name, tcl_root / name)
        for name in sorted(direct_files & tcl_files)
    ]


def _techmap_order_summary(direct_config, tcl_config) -> TechmapOrderComparison | None:
    direct_log = Path(direct_config.get("LOG_DIR")) / "1_2_yosys.log"
    tcl_log = Path(tcl_config.get("LOG_DIR")) / "1_2_yosys.log"
    if not direct_log.exists() or not tcl_log.exists():
        return None
    summary = compare_techmap_logs(direct_log, tcl_log)
    first = summary.first_different_block
    diff = first.first_type_diff if first else None
    return TechmapOrderComparison(
        direct_log=str(direct_log),
        tcl_compatible_log=str(tcl_log),
        selected_block_same=summary.same_use_tuples,
        all_blocks_same=summary.all_use_tuples_same,
        first_different_block=first.index if first else None,
        first_type_diff_index=diff.index if diff else None,
        direct_type=diff.left if diff else None,
        tcl_compatible_type=diff.right if diff else None,
    )


def _xtrace_id_order_summary(direct_config, tcl_config) -> XtraceIdOrderComparison | None:
    direct_log = Path(direct_config.get("LOG_DIR")) / "1_2_yosys.log"
    tcl_log = Path(tcl_config.get("LOG_DIR")) / "1_2_yosys.log"
    if not direct_log.exists() or not tcl_log.exists():
        return None
    pattern = r"^\$auto\$simplemap\.cc:"
    summary = compare_id_order(direct_log, tcl_log, [], [pattern], limit=0)
    if not summary.left_total_matches and not summary.right_total_matches:
        return None
    diff = summary.first_name_diff
    return XtraceIdOrderComparison(
        direct_log=str(direct_log),
        tcl_compatible_log=str(tcl_log),
        pattern=pattern,
        direct_total_matches=summary.left_total_matches,
        tcl_compatible_total_matches=summary.right_total_matches,
        same_name_order=summary.same_name_order,
        first_name_diff_index=diff.index if diff else None,
        direct_name=diff.left if diff else None,
        tcl_compatible_name=diff.right if diff else None,
        direct_id_index=diff.left_id_index if diff else None,
        tcl_compatible_id_index=diff.right_id_index if diff else None,
        direct_line=diff.left_line if diff else None,
        tcl_compatible_line=diff.right_line if diff else None,
    )


def _blif_shape_summaries(direct_config, tcl_config) -> list[BlifShapeComparison]:
    summaries: list[BlifShapeComparison] = []
    for artifact, direct_file, tcl_file in _common_abc_debug_artifacts(
        Path(direct_config.get("OBJECTS_DIR")),
        Path(tcl_config.get("OBJECTS_DIR")),
    ):
        if direct_file.suffix != ".blif" or tcl_file.suffix != ".blif":
            continue
        comparison = compare_blif(direct_file, tcl_file)
        summaries.append(
            BlifShapeComparison(
                artifact=artifact,
                direct_blif=str(direct_file),
                tcl_compatible_blif=str(tcl_file),
                same_sha256=comparison.same_sha256,
                order_or_name_only=comparison.order_or_name_only,
                same_signature_counts=comparison.same_signature_counts,
                same_signature_order=comparison.same_node_signatures_order,
                direct_inputs=comparison.left.input_count,
                tcl_compatible_inputs=comparison.right.input_count,
                direct_outputs=comparison.left.output_count,
                tcl_compatible_outputs=comparison.right.output_count,
                direct_nodes=comparison.left.node_count,
                tcl_compatible_nodes=comparison.right.node_count,
            )
        )
    return summaries


def _abc_tmp_dirs() -> set[Path]:
    return {path.resolve() for path in Path.cwd().glob("_tmp_yosys-abc-*") if path.is_dir()}


def _copy_new_abc_tmp_dirs(before: set[Path], after: set[Path], config) -> None:
    new_dirs = sorted(after - before, key=lambda path: (path.stat().st_mtime, path.name))
    if not new_dirs:
        return
    target_root = Path(config.get("OBJECTS_DIR")) / "abc_debug"
    shutil.rmtree(target_root, ignore_errors=True)
    target_root.mkdir(parents=True, exist_ok=True)
    for index, source_dir in enumerate(new_dirs):
        target_dir = target_root / f"abc_{index}"
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in ("input.blif", "output.blif", "abc.script"):
            source = source_dir / name
            if source.exists():
                shutil.copy2(source, target_dir / name)


def _clear_copied_abc_debug(config) -> None:
    shutil.rmtree(Path(config.get("OBJECTS_DIR")) / "abc_debug", ignore_errors=True)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    data = _stable_yosys_artifact_bytes(path)
    if data is not None:
        digest.update(data)
        return digest.hexdigest()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stable_yosys_artifact_bytes(path: Path) -> bytes | None:
    if path.suffix not in {".rtlil", ".v"}:
        return None
    data = path.read_bytes()
    lines = data.splitlines(keepends=True)
    if not lines or b"Generated by Yosys" not in lines[0]:
        return data
    lines[0] = lines[0].replace(b"-dirty", b"")
    return b"".join(lines)


def _extract_area(path: Path) -> str:
    if not path.exists():
        return ""
    top_pattern = re.compile(r"Chip area for top module '.*':\s+(\S+)")
    module_pattern = re.compile(r"Chip area for module '.*':\s+(\S+)")
    first_module_area = ""
    for line in path.read_text(errors="replace").splitlines():
        match = top_pattern.search(line)
        if match:
            return match.group(1)
        match = module_pattern.search(line)
        if match and not first_module_area:
            first_module_area = match.group(1)
    return first_module_area


def _check_ok(*paths: Path) -> bool:
    for path in paths:
        if not path.exists():
            continue
        text = path.read_text(errors="replace")
        if "Found and reported 0 problems" in text:
            return True
    return False


def _print_summary(summary: CompareSummary) -> None:
    print("[orfs-yosys-ab] summary")
    for run in (summary.direct, summary.tcl_compatible):
        check = "PASS" if run.check_ok else "UNKNOWN"
        area = run.area or "n/a"
        print(f"  {run.label}: area={area} check={check}")
        print(f"    results: {run.results_dir}")
        print(f"    reports: {run.reports_dir}")
        print(f"    logs:    {run.log_dir}")
        print(f"    objects: {run.objects_dir}")
    if not summary.artifacts:
        print("  artifacts: no common artifacts found")
        return
    print("  artifacts:")
    for item in summary.artifacts:
        status = "SAME" if item.same else "DIFF"
        print(f"    {status} {item.artifact}")
        print(f"      direct:         {item.direct_sha256}")
        print(f"      tcl-compatible: {item.tcl_compatible_sha256}")
    if summary.techmap_order:
        techmap = summary.techmap_order
        print("  techmap order:")
        print(f"    selected block same: {techmap.selected_block_same}")
        print(f"    all blocks same:     {techmap.all_blocks_same}")
        if techmap.first_different_block is not None:
            print(f"    first different block: {techmap.first_different_block}")
            print(
                "    first type diff: "
                f"index {techmap.first_type_diff_index}, "
                f"direct {techmap.direct_type}, "
                f"tcl-compatible {techmap.tcl_compatible_type}"
            )
    if summary.xtrace_id_order:
        xtrace = summary.xtrace_id_order
        print("  xtrace IdString order:")
        print(f"    pattern: {xtrace.pattern}")
        print(f"    total matches: direct={xtrace.direct_total_matches} tcl-compatible={xtrace.tcl_compatible_total_matches}")
        print(f"    same name order: {xtrace.same_name_order}")
        if xtrace.first_name_diff_index is not None:
            print(f"    first name diff: index {xtrace.first_name_diff_index}")
            print(
                "      direct:         "
                f"{xtrace.direct_name} "
                f"(IdString index {xtrace.direct_id_index}, line {xtrace.direct_line})"
            )
            print(
                "      tcl-compatible: "
                f"{xtrace.tcl_compatible_name} "
                f"(IdString index {xtrace.tcl_compatible_id_index}, line {xtrace.tcl_compatible_line})"
            )
    if summary.blif_shapes:
        print("  BLIF shapes:")
        for item in summary.blif_shapes:
            print(f"    {item.artifact}:")
            print(f"      same sha256: {item.same_sha256}")
            print(f"      order/name-only shape: {item.order_or_name_only}")
            print(f"      same signature counts: {item.same_signature_counts}")
            print(f"      same signature order:  {item.same_signature_order}")
            print(
                "      interface/nodes: "
                f"inputs {item.direct_inputs}/{item.tcl_compatible_inputs}, "
                f"outputs {item.direct_outputs}/{item.tcl_compatible_outputs}, "
                f"nodes {item.direct_nodes}/{item.tcl_compatible_nodes}"
            )
    print(f"  equivalent: {summary.equivalent}")


def _expectation_ok(summary: CompareSummary, expectation: str) -> bool:
    if expectation == "any":
        return True
    if expectation == "same":
        return summary.equivalent
    if expectation == "different":
        return summary.has_difference
    raise ValueError(f"unknown expectation {expectation!r}")


if __name__ == "__main__":
    raise SystemExit(main())
