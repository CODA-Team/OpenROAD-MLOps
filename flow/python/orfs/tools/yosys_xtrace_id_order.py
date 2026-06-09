# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path


NEW_ID_RE = re.compile(r"#X# New IdString '(?P<name>.+)' with index (?P<index>-?\d+)\.")


@dataclass
class IdStringCreation:
    name: str
    index: int
    line: int


@dataclass
class XtraceIdOrderSummary:
    log: str
    names: list[str]
    patterns: list[str]
    creations: list[IdStringCreation]
    missing: list[str]
    total_matches: int


@dataclass
class XtraceFirstNameDiff:
    index: int
    left: str | None
    right: str | None
    left_id_index: int | None
    right_id_index: int | None
    left_line: int | None
    right_line: int | None


@dataclass
class XtraceIdOrderComparison:
    left: str
    right: str
    names: list[str]
    patterns: list[str]
    left_creations: list[IdStringCreation]
    right_creations: list[IdStringCreation]
    left_total_matches: int
    right_total_matches: int
    left_missing: list[str]
    right_missing: list[str]
    same_name_order: bool
    first_name_diff: XtraceFirstNameDiff | None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract selected IdString creation order from a Yosys xtrace log.")
    parser.add_argument("log", help="Yosys log generated with ORFS_YOSYS_XTRACE=1.")
    parser.add_argument("right_log", nargs="?", help="Optional second xtrace log to compare against the first.")
    parser.add_argument(
        "--name",
        dest="names",
        action="append",
        default=[],
        help="IdString name to report, for example '$xor'. May be passed multiple times.",
    )
    parser.add_argument(
        "--pattern",
        dest="patterns",
        action="append",
        default=[],
        help="Regular expression for IdString names to report. May be passed multiple times.",
    )
    parser.add_argument("--limit", type=int, default=40, help="Maximum matching creations to print.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--expect",
        choices=("any", "same", "different"),
        default="any",
        help="Optional expectation for comparing two logs.",
    )
    args = parser.parse_args(argv)

    patterns = args.patterns or ([] if args.names else [r"^\$auto\$simplemap\.cc:"])
    if args.right_log:
        summary = compare_id_order(Path(args.log), Path(args.right_log), args.names, patterns, limit=args.limit)
        if args.json:
            print(json.dumps(asdict(summary), indent=2, sort_keys=True))
        else:
            _print_comparison(summary)
        return 0 if _expectation_ok(summary, args.expect) else 1

    summary = extract_id_order(Path(args.log), args.names, patterns, limit=args.limit)
    if args.json:
        print(json.dumps(asdict(summary), indent=2, sort_keys=True))
    else:
        _print_summary(summary)
    if args.expect == "same":
        return 0 if not summary.missing else 1
    return 0 if not summary.missing else 1


def extract_id_order(log: Path, names: list[str], patterns: list[str] | None = None, limit: int = 40) -> XtraceIdOrderSummary:
    wanted = set(names)
    compiled = [re.compile(pattern) for pattern in patterns or []]
    found_exact: dict[str, IdStringCreation] = {}
    found_matches: list[IdStringCreation] = []
    for line_number, line in enumerate(log.read_text(errors="replace").splitlines(), start=1):
        match = NEW_ID_RE.search(line)
        if not match:
            continue
        name = match.group("name")
        creation = IdStringCreation(name=name, index=int(match.group("index")), line=line_number)
        if name in wanted and name not in found_exact:
            found_exact[name] = creation
        if compiled and any(pattern.search(name) for pattern in compiled):
            found_matches.append(creation)
    creations = sorted([*found_exact.values(), *found_matches], key=lambda item: item.index)
    total_matches = len(creations)
    if limit >= 0:
        creations = creations[:limit]
    return XtraceIdOrderSummary(
        log=str(log),
        names=names,
        patterns=patterns or [],
        creations=creations,
        missing=[name for name in names if name not in found_exact],
        total_matches=total_matches,
    )


def compare_id_order(
    left_log: Path,
    right_log: Path,
    names: list[str],
    patterns: list[str] | None = None,
    limit: int = 40,
) -> XtraceIdOrderComparison:
    left_full = extract_id_order(left_log, names, patterns, limit=-1)
    right_full = extract_id_order(right_log, names, patterns, limit=-1)
    left_names = [item.name for item in left_full.creations]
    right_names = [item.name for item in right_full.creations]
    first_diff = _first_name_diff(left_full.creations, right_full.creations)
    left_creations = left_full.creations[:limit] if limit >= 0 else left_full.creations
    right_creations = right_full.creations[:limit] if limit >= 0 else right_full.creations
    return XtraceIdOrderComparison(
        left=str(left_log),
        right=str(right_log),
        names=names,
        patterns=patterns or [],
        left_creations=left_creations,
        right_creations=right_creations,
        left_total_matches=len(left_names),
        right_total_matches=len(right_names),
        left_missing=left_full.missing,
        right_missing=right_full.missing,
        same_name_order=left_names == right_names,
        first_name_diff=first_diff,
    )


def _first_name_diff(left: list[IdStringCreation], right: list[IdStringCreation]) -> XtraceFirstNameDiff | None:
    for index, (left_item, right_item) in enumerate(zip(left, right)):
        if left_item.name != right_item.name:
            return XtraceFirstNameDiff(
                index=index,
                left=left_item.name,
                right=right_item.name,
                left_id_index=left_item.index,
                right_id_index=right_item.index,
                left_line=left_item.line,
                right_line=right_item.line,
            )
    if len(left) != len(right):
        index = min(len(left), len(right))
        left_item = left[index] if index < len(left) else None
        right_item = right[index] if index < len(right) else None
        return XtraceFirstNameDiff(
            index=index,
            left=left_item.name if left_item else None,
            right=right_item.name if right_item else None,
            left_id_index=left_item.index if left_item else None,
            right_id_index=right_item.index if right_item else None,
            left_line=left_item.line if left_item else None,
            right_line=right_item.line if right_item else None,
        )
    return None


def _print_summary(summary: XtraceIdOrderSummary) -> None:
    print("[orfs-yosys-xtrace-id-order] summary")
    print(f"  log: {summary.log}")
    if summary.names:
        print(f"  exact names: {' '.join(summary.names)}")
    if summary.patterns:
        print(f"  patterns: {' '.join(summary.patterns)}")
    print(f"  total matches: {summary.total_matches}")
    if summary.creations:
        print("  creation order by IdString index:")
        for item in summary.creations:
            print(f"    {item.index:6d} line {item.line:6d} {item.name}")
    if summary.missing:
        print(f"  missing: {' '.join(summary.missing)}")


def _print_comparison(summary: XtraceIdOrderComparison) -> None:
    print("[orfs-yosys-xtrace-id-order] comparison")
    print(f"  left:  {summary.left}")
    print(f"  right: {summary.right}")
    if summary.names:
        print(f"  exact names: {' '.join(summary.names)}")
    if summary.patterns:
        print(f"  patterns: {' '.join(summary.patterns)}")
    print(f"  total matches: left={summary.left_total_matches} right={summary.right_total_matches}")
    print(f"  same name order: {summary.same_name_order}")
    if summary.first_name_diff:
        diff = summary.first_name_diff
        print(f"  first name diff at filtered index {diff.index}:")
        print(f"    left:  {diff.left} (IdString index {diff.left_id_index}, line {diff.left_line})")
        print(f"    right: {diff.right} (IdString index {diff.right_id_index}, line {diff.right_line})")
    if summary.left_creations:
        print("  left creation sample:")
        for item in summary.left_creations:
            print(f"    {item.index:6d} line {item.line:6d} {item.name}")
    if summary.right_creations:
        print("  right creation sample:")
        for item in summary.right_creations:
            print(f"    {item.index:6d} line {item.line:6d} {item.name}")
    if summary.left_missing:
        print(f"  left missing: {' '.join(summary.left_missing)}")
    if summary.right_missing:
        print(f"  right missing: {' '.join(summary.right_missing)}")


def _expectation_ok(summary: XtraceIdOrderComparison, expectation: str) -> bool:
    if expectation == "any":
        return True
    if expectation == "same":
        return summary.same_name_order
    if expectation == "different":
        return not summary.same_name_order
    raise ValueError(f"unknown expectation {expectation!r}")


if __name__ == "__main__":
    raise SystemExit(main())
