# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class BlifNode:
    line: int
    kind: str
    tokens: list[str]
    covers: list[str]

    @property
    def signature(self) -> str:
        if self.kind == ".names":
            inputs = max(len(self.tokens) - 1, 0)
            cover = "|".join(self.covers)
            return f"{self.kind}/{inputs}/{cover}"
        return f"{self.kind}/{' '.join(self.tokens)}"


@dataclass(frozen=True)
class BlifSummary:
    path: str
    sha256: str
    line_count: int
    model: str
    input_count: int
    output_count: int
    node_count: int
    kind_counts: dict[str, int]
    signature_counts: dict[str, int]


@dataclass(frozen=True)
class FirstNodeDiff:
    index: int
    left: BlifNode | None
    right: BlifNode | None


@dataclass(frozen=True)
class BlifComparison:
    left: BlifSummary
    right: BlifSummary
    same_sha256: bool
    same_interface_counts: bool
    same_kind_counts: bool
    same_signature_counts: bool
    same_node_signatures_order: bool
    first_node_signature_diff: FirstNodeDiff | None
    left_signature_extra: dict[str, int]
    right_signature_extra: dict[str, int]

    @property
    def identical(self) -> bool:
        return self.same_sha256

    @property
    def order_or_name_only(self) -> bool:
        return (
            not self.same_sha256
            and self.same_interface_counts
            and self.same_kind_counts
            and self.same_signature_counts
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare Yosys/ABC BLIF files without rerunning Yosys.")
    parser.add_argument("left", help="First BLIF file.")
    parser.add_argument("right", help="Second BLIF file.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--expect",
        choices=("any", "same", "different", "order-or-name-only"),
        default="any",
        help="Optional expectation for script use.",
    )
    args = parser.parse_args(argv)

    comparison = compare_blif(Path(args.left), Path(args.right))
    if args.json:
        print(json.dumps(asdict(comparison), indent=2, sort_keys=True))
    else:
        _print_comparison(comparison)
    return 0 if _expectation_ok(comparison, args.expect) else 1


def compare_blif(left_path: Path, right_path: Path) -> BlifComparison:
    left_summary, left_nodes = parse_blif(left_path)
    right_summary, right_nodes = parse_blif(right_path)
    left_signatures = [node.signature for node in left_nodes]
    right_signatures = [node.signature for node in right_nodes]
    left_signature_counts = Counter(left_signatures)
    right_signature_counts = Counter(right_signatures)
    return BlifComparison(
        left=left_summary,
        right=right_summary,
        same_sha256=left_summary.sha256 == right_summary.sha256,
        same_interface_counts=(
            left_summary.input_count == right_summary.input_count
            and left_summary.output_count == right_summary.output_count
        ),
        same_kind_counts=left_summary.kind_counts == right_summary.kind_counts,
        same_signature_counts=left_signature_counts == right_signature_counts,
        same_node_signatures_order=left_signatures == right_signatures,
        first_node_signature_diff=_first_node_signature_diff(left_nodes, right_nodes),
        left_signature_extra=dict(left_signature_counts - right_signature_counts),
        right_signature_extra=dict(right_signature_counts - left_signature_counts),
    )


def parse_blif(path: Path) -> tuple[BlifSummary, list[BlifNode]]:
    lines = path.read_text(errors="replace").splitlines()
    model = ""
    inputs: list[str] = []
    outputs: list[str] = []
    nodes: list[BlifNode] = []
    index = 0
    while index < len(lines):
        line_number = index + 1
        line = lines[index].strip()
        if not line or line.startswith("#"):
            index += 1
            continue
        tokens = line.split()
        kind = tokens[0]
        if kind == ".model" and len(tokens) > 1:
            model = tokens[1]
        elif kind == ".inputs":
            inputs.extend(tokens[1:])
        elif kind == ".outputs":
            outputs.extend(tokens[1:])
        elif kind == ".names":
            covers: list[str] = []
            index += 1
            while index < len(lines):
                cover_line = lines[index].strip()
                if not cover_line or cover_line.startswith("#"):
                    index += 1
                    continue
                if cover_line.startswith("."):
                    break
                covers.append(" ".join(cover_line.split()))
                index += 1
            nodes.append(BlifNode(line=line_number, kind=kind, tokens=tokens[1:], covers=covers))
            continue
        elif kind in {".gate", ".subckt", ".latch"}:
            nodes.append(BlifNode(line=line_number, kind=kind, tokens=tokens[1:], covers=[]))
        index += 1
    kind_counts = Counter(node.kind for node in nodes)
    signature_counts = Counter(node.signature for node in nodes)
    return (
        BlifSummary(
            path=str(path),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            line_count=len(lines),
            model=model,
            input_count=len(inputs),
            output_count=len(outputs),
            node_count=len(nodes),
            kind_counts=dict(kind_counts),
            signature_counts=dict(signature_counts),
        ),
        nodes,
    )


def _first_node_signature_diff(left: list[BlifNode], right: list[BlifNode]) -> FirstNodeDiff | None:
    for index, (left_node, right_node) in enumerate(zip(left, right)):
        if left_node.signature != right_node.signature:
            return FirstNodeDiff(index=index, left=left_node, right=right_node)
    if len(left) != len(right):
        index = min(len(left), len(right))
        return FirstNodeDiff(
            index=index,
            left=left[index] if index < len(left) else None,
            right=right[index] if index < len(right) else None,
        )
    return None


def _print_comparison(comparison: BlifComparison) -> None:
    print("[orfs-yosys-blif-compare] summary")
    print(f"  left:  {comparison.left.path}")
    print(f"  right: {comparison.right.path}")
    print(f"  sha256: left={comparison.left.sha256} right={comparison.right.sha256}")
    print(f"  same sha256: {comparison.same_sha256}")
    print(f"  lines: left={comparison.left.line_count} right={comparison.right.line_count}")
    print(
        "  interface: "
        f"inputs left={comparison.left.input_count} right={comparison.right.input_count}, "
        f"outputs left={comparison.left.output_count} right={comparison.right.output_count}"
    )
    print(f"  nodes: left={comparison.left.node_count} right={comparison.right.node_count}")
    print(f"  kind counts same: {comparison.same_kind_counts} {comparison.left.kind_counts} / {comparison.right.kind_counts}")
    print(f"  signature counts same: {comparison.same_signature_counts}")
    print(f"  signature order same: {comparison.same_node_signatures_order}")
    print(f"  order/name-only shape: {comparison.order_or_name_only}")
    if comparison.first_node_signature_diff:
        diff = comparison.first_node_signature_diff
        print(f"  first node signature diff at index {diff.index}:")
        print(f"    left:  {_node_text(diff.left)}")
        print(f"    right: {_node_text(diff.right)}")
    if comparison.left_signature_extra:
        print(f"  signature extra in left:  {comparison.left_signature_extra}")
    if comparison.right_signature_extra:
        print(f"  signature extra in right: {comparison.right_signature_extra}")


def _node_text(node: BlifNode | None) -> str:
    if node is None:
        return "missing"
    return f"line {node.line} {node.signature} {' '.join(node.tokens)}"


def _expectation_ok(comparison: BlifComparison, expectation: str) -> bool:
    if expectation == "any":
        return True
    if expectation == "same":
        return comparison.identical
    if expectation == "different":
        return not comparison.identical
    if expectation == "order-or-name-only":
        return comparison.order_or_name_only
    raise ValueError(f"unknown expectation {expectation!r}")


if __name__ == "__main__":
    raise SystemExit(main())
