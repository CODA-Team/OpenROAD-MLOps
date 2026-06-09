# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path


TECHMAP_START_RE = re.compile(r"\bExecuting TECHMAP pass\b")
TECHMAP_END_RE = re.compile(r"\bNo more expansions possible\.")
EXTMAPPER_RE = re.compile(r"Using extmapper (?P<mapper>\S+) for cells of type (?P<cell_type>\S+)\.")
TEMPLATE_RE = re.compile(r"Using template (?P<mapper>.+?) for cells of type (?P<cell_type>\S+)\.")


@dataclass
class TechmapUse:
    line: int
    kind: str
    mapper: str
    cell_type: str


@dataclass
class TechmapBlock:
    index: int
    start_line: int
    end_line: int
    uses: list[TechmapUse]

    @property
    def type_order(self) -> list[str]:
        return [use.cell_type for use in self.uses]


@dataclass
class FirstOrderDiff:
    index: int
    left: str | None
    right: str | None


@dataclass
class TechmapLogSummary:
    left: str
    right: str
    left_blocks: list[TechmapBlock]
    right_blocks: list[TechmapBlock]
    selected_left_block: int | None
    selected_right_block: int | None
    same_type_order: bool
    same_use_tuples: bool
    first_type_diff: FirstOrderDiff | None
    block_comparisons: list[TechmapBlockComparison]
    first_different_block: TechmapBlockComparison | None
    all_use_tuples_same: bool

    @property
    def identical(self) -> bool:
        return self.same_use_tuples

    @property
    def has_difference(self) -> bool:
        return not self.identical


@dataclass
class TechmapBlockComparison:
    index: int
    left_block: int | None
    right_block: int | None
    left_start_line: int | None
    right_start_line: int | None
    left_use_count: int
    right_use_count: int
    same_type_order: bool
    same_use_tuples: bool
    first_type_diff: FirstOrderDiff | None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare Yosys techmap cell-type usage order from two logs.")
    parser.add_argument("left", help="First Yosys log.")
    parser.add_argument("right", help="Second Yosys log.")
    parser.add_argument(
        "--block",
        type=int,
        default=None,
        help="Compare this zero-based techmap block. Default compares the first block that has mapping messages.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--all-blocks",
        action="store_true",
        help="Apply --expect to every same-index techmap block instead of only the selected block.",
    )
    parser.add_argument(
        "--expect",
        choices=("any", "same", "different"),
        default="any",
        help="Optional expectation for script use.",
    )
    args = parser.parse_args(argv)

    summary = compare_techmap_logs(Path(args.left), Path(args.right), block=args.block)
    if args.json:
        print(json.dumps(asdict(summary), indent=2, sort_keys=True))
    else:
        _print_summary(summary)

    return 0 if _expectation_ok(summary, args.expect, all_blocks=args.all_blocks) else 1


def compare_techmap_logs(left_path: Path, right_path: Path, block: int | None = None) -> TechmapLogSummary:
    left_blocks = parse_techmap_blocks(left_path)
    right_blocks = parse_techmap_blocks(right_path)
    left_block = _select_block(left_blocks, block)
    right_block = _select_block(right_blocks, block)
    left_order = left_block.type_order if left_block else []
    right_order = right_block.type_order if right_block else []
    left_tuples = _use_tuples(left_block)
    right_tuples = _use_tuples(right_block)
    block_comparisons = _compare_all_blocks(left_blocks, right_blocks)
    first_different_block = next((item for item in block_comparisons if not item.same_use_tuples), None)
    return TechmapLogSummary(
        left=str(left_path),
        right=str(right_path),
        left_blocks=left_blocks,
        right_blocks=right_blocks,
        selected_left_block=left_block.index if left_block else None,
        selected_right_block=right_block.index if right_block else None,
        same_type_order=left_order == right_order,
        same_use_tuples=left_tuples == right_tuples,
        first_type_diff=_first_type_diff(left_order, right_order),
        block_comparisons=block_comparisons,
        first_different_block=first_different_block,
        all_use_tuples_same=first_different_block is None,
    )


def parse_techmap_blocks(path: Path) -> list[TechmapBlock]:
    blocks: list[TechmapBlock] = []
    current_start = 0
    current_uses: list[TechmapUse] = []
    in_block = False

    for line_number, line in enumerate(path.read_text(errors="replace").splitlines(), start=1):
        if TECHMAP_START_RE.search(line):
            if in_block:
                blocks.append(
                    TechmapBlock(
                        index=len(blocks),
                        start_line=current_start,
                        end_line=line_number - 1,
                        uses=current_uses,
                    )
                )
            current_start = line_number
            current_uses = []
            in_block = True
            continue

        if not in_block:
            continue

        use = _parse_use(line_number, line)
        if use:
            current_uses.append(use)

        if TECHMAP_END_RE.search(line):
            blocks.append(
                TechmapBlock(
                    index=len(blocks),
                    start_line=current_start,
                    end_line=line_number,
                    uses=current_uses,
                )
            )
            in_block = False

    if in_block:
        blocks.append(
            TechmapBlock(
                index=len(blocks),
                start_line=current_start,
                end_line=line_number if "line_number" in locals() else current_start,
                uses=current_uses,
            )
        )
    return blocks


def _parse_use(line_number: int, line: str) -> TechmapUse | None:
    match = EXTMAPPER_RE.search(line)
    if match:
        return TechmapUse(
            line=line_number,
            kind="extmapper",
            mapper=match.group("mapper"),
            cell_type=match.group("cell_type"),
        )
    match = TEMPLATE_RE.search(line)
    if match:
        return TechmapUse(
            line=line_number,
            kind="template",
            mapper=match.group("mapper"),
            cell_type=match.group("cell_type"),
        )
    return None


def _select_block(blocks: list[TechmapBlock], index: int | None) -> TechmapBlock | None:
    if index is not None:
        if index < 0 or index >= len(blocks):
            return None
        return blocks[index]
    for block in blocks:
        if block.uses:
            return block
    return blocks[0] if blocks else None


def _use_tuples(block: TechmapBlock | None) -> list[tuple[str, str, str]]:
    if block is None:
        return []
    return [(use.kind, use.mapper, use.cell_type) for use in block.uses]


def _compare_all_blocks(left_blocks: list[TechmapBlock], right_blocks: list[TechmapBlock]) -> list[TechmapBlockComparison]:
    comparisons: list[TechmapBlockComparison] = []
    for index in range(max(len(left_blocks), len(right_blocks))):
        left = left_blocks[index] if index < len(left_blocks) else None
        right = right_blocks[index] if index < len(right_blocks) else None
        left_order = left.type_order if left else []
        right_order = right.type_order if right else []
        left_tuples = _use_tuples(left)
        right_tuples = _use_tuples(right)
        comparisons.append(
            TechmapBlockComparison(
                index=index,
                left_block=left.index if left else None,
                right_block=right.index if right else None,
                left_start_line=left.start_line if left else None,
                right_start_line=right.start_line if right else None,
                left_use_count=len(left_tuples),
                right_use_count=len(right_tuples),
                same_type_order=left_order == right_order,
                same_use_tuples=left_tuples == right_tuples,
                first_type_diff=_first_type_diff(left_order, right_order),
            )
        )
    return comparisons


def _first_type_diff(left: list[str], right: list[str]) -> FirstOrderDiff | None:
    for index, (left_type, right_type) in enumerate(zip(left, right)):
        if left_type != right_type:
            return FirstOrderDiff(index=index, left=left_type, right=right_type)
    if len(left) != len(right):
        index = min(len(left), len(right))
        return FirstOrderDiff(
            index=index,
            left=left[index] if index < len(left) else None,
            right=right[index] if index < len(right) else None,
        )
    return None


def _print_summary(summary: TechmapLogSummary) -> None:
    print("[orfs-yosys-techmap-log] summary")
    print(f"  left:  {summary.left}")
    print(f"  right: {summary.right}")
    print(f"  blocks: left={len(summary.left_blocks)} right={len(summary.right_blocks)}")
    print(f"  selected blocks: left={summary.selected_left_block} right={summary.selected_right_block}")
    print(f"  same type order: {summary.same_type_order}")
    print(f"  same use tuples: {summary.same_use_tuples}")
    print(f"  all block use tuples same: {summary.all_use_tuples_same}")
    left_block = _selected(summary.left_blocks, summary.selected_left_block)
    right_block = _selected(summary.right_blocks, summary.selected_right_block)
    if left_block:
        print(f"  left order:  {' '.join(left_block.type_order)}")
    if right_block:
        print(f"  right order: {' '.join(right_block.type_order)}")
    if summary.first_type_diff:
        print(f"  first type diff at index {summary.first_type_diff.index}:")
        print(f"    left:  {summary.first_type_diff.left}")
        print(f"    right: {summary.first_type_diff.right}")
    if summary.first_different_block:
        diff = summary.first_different_block
        print(f"  first different block: {diff.index}")
        print(
            "    "
            f"left line/use-count: {diff.left_start_line}/{diff.left_use_count}, "
            f"right line/use-count: {diff.right_start_line}/{diff.right_use_count}"
        )
        if diff.first_type_diff:
            print(
                "    "
                f"type diff index {diff.first_type_diff.index}: "
                f"{diff.first_type_diff.left} vs {diff.first_type_diff.right}"
            )


def _selected(blocks: list[TechmapBlock], index: int | None) -> TechmapBlock | None:
    if index is None:
        return None
    if index < 0 or index >= len(blocks):
        return None
    return blocks[index]


def _expectation_ok(summary: TechmapLogSummary, expectation: str, *, all_blocks: bool = False) -> bool:
    if expectation == "any":
        return True
    if expectation == "same":
        return summary.all_use_tuples_same if all_blocks else summary.identical
    if expectation == "different":
        return (not summary.all_use_tuples_same) if all_blocks else summary.has_difference
    raise ValueError(f"unknown expectation {expectation!r}")


if __name__ == "__main__":
    raise SystemExit(main())
