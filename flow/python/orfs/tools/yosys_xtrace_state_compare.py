# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path


NEW_ID_RE = re.compile(r"#X# New IdString '(?P<name>.+)' with index (?P<index>-?\d+)\.")
DEFAULT_WATCH_NAMES = (r"\$pos", r"\$fa", r"\$lcu", r"\$xor")


@dataclass(frozen=True)
class IdStringStateEntry:
    name: str
    index: int
    line: int
    rank: int


@dataclass(frozen=True)
class FirstNameOrderDiff:
    rank: int
    left: IdStringStateEntry | None
    right: IdStringStateEntry | None


@dataclass(frozen=True)
class WatchedNameComparison:
    name: str
    left: IdStringStateEntry | None
    right: IdStringStateEntry | None
    index_delta: int | None
    rank_delta: int | None


@dataclass(frozen=True)
class XtraceState:
    log: str
    anchor_pattern: str
    anchor_occurrence: int
    anchor_line: int | None
    total_creations: int


@dataclass(frozen=True)
class XtraceStateComparison:
    left: XtraceState
    right: XtraceState
    same_name_order: bool
    common_name_count: int
    left_only_count: int
    right_only_count: int
    first_name_order_diff: FirstNameOrderDiff | None
    watched_names: list[WatchedNameComparison]
    largest_rank_deltas: list[WatchedNameComparison]
    left_only_sample: list[IdStringStateEntry]
    right_only_sample: list[IdStringStateEntry]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare Yosys xtrace IdString state at a log anchor."
    )
    parser.add_argument("left", help="First Yosys xtrace log.")
    parser.add_argument("right", help="Second Yosys xtrace log.")
    parser.add_argument(
        "--anchor",
        default="",
        help="Regex anchor. Only New IdString entries before this occurrence are included; empty means full log.",
    )
    parser.add_argument(
        "--occurrence",
        type=int,
        default=1,
        help="One-based anchor occurrence to stop before.",
    )
    parser.add_argument(
        "--watch",
        action="append",
        default=[],
        help="Exact IdString name to report. Defaults to ORFS techmap tail names.",
    )
    parser.add_argument("--sample", type=int, default=10, help="Sample size for printed one-sided names and rank deltas.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--expect",
        choices=("any", "same", "different"),
        default="any",
        help="Optional expectation for name order at the selected state.",
    )
    args = parser.parse_args(argv)

    summary = compare_xtrace_state(
        Path(args.left),
        Path(args.right),
        anchor_pattern=args.anchor,
        anchor_occurrence=args.occurrence,
        watch_names=args.watch or list(DEFAULT_WATCH_NAMES),
        sample=args.sample,
    )
    if args.json:
        print(json.dumps(asdict(summary), indent=2, sort_keys=True))
    else:
        _print_summary(summary)

    return 0 if _expectation_ok(summary, args.expect) else 1


def compare_xtrace_state(
    left_log: Path,
    right_log: Path,
    *,
    anchor_pattern: str = "",
    anchor_occurrence: int = 1,
    watch_names: list[str] | None = None,
    sample: int = 10,
) -> XtraceStateComparison:
    left_state, left_entries = _state_at_anchor(left_log, anchor_pattern, anchor_occurrence)
    right_state, right_entries = _state_at_anchor(right_log, anchor_pattern, anchor_occurrence)
    left_by_name = {entry.name: entry for entry in left_entries}
    right_by_name = {entry.name: entry for entry in right_entries}
    left_names = [entry.name for entry in left_entries]
    right_names = [entry.name for entry in right_entries]
    common_names = set(left_by_name) & set(right_by_name)
    left_only = [entry for entry in left_entries if entry.name not in right_by_name]
    right_only = [entry for entry in right_entries if entry.name not in left_by_name]
    watched = [
        _compare_name(name, left_by_name.get(name), right_by_name.get(name))
        for name in (watch_names or [])
    ]
    common_deltas = [
        _compare_name(name, left_by_name[name], right_by_name[name])
        for name in common_names
        if left_by_name[name].rank != right_by_name[name].rank
    ]
    common_deltas.sort(key=lambda item: abs(item.rank_delta or 0), reverse=True)
    return XtraceStateComparison(
        left=left_state,
        right=right_state,
        same_name_order=left_names == right_names,
        common_name_count=len(common_names),
        left_only_count=len(left_only),
        right_only_count=len(right_only),
        first_name_order_diff=_first_name_order_diff(left_entries, right_entries),
        watched_names=watched,
        largest_rank_deltas=common_deltas[:sample],
        left_only_sample=left_only[:sample],
        right_only_sample=right_only[:sample],
    )


def _state_at_anchor(log: Path, anchor_pattern: str, anchor_occurrence: int) -> tuple[XtraceState, list[IdStringStateEntry]]:
    if anchor_occurrence < 1:
        raise ValueError("--occurrence must be >= 1")
    anchor = re.compile(anchor_pattern) if anchor_pattern else None
    seen_anchors = 0
    anchor_line: int | None = None
    by_name: dict[str, tuple[int, int]] = {}
    for line_number, line in enumerate(log.read_text(errors="replace").splitlines(), start=1):
        if anchor and anchor.search(line):
            seen_anchors += 1
            if seen_anchors == anchor_occurrence:
                anchor_line = line_number
                break
        match = NEW_ID_RE.search(line)
        if not match:
            continue
        name = match.group("name")
        if name not in by_name:
            by_name[name] = (int(match.group("index")), line_number)
    sorted_items = sorted(by_name.items(), key=lambda item: (item[1][0], item[0]))
    entries = [
        IdStringStateEntry(name=name, index=index, line=line, rank=rank)
        for rank, (name, (index, line)) in enumerate(sorted_items)
    ]
    return (
        XtraceState(
            log=str(log),
            anchor_pattern=anchor_pattern,
            anchor_occurrence=anchor_occurrence,
            anchor_line=anchor_line,
            total_creations=len(entries),
        ),
        entries,
    )


def _compare_name(name: str, left: IdStringStateEntry | None, right: IdStringStateEntry | None) -> WatchedNameComparison:
    return WatchedNameComparison(
        name=name,
        left=left,
        right=right,
        index_delta=None if not left or not right else left.index - right.index,
        rank_delta=None if not left or not right else left.rank - right.rank,
    )


def _first_name_order_diff(
    left: list[IdStringStateEntry],
    right: list[IdStringStateEntry],
) -> FirstNameOrderDiff | None:
    for rank, (left_entry, right_entry) in enumerate(zip(left, right)):
        if left_entry.name != right_entry.name:
            return FirstNameOrderDiff(rank=rank, left=left_entry, right=right_entry)
    if len(left) != len(right):
        rank = min(len(left), len(right))
        return FirstNameOrderDiff(
            rank=rank,
            left=left[rank] if rank < len(left) else None,
            right=right[rank] if rank < len(right) else None,
        )
    return None


def _print_summary(summary: XtraceStateComparison) -> None:
    print("[orfs-yosys-xtrace-state] summary")
    print(f"  left:  {summary.left.log}")
    print(f"  right: {summary.right.log}")
    if summary.left.anchor_pattern:
        print(
            "  anchor: "
            f"{summary.left.anchor_pattern!r} occurrence {summary.left.anchor_occurrence}, "
            f"lines left={summary.left.anchor_line} right={summary.right.anchor_line}"
        )
    else:
        print("  anchor: full log")
    print(f"  creations: left={summary.left.total_creations} right={summary.right.total_creations}")
    print(f"  same name order: {summary.same_name_order}")
    print(
        "  common/one-sided names: "
        f"common={summary.common_name_count} "
        f"left-only={summary.left_only_count} "
        f"right-only={summary.right_only_count}"
    )
    if summary.first_name_order_diff:
        diff = summary.first_name_order_diff
        print(f"  first name-order diff at rank {diff.rank}:")
        print(f"    left:  {_entry_text(diff.left)}")
        print(f"    right: {_entry_text(diff.right)}")
    if summary.watched_names:
        print("  watched names:")
        for item in summary.watched_names:
            print(
                f"    {item.name}: "
                f"left={_entry_text(item.left)} "
                f"right={_entry_text(item.right)} "
                f"index_delta={item.index_delta} rank_delta={item.rank_delta}"
            )
    if summary.largest_rank_deltas:
        print("  largest common-name rank deltas:")
        for item in summary.largest_rank_deltas:
            print(
                f"    {item.name}: "
                f"left_rank={item.left.rank if item.left else 'n/a'} "
                f"right_rank={item.right.rank if item.right else 'n/a'} "
                f"rank_delta={item.rank_delta}"
            )
    if summary.left_only_sample:
        print("  left-only sample:")
        for item in summary.left_only_sample:
            print(f"    {_entry_text(item)}")
    if summary.right_only_sample:
        print("  right-only sample:")
        for item in summary.right_only_sample:
            print(f"    {_entry_text(item)}")


def _entry_text(entry: IdStringStateEntry | None) -> str:
    if entry is None:
        return "missing"
    return f"rank {entry.rank} index {entry.index} line {entry.line} {entry.name}"


def _expectation_ok(summary: XtraceStateComparison, expectation: str) -> bool:
    if expectation == "any":
        return True
    if expectation == "same":
        return summary.same_name_order
    if expectation == "different":
        return not summary.same_name_order
    raise ValueError(f"unknown expectation {expectation!r}")


if __name__ == "__main__":
    raise SystemExit(main())
