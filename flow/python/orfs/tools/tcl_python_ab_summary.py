# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from orfs.tools.artifact_compare import DirectoryComparison, FileComparison, compare_dirs


FINAL_ARTIFACTS = ("6_final.odb", "6_final.def", "6_final.v", "6_final.sdc", "6_final.spef")
ERROR_RE = re.compile(
    r"(^|[\s\[\]():;,\-])(?:error|traceback|sigsegv|segmentation fault|failed|fatal)(\b|[\s\[\]():;,\-])",
    re.IGNORECASE,
)
VIOLATION_RE = re.compile(r"Number of violations\s*=\s*(\d+)")
ANTENNA_RE = re.compile(r"Found\s+(\d+)\s+net violations?\s+and\s+(\d+)\s+pin violations?", re.IGNORECASE)
PDNSIM_RE = re.compile(r"All shapes on net\s+(\S+)\s+are connected", re.IGNORECASE)
LOG_PREFIX_RE = re.compile(r"^([^:]+):\d+:\s+(.*)$")
YOSYS_ABC_TMP_RE = re.compile(r"/tmp/yosys-abc-[A-Za-z0-9_./-]+")


@dataclass(frozen=True)
class ArtifactDigest:
    name: str
    left_sha256: str
    right_sha256: str
    same: bool
    left_exists: bool
    right_exists: bool


@dataclass(frozen=True)
class LogSummary:
    log_dir: str
    detail_route_violations: list[str]
    antenna_summaries: list[str]
    pdnsim_connected_nets: list[str]
    error_lines: list[str]


@dataclass(frozen=True)
class LogErrorComparison:
    shared: list[str]
    left_only: list[str]
    right_only: list[str]


@dataclass(frozen=True)
class TclPythonAbSummary:
    left_label: str
    right_label: str
    results: DirectoryComparison
    reports: DirectoryComparison
    final_artifacts: list[ArtifactDigest]
    left_logs: LogSummary
    right_logs: LogSummary
    log_error_comparison: LogErrorComparison
    shared_error_like: bool
    pass_like: bool
    results_match: bool
    reports_match: bool
    final_artifacts_match: bool


def build_summary(
    *,
    left_results: Path,
    right_results: Path,
    left_reports: Path,
    right_reports: Path,
    left_logs: Path,
    right_logs: Path,
    left_label: str,
    right_label: str,
    normalize_spef_date: bool,
) -> TclPythonAbSummary:
    results = _compare_dirs_safely(left_results, right_results, normalize_spef_date=normalize_spef_date)
    reports = _compare_dirs_safely(left_reports, right_reports, normalize_spef_date=normalize_spef_date)
    final_artifacts = [
        _artifact_digest(left_results / name, right_results / name, name, normalize_spef_date=normalize_spef_date)
        for name in FINAL_ARTIFACTS
    ]
    left_log_summary = _summarize_logs(left_logs)
    right_log_summary = _summarize_logs(right_logs)
    log_error_comparison = _compare_log_errors(left_log_summary.error_lines, right_log_summary.error_lines)
    return TclPythonAbSummary(
        left_label=left_label,
        right_label=right_label,
        results=results,
        reports=reports,
        final_artifacts=final_artifacts,
        left_logs=left_log_summary,
        right_logs=right_log_summary,
        log_error_comparison=log_error_comparison,
        shared_error_like=(
            bool(log_error_comparison.shared)
            and not log_error_comparison.left_only
            and not log_error_comparison.right_only
        ),
        pass_like=not left_log_summary.error_lines and not right_log_summary.error_lines,
        results_match=results.different == 0 and results.missing == 0,
        reports_match=reports.different == 0 and reports.missing == 0,
        final_artifacts_match=all(item.same for item in final_artifacts),
    )


def build_summary_from_work_home(
    work_home: Path,
    *,
    platform: str,
    design: str,
    variant: str,
    left_label: str,
    right_label: str,
    normalize_spef_date: bool,
) -> TclPythonAbSummary:
    left_root = work_home / left_label
    right_root = work_home / right_label
    rel = Path(platform) / design / variant
    return build_summary(
        left_results=left_root / "results" / rel,
        right_results=right_root / "results" / rel,
        left_reports=left_root / "reports" / rel,
        right_reports=right_root / "reports" / rel,
        left_logs=left_root / "logs" / rel,
        right_logs=right_root / "logs" / rel,
        left_label=left_label,
        right_label=right_label,
        normalize_spef_date=normalize_spef_date,
    )


def _artifact_digest(left: Path, right: Path, name: str, *, normalize_spef_date: bool) -> ArtifactDigest:
    left_exists = left.exists()
    right_exists = right.exists()
    left_sha = _sha256(left, normalize_spef_date=normalize_spef_date) if left_exists else ""
    right_sha = _sha256(right, normalize_spef_date=normalize_spef_date) if right_exists else ""
    return ArtifactDigest(
        name=name,
        left_sha256=left_sha,
        right_sha256=right_sha,
        same=left_exists and right_exists and left_sha == right_sha,
        left_exists=left_exists,
        right_exists=right_exists,
    )


def _compare_dirs_safely(left_dir: Path, right_dir: Path, *, normalize_spef_date: bool) -> DirectoryComparison:
    if left_dir.exists() and right_dir.exists():
        return compare_dirs(left_dir, right_dir, normalize_spef_date=normalize_spef_date)

    names: list[str]
    if left_dir.exists():
        names = sorted(path.name for path in left_dir.iterdir() if path.is_file())
    elif right_dir.exists():
        names = sorted(path.name for path in right_dir.iterdir() if path.is_file())
    else:
        names = ["<directory>"]

    rows: list[FileComparison] = []
    for name in names:
        left = left_dir / name
        right = right_dir / name
        left_exists = left.exists()
        right_exists = right.exists()
        rows.append(
            FileComparison(
                name=name,
                status="missing",
                left_exists=left_exists,
                right_exists=right_exists,
                left_size=left.stat().st_size if left_exists else None,
                right_size=right.stat().st_size if right_exists else None,
                left_sha256=_sha256(left, normalize_spef_date=normalize_spef_date) if left_exists else "",
                right_sha256=_sha256(right, normalize_spef_date=normalize_spef_date) if right_exists else "",
            )
        )
    return DirectoryComparison(
        left=str(left_dir),
        right=str(right_dir),
        total=len(rows),
        same=0,
        different=0,
        missing=len(rows),
        first_difference=rows[0].name if rows else "",
        files=rows,
    )


def _sha256(path: Path, *, normalize_spef_date: bool) -> str:
    digest = hashlib.sha256()
    if normalize_spef_date and path.suffix.lower() == ".spef":
        for line in path.read_bytes().splitlines(keepends=True):
            if line.lstrip().startswith(b"*DATE "):
                continue
            digest.update(line)
    else:
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _summarize_logs(log_dir: Path) -> LogSummary:
    detail_route_violations: list[str] = []
    antenna_summaries: list[str] = []
    pdnsim_connected_nets: list[str] = []
    error_lines: list[str] = []
    if not log_dir.exists():
        return LogSummary(str(log_dir), [], [], [], [f"{log_dir}: missing log directory"])

    for log_path in sorted(log_dir.glob("*.log")):
        for line_number, line in enumerate(log_path.read_text(errors="replace").splitlines(), start=1):
            text = line.strip()
            if not text:
                continue
            violation = VIOLATION_RE.search(text)
            if violation:
                detail_route_violations.append(f"{log_path.name}:{violation.group(1)}")
            antenna = ANTENNA_RE.search(text)
            if antenna:
                antenna_summaries.append(f"{log_path.name}:net={antenna.group(1)} pin={antenna.group(2)}")
            pdnsim = PDNSIM_RE.search(text)
            if pdnsim:
                pdnsim_connected_nets.append(f"{log_path.name}:{pdnsim.group(1)}")
            if ERROR_RE.search(text) and not _benign_error_line(text):
                error_lines.append(f"{log_path.name}:{line_number}: {text}")
                if len(error_lines) >= 20:
                    break
        if len(error_lines) >= 20:
            break
    return LogSummary(
        str(log_dir),
        detail_route_violations=detail_route_violations[-8:],
        antenna_summaries=antenna_summaries[-8:],
        pdnsim_connected_nets=sorted(set(pdnsim_connected_nets))[-8:],
        error_lines=error_lines,
    )


def _benign_error_line(text: str) -> bool:
    benign = (
        "error_file",
        "repair_design",
        "error diffusion",
        "errors are acceptable",
        "Error count:",
        "Found no routing errors",
    )
    return any(item.lower() in text.lower() for item in benign)


def _compare_log_errors(left_errors: list[str], right_errors: list[str]) -> LogErrorComparison:
    left_norm = [_normalize_error_line(line) for line in left_errors]
    right_norm = [_normalize_error_line(line) for line in right_errors]
    shared_counter = Counter(left_norm) & Counter(right_norm)
    left_only_counter = Counter(left_norm) - shared_counter
    right_only_counter = Counter(right_norm) - shared_counter
    return LogErrorComparison(
        shared=sorted(shared_counter.elements()),
        left_only=_counter_original_lines(left_errors, left_norm, left_only_counter),
        right_only=_counter_original_lines(right_errors, right_norm, right_only_counter),
    )


def _normalize_error_line(line: str) -> str:
    match = LOG_PREFIX_RE.match(line)
    if match:
        text = f"{match.group(1)}: {match.group(2)}"
    else:
        text = line
    text = YOSYS_ABC_TMP_RE.sub("/tmp/yosys-abc-<tmp>", text)
    return re.sub(r"\s+", " ", text).strip()


def _counter_original_lines(lines: list[str], normalized: list[str], wanted: Counter[str]) -> list[str]:
    remaining = Counter(wanted)
    kept: list[str] = []
    for line, norm in zip(lines, normalized):
        if remaining[norm] > 0:
            kept.append(line)
            remaining[norm] -= 1
    return kept


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize a Tcl-vs-Python ORFS A/B run.")
    parser.add_argument("--work-home", type=Path, help="A/B work root containing LEFT/ and RIGHT/ ORFS work homes.")
    parser.add_argument("--platform", help="ORFS platform name, for --work-home mode.")
    parser.add_argument("--design", help="ORFS design name, for --work-home mode.")
    parser.add_argument("--variant", default="base", help="ORFS flow variant. Default: base.")
    parser.add_argument("--left-label", default="tcl", help="Left run label/directory. Default: tcl.")
    parser.add_argument("--right-label", default="py", help="Right run label/directory. Default: py.")
    parser.add_argument("--left-results", type=Path, help="Explicit left results directory.")
    parser.add_argument("--right-results", type=Path, help="Explicit right results directory.")
    parser.add_argument("--left-reports", type=Path, help="Explicit left reports directory.")
    parser.add_argument("--right-reports", type=Path, help="Explicit right reports directory.")
    parser.add_argument("--left-logs", type=Path, help="Explicit left logs directory.")
    parser.add_argument("--right-logs", type=Path, help="Explicit right logs directory.")
    parser.add_argument("--normalize-spef-date", action="store_true", help="Ignore SPEF *DATE lines in hash comparisons.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument("--fail-on-errors", action="store_true", help="Return nonzero if either log tree has error-like lines.")
    parser.add_argument(
        "--fail-on-unshared-errors",
        action="store_true",
        help="Return nonzero if error-like lines are present on only one side after normalization.",
    )
    parser.add_argument("--fail-on-results-diff", action="store_true", help="Return nonzero if result files differ or are missing.")
    parser.add_argument("--fail-on-reports-diff", action="store_true", help="Return nonzero if report files differ or are missing.")
    parser.add_argument(
        "--fail-on-final-artifacts-diff",
        action="store_true",
        help="Return nonzero unless all final 6_final.* artifacts exist and match.",
    )
    args = parser.parse_args(argv)

    if args.work_home:
        if not args.platform or not args.design:
            parser.error("--work-home requires --platform and --design")
        summary = build_summary_from_work_home(
            args.work_home,
            platform=args.platform,
            design=args.design,
            variant=args.variant,
            left_label=args.left_label,
            right_label=args.right_label,
            normalize_spef_date=args.normalize_spef_date,
        )
    else:
        explicit = (
            args.left_results,
            args.right_results,
            args.left_reports,
            args.right_reports,
            args.left_logs,
            args.right_logs,
        )
        if any(path is None for path in explicit):
            parser.error("provide either --work-home or all explicit result/report/log directories")
        summary = build_summary(
            left_results=args.left_results,
            right_results=args.right_results,
            left_reports=args.left_reports,
            right_reports=args.right_reports,
            left_logs=args.left_logs,
            right_logs=args.right_logs,
            left_label=args.left_label,
            right_label=args.right_label,
            normalize_spef_date=args.normalize_spef_date,
        )

    if args.json:
        print(json.dumps(asdict(summary), indent=2, sort_keys=True))
    else:
        _print_summary(summary)
    if args.fail_on_errors and not summary.pass_like:
        return 1
    if args.fail_on_unshared_errors and (
        summary.log_error_comparison.left_only or summary.log_error_comparison.right_only
    ):
        return 1
    if args.fail_on_results_diff and not summary.results_match:
        return 1
    if args.fail_on_reports_diff and not summary.reports_match:
        return 1
    if args.fail_on_final_artifacts_diff and not summary.final_artifacts_match:
        return 1
    return 0


def _print_summary(summary: TclPythonAbSummary) -> None:
    print(f"{summary.left_label} vs {summary.right_label}: {'PASS-LIKE' if summary.pass_like else 'HAS-LOG-ERRORS'}")
    print(
        "match flags: "
        f"results={summary.results_match} "
        f"reports={summary.reports_match} "
        f"final_artifacts={summary.final_artifacts_match}"
    )
    _print_dir_summary("results", summary.results)
    _print_dir_summary("reports", summary.reports)
    if summary.log_error_comparison.shared:
        print(f"shared error-like lines: {len(summary.log_error_comparison.shared)}")
    if summary.log_error_comparison.left_only or summary.log_error_comparison.right_only:
        print(
            "unshared error-like lines: "
            f"{summary.left_label}={len(summary.log_error_comparison.left_only)} "
            f"{summary.right_label}={len(summary.log_error_comparison.right_only)}"
        )
    print("final artifacts:")
    for item in summary.final_artifacts:
        status = "same" if item.same else "different"
        if not item.left_exists or not item.right_exists:
            status = "missing"
        print(
            f"  {status:9} {item.name} "
            f"{item.left_sha256[:12] or '-'} {item.right_sha256[:12] or '-'}"
        )
    _print_log_summary(summary.left_label, summary.left_logs)
    _print_log_summary(summary.right_label, summary.right_logs)


def _print_dir_summary(name: str, result: DirectoryComparison) -> None:
    print(
        f"{name}: total={result.total} same={result.same} "
        f"different={result.different} missing={result.missing}"
    )
    if result.first_difference:
        print(f"{name}: first_difference={result.first_difference}")


def _print_log_summary(label: str, summary: LogSummary) -> None:
    print(f"{label} logs: {summary.log_dir}")
    if summary.detail_route_violations:
        print(f"  detail_route_violations={', '.join(summary.detail_route_violations)}")
    if summary.antenna_summaries:
        print(f"  antenna={', '.join(summary.antenna_summaries)}")
    if summary.pdnsim_connected_nets:
        print(f"  pdnsim_connected={', '.join(summary.pdnsim_connected_nets)}")
    if summary.error_lines:
        print("  error_like_lines:")
        for line in summary.error_lines[:8]:
            print(f"    {line}")


if __name__ == "__main__":
    raise SystemExit(main())
