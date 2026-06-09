# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class FirstDiff:
    index: int
    left: tuple[str, str, str] | None
    right: tuple[str, str, str] | None


@dataclass
class MultisetDiff:
    left_total: int
    right_total: int
    same_multiset: bool
    left_only_total: int
    right_only_total: int
    first_left_only: tuple[str, str, str] | None
    first_right_only: tuple[str, str, str] | None


@dataclass
class RtlilOrderSummary:
    left: str
    right: str
    left_autoidx: int | None
    right_autoidx: int | None
    same_autoidx: bool
    left_cells: int
    right_cells: int
    same_cell_tuples: bool
    same_type_order: bool
    same_type_counts: bool
    first_cell_diff: FirstDiff | None
    first_type_diff: FirstDiff | None
    left_type_extra: dict[str, int]
    right_type_extra: dict[str, int]
    auto_cells: MultisetDiff
    auto_wires: MultisetDiff

    @property
    def identical(self) -> bool:
        return self.same_cell_tuples

    @property
    def order_only_difference(self) -> bool:
        return (
            self.left_cells == self.right_cells
            and self.same_type_counts
            and not self.same_cell_tuples
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare Yosys RTLIL cell order and type-count differences.")
    parser.add_argument("left", help="First RTLIL file.")
    parser.add_argument("right", help="Second RTLIL file.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--expect",
        choices=("any", "same", "different", "order-only"),
        default="any",
        help="Optional expectation for script use.",
    )
    args = parser.parse_args(argv)

    summary = compare_rtlil_order(Path(args.left), Path(args.right))
    if args.json:
        print(json.dumps(asdict(summary), indent=2, sort_keys=True))
    else:
        _print_summary(summary)

    return 0 if _expectation_ok(summary, args.expect) else 1


def compare_rtlil_order(left_path: Path, right_path: Path) -> RtlilOrderSummary:
    left_text = left_path.read_text(errors="replace")
    right_text = right_path.read_text(errors="replace")
    left_cells = _cells(left_text)
    right_cells = _cells(right_text)
    left_wires = _wires(left_text)
    right_wires = _wires(right_text)
    left_types = [item[1] for item in left_cells]
    right_types = [item[1] for item in right_cells]
    left_type_counts = Counter(left_types)
    right_type_counts = Counter(right_types)
    left_autoidx = _autoidx(left_text)
    right_autoidx = _autoidx(right_text)
    return RtlilOrderSummary(
        left=str(left_path),
        right=str(right_path),
        left_autoidx=left_autoidx,
        right_autoidx=right_autoidx,
        same_autoidx=left_autoidx == right_autoidx,
        left_cells=len(left_cells),
        right_cells=len(right_cells),
        same_cell_tuples=left_cells == right_cells,
        same_type_order=left_types == right_types,
        same_type_counts=left_type_counts == right_type_counts,
        first_cell_diff=_first_diff(left_cells, right_cells),
        first_type_diff=_first_diff([(m, t, "") for m, t, _ in left_cells], [(m, t, "") for m, t, _ in right_cells]),
        left_type_extra=dict(left_type_counts - right_type_counts),
        right_type_extra=dict(right_type_counts - left_type_counts),
        auto_cells=_multiset_diff(
            [item for item in left_cells if item[2].startswith("$auto$")],
            [item for item in right_cells if item[2].startswith("$auto$")],
        ),
        auto_wires=_multiset_diff(
            [item for item in left_wires if item[2].startswith("$auto$")],
            [item for item in right_wires if item[2].startswith("$auto$")],
        ),
    )


def _autoidx(text: str) -> int | None:
    for line in text.splitlines():
        if line.startswith("autoidx "):
            try:
                return int(line.split()[1])
            except (IndexError, ValueError):
                return None
    return None


def _cells(text: str) -> list[tuple[str, str, str]]:
    cells: list[tuple[str, str, str]] = []
    module = ""
    for line in text.splitlines():
        if line.startswith("module "):
            module = line.split(None, 1)[1]
        elif line.startswith("  cell "):
            parts = line.split()
            if len(parts) >= 3:
                cells.append((module, parts[1], parts[2]))
    return cells


def _wires(text: str) -> list[tuple[str, str, str]]:
    wires: list[tuple[str, str, str]] = []
    module = ""
    for line in text.splitlines():
        if line.startswith("module "):
            module = line.split(None, 1)[1]
        elif line.startswith("  wire "):
            parts = line.split()
            if len(parts) >= 2:
                wires.append((module, "wire", parts[-1]))
    return wires


def _multiset_diff(left: list[tuple[str, str, str]], right: list[tuple[str, str, str]]) -> MultisetDiff:
    left_counter = Counter(left)
    right_counter = Counter(right)
    left_only = left_counter - right_counter
    right_only = right_counter - left_counter
    return MultisetDiff(
        left_total=len(left),
        right_total=len(right),
        same_multiset=left_counter == right_counter,
        left_only_total=sum(left_only.values()),
        right_only_total=sum(right_only.values()),
        first_left_only=next(iter(left_only), None),
        first_right_only=next(iter(right_only), None),
    )


def _first_diff(left: list[tuple[str, str, str]], right: list[tuple[str, str, str]]) -> FirstDiff | None:
    for index, (left_item, right_item) in enumerate(zip(left, right)):
        if left_item != right_item:
            return FirstDiff(index=index, left=left_item, right=right_item)
    if len(left) != len(right):
        index = min(len(left), len(right))
        return FirstDiff(
            index=index,
            left=left[index] if index < len(left) else None,
            right=right[index] if index < len(right) else None,
        )
    return None


def _print_summary(summary: RtlilOrderSummary) -> None:
    print("[orfs-yosys-rtlil-order] summary")
    print(f"  left:  {summary.left}")
    print(f"  right: {summary.right}")
    print(f"  autoidx: left={summary.left_autoidx} right={summary.right_autoidx} same={summary.same_autoidx}")
    print(f"  cells: left={summary.left_cells} right={summary.right_cells}")
    print(f"  same cell tuples: {summary.same_cell_tuples}")
    print(f"  same type order:  {summary.same_type_order}")
    print(f"  same type counts: {summary.same_type_counts}")
    if summary.first_cell_diff:
        _print_diff("first cell diff", summary.first_cell_diff)
    if summary.first_type_diff:
        _print_diff("first type diff", summary.first_type_diff)
    if summary.left_type_extra:
        print(f"  type-count extra in left:  {summary.left_type_extra}")
    if summary.right_type_extra:
        print(f"  type-count extra in right: {summary.right_type_extra}")
    _print_multiset("auto cell names", summary.auto_cells)
    _print_multiset("auto wire names", summary.auto_wires)
    print(f"  order-only difference: {summary.order_only_difference}")


def _print_multiset(label: str, diff: MultisetDiff) -> None:
    print(
        f"  {label}: "
        f"left={diff.left_total} right={diff.right_total} "
        f"same_multiset={diff.same_multiset} "
        f"left_only={diff.left_only_total} right_only={diff.right_only_total}"
    )
    if diff.first_left_only:
        print(f"    first left-only:  {diff.first_left_only}")
    if diff.first_right_only:
        print(f"    first right-only: {diff.first_right_only}")


def _print_diff(label: str, diff: FirstDiff) -> None:
    print(f"  {label} at index {diff.index}:")
    print(f"    left:  {diff.left}")
    print(f"    right: {diff.right}")


def _expectation_ok(summary: RtlilOrderSummary, expectation: str) -> bool:
    if expectation == "any":
        return True
    if expectation == "same":
        return summary.identical
    if expectation == "different":
        return not summary.identical
    if expectation == "order-only":
        return summary.order_only_difference
    raise ValueError(f"unknown expectation {expectation!r}")


if __name__ == "__main__":
    raise SystemExit(main())
