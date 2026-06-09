# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import re
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class VerilogCell:
    line: int
    module: str
    cell_type: str
    instance: str
    ports: dict[str, str]

    @property
    def ordered_port_names(self) -> list[str]:
        return list(self.ports)

    @property
    def shape_signature(self) -> str:
        return f"{self.cell_type}({','.join(sorted(self.ports))})"


@dataclass(frozen=True)
class ModuleSummary:
    name: str
    line: int
    instance_count: int
    cell_type_counts: dict[str, int]


@dataclass(frozen=True)
class VerilogNetlistSummary:
    path: str
    sha256: str
    line_count: int
    module_count: int
    total_instances: int
    cell_type_counts: dict[str, int]
    modules: list[ModuleSummary]


@dataclass(frozen=True)
class PortDiff:
    same_port_names: bool
    same_ordered_port_names: bool
    same_connection_multiset: bool
    left_only_ports: dict[str, str]
    right_only_ports: dict[str, str]
    changed_ports: dict[str, list[str]]


@dataclass(frozen=True)
class FirstCellDiff:
    module: str
    index: int
    left: VerilogCell | None
    right: VerilogCell | None
    port_diff: PortDiff | None


@dataclass(frozen=True)
class CellPortDriftSample:
    module: str
    cell_index: int
    cell_type: str
    instance: str
    left_line: int
    right_line: int
    same_value_multiset: bool
    changed_ports: dict[str, list[str]]


@dataclass(frozen=True)
class CellPortDriftSummary:
    comparable_cells: int
    changed_cells: int
    same_value_multiset_changed_cells: int
    different_value_multiset_changed_cells: int
    same_value_multiset_cell_types: list[CountSample]
    different_value_multiset_cell_types: list[CountSample]
    same_value_multiset_changed_port_sets: list[CountSample]
    different_value_multiset_changed_port_sets: list[CountSample]
    same_value_multiset_cell_samples: list[CellPortDriftSample]
    different_value_multiset_cell_samples: list[CellPortDriftSample]


@dataclass(frozen=True)
class CellPortDriftComponentLink:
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
    component_signal_pairs: list[SignalRenameSample]


@dataclass(frozen=True)
class SignalRenameSample:
    module: str
    left_signal: str
    right_signal: str
    count: int


@dataclass(frozen=True)
class SignalRenameConflict:
    module: str
    signal: str
    targets: list[str]


@dataclass(frozen=True)
class SignalRenameComponent:
    module: str
    changed_connections: int
    left_signal_count: int
    right_signal_count: int
    shared_signal_count: int
    same_signal_set: bool
    left_only_signals: list[str]
    right_only_signals: list[str]
    changed_signal_pairs: list[SignalRenameSample]
    neighborhood: SignalComponentNeighborhood


@dataclass(frozen=True)
class CountSample:
    name: str
    count: int


@dataclass(frozen=True)
class SignalComponentCellSample:
    cell_index: int
    cell_type: str
    instance: str
    line: int
    ports: dict[str, str]


@dataclass(frozen=True)
class SignalComponentPermutation:
    right_signal: str
    left_signal: str


@dataclass(frozen=True)
class SignalComponentAlignmentMismatch:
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


@dataclass(frozen=True)
class SignalComponentAlignment:
    evaluated: bool
    signal_count: int
    exact_mismatched_cells: int | None
    value_multiset_mismatched_cells: int | None
    known_commutative_exact_mismatched_cells: int | None
    commutative_normalized_mismatched_cells: int | None
    all_exact_mismatches_known_commutative: bool
    same_after_commutative_normalization: bool
    same_by_cell_value_multiset: bool
    right_to_left_signal_map: list[SignalComponentPermutation]
    exact_mismatch_samples: list[SignalComponentAlignmentMismatch]


@dataclass(frozen=True)
class SignalComponentNeighborhood:
    left_cell_count: int
    right_cell_count: int
    same_cell_type_counts: bool
    same_touch_signature_counts: bool
    left_cell_types: list[CountSample]
    right_cell_types: list[CountSample]
    left_touch_signatures: list[CountSample]
    right_touch_signatures: list[CountSample]
    left_cell_samples: list[SignalComponentCellSample]
    right_cell_samples: list[SignalComponentCellSample]
    alignment: SignalComponentAlignment


@dataclass(frozen=True)
class ChangedConnectionSample:
    module: str
    cell_index: int
    cell_type: str
    instance: str
    port: str
    left_line: int
    right_line: int
    left_signal: str
    right_signal: str


@dataclass(frozen=True)
class CellPortRef:
    cell_index: int
    cell_type: str
    instance: str
    port: str
    line: int


@dataclass(frozen=True)
class SignalConnectivity:
    signal: str
    driver_count: int
    load_count: int
    drivers: list[CellPortRef]
    loads: list[CellPortRef]


@dataclass(frozen=True)
class ChangedSignalContext:
    module: str
    left_signal: str
    right_signal: str
    left: SignalConnectivity
    right: SignalConnectivity
    same_driver_signatures: bool
    same_load_signatures: bool
    left_driver_signatures: list[CountSample]
    right_driver_signatures: list[CountSample]
    left_load_signatures: list[CountSample]
    right_load_signatures: list[CountSample]


@dataclass(frozen=True)
class SignalRenameSummary:
    comparable_connections: int
    unchanged_connections: int
    changed_connections: int
    simple_changed_connections: int
    complex_changed_connections: int
    left_signal_count: int
    right_signal_count: int
    left_conflict_count: int
    right_conflict_count: int
    consistent_signal_rename: bool
    changed_signal_pairs: list[SignalRenameSample]
    changed_connection_samples: list[ChangedConnectionSample]
    changed_modules: list[CountSample]
    changed_cell_types: list[CountSample]
    changed_ports: list[CountSample]
    changed_left_signals: list[CountSample]
    changed_right_signals: list[CountSample]
    changed_signal_contexts: list[ChangedSignalContext]
    changed_signal_components: list[SignalRenameComponent]
    left_conflicts: list[SignalRenameConflict]
    right_conflicts: list[SignalRenameConflict]


@dataclass(frozen=True)
class SignalComponentAlignmentSummary:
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


@dataclass(frozen=True)
class VerilogNetlistComparison:
    left: VerilogNetlistSummary
    right: VerilogNetlistSummary
    same_sha256: bool
    same_module_names: bool
    same_total_instances: bool
    same_cell_type_counts: bool
    same_module_cell_type_counts: bool
    same_type_order_by_module: bool
    same_instance_order_by_module: bool
    same_shape_signatures_by_module: bool
    same_port_connections_by_order: bool
    cell_port_drift: CellPortDriftSummary
    signal_rename: SignalRenameSummary
    signal_component_alignment_summary: SignalComponentAlignmentSummary
    cell_port_drift_components: list[CellPortDriftComponentLink]
    first_cell_diff: FirstCellDiff | None
    left_cell_type_extra: dict[str, int]
    right_cell_type_extra: dict[str, int]

    @property
    def identical(self) -> bool:
        return self.same_sha256

    @property
    def same_shape(self) -> bool:
        return (
            self.same_module_names
            and self.same_total_instances
            and self.same_cell_type_counts
            and self.same_module_cell_type_counts
        )

    @property
    def same_shape_not_text(self) -> bool:
        return not self.same_sha256 and self.same_shape


_KNOWN_COMMUTATIVE_PORT_GROUPS = {
    # Confirmed from ASAP7 Liberty and Verilog model: CON = !A + !B,
    # SN = (A & B) | (!A & !B), so A/B can be exchanged without changing function.
    "HAxp5_ASAP7_75t_R": (frozenset({"A", "B"}),),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare mapped Yosys Verilog netlists by module/cell structure without rerunning Yosys."
    )
    parser.add_argument("left", help="First mapped Verilog netlist.")
    parser.add_argument("right", help="Second mapped Verilog netlist.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--expect",
        choices=("any", "same", "different", "same-shape"),
        default="any",
        help="Optional expectation for script use.",
    )
    args = parser.parse_args(argv)

    comparison = compare_verilog_netlists(Path(args.left), Path(args.right))
    if args.json:
        print(json.dumps(asdict(comparison), indent=2, sort_keys=True))
    else:
        _print_comparison(comparison)
    return 0 if _expectation_ok(comparison, args.expect) else 1


def compare_verilog_netlists(left_path: Path, right_path: Path) -> VerilogNetlistComparison:
    left_summary, left_cells = parse_verilog_netlist(left_path)
    right_summary, right_cells = parse_verilog_netlist(right_path)
    left_by_module = _cells_by_module(left_cells)
    right_by_module = _cells_by_module(right_cells)
    left_types = Counter(cell.cell_type for cell in left_cells)
    right_types = Counter(cell.cell_type for cell in right_cells)
    cell_port_drift = _cell_port_drift_summary(left_by_module, right_by_module)
    signal_rename = _signal_rename_summary(left_by_module, right_by_module)

    return VerilogNetlistComparison(
        left=left_summary,
        right=right_summary,
        same_sha256=left_summary.sha256 == right_summary.sha256,
        same_module_names=set(left_by_module) == set(right_by_module),
        same_total_instances=left_summary.total_instances == right_summary.total_instances,
        same_cell_type_counts=left_types == right_types,
        same_module_cell_type_counts=_module_type_counts(left_by_module) == _module_type_counts(right_by_module),
        same_type_order_by_module=_module_sequences(left_by_module, "cell_type")
        == _module_sequences(right_by_module, "cell_type"),
        same_instance_order_by_module=_module_sequences(left_by_module, "instance")
        == _module_sequences(right_by_module, "instance"),
        same_shape_signatures_by_module=_shape_sequences(left_by_module) == _shape_sequences(right_by_module),
        same_port_connections_by_order=_port_sequences(left_by_module) == _port_sequences(right_by_module),
        cell_port_drift=cell_port_drift,
        signal_rename=signal_rename,
        signal_component_alignment_summary=_signal_component_alignment_summary(
            signal_rename.changed_signal_components
        ),
        cell_port_drift_components=_cell_port_drift_component_links(cell_port_drift, signal_rename),
        first_cell_diff=_first_cell_diff(left_by_module, right_by_module),
        left_cell_type_extra=dict(left_types - right_types),
        right_cell_type_extra=dict(right_types - left_types),
    )


def parse_verilog_netlist(path: Path) -> tuple[VerilogNetlistSummary, list[VerilogCell]]:
    raw_text = path.read_text(errors="replace")
    text = _blank_comments_and_attributes(raw_text)
    cells: list[VerilogCell] = []
    modules: list[ModuleSummary] = []

    for module_match in re.finditer(r"(?ms)^\s*module\s+([^\s(;]+).*?^\s*endmodule\b", text):
        module_name = _clean_identifier(module_match.group(1))
        module_text = module_match.group(0)
        module_line = text.count("\n", 0, module_match.start()) + 1
        body_start = module_text.find(";")
        body = module_text[body_start + 1 :] if body_start >= 0 else module_text
        module_cells = _parse_cells_in_module(body, module_name, module_line)
        cells.extend(module_cells)
        modules.append(
            ModuleSummary(
                name=module_name,
                line=module_line,
                instance_count=len(module_cells),
                cell_type_counts=dict(Counter(cell.cell_type for cell in module_cells)),
            )
        )

    summary = VerilogNetlistSummary(
        path=str(path),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        line_count=len(raw_text.splitlines()),
        module_count=len(modules),
        total_instances=len(cells),
        cell_type_counts=dict(Counter(cell.cell_type for cell in cells)),
        modules=modules,
    )
    return summary, cells


def _blank_comments_and_attributes(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", lambda match: _same_newlines(match.group(0)), text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    text = re.sub(r"\(\*.*?\*\)", lambda match: _same_newlines(match.group(0)), text, flags=re.S)
    return text


def _same_newlines(value: str) -> str:
    return "\n" * value.count("\n")


def _parse_cells_in_module(body: str, module_name: str, module_line: int) -> list[VerilogCell]:
    cells: list[VerilogCell] = []
    for statement, offset_line in _statements(body):
        cell = _parse_cell_statement(statement, module_name, module_line + offset_line)
        if cell is not None:
            cells.append(cell)
    return cells


def _statements(text: str) -> list[tuple[str, int]]:
    statements: list[tuple[str, int]] = []
    start = 0
    start_line = 0
    depth = 0
    for index, char in enumerate(text):
        if char in "([{":
            depth += 1
        elif char in ")]}" and depth > 0:
            depth -= 1
        elif char == ";" and depth == 0:
            statements.append((text[start:index], start_line))
            start = index + 1
            start_line += text[index : index + 1].count("\n")
        if char == "\n" and index >= start:
            start_line += 1
    return statements


def _parse_cell_statement(statement: str, module_name: str, line: int) -> VerilogCell | None:
    stripped = statement.strip()
    if not stripped:
        return None
    first_word = stripped.split(None, 1)[0]
    if first_word in _NON_CELL_STATEMENT_PREFIXES:
        return None
    if stripped.startswith(("end", "begin", "if ", "for ", "case", "`")):
        return None

    match = re.match(
        r"(?ms)^(?P<type>[A-Za-z_$\\][^\s#(]*)\s+"
        r"(?:(?:#\s*\((?P<params>.*?)\))\s+)?"
        r"(?P<instance>\\[^\s(]+|[A-Za-z_$][A-Za-z0-9_$]*)\s*"
        r"\((?P<ports>.*)\)\s*$",
        stripped,
    )
    if not match:
        return None

    ports = _parse_named_ports(match.group("ports"))
    if not ports:
        return None
    return VerilogCell(
        line=line,
        module=module_name,
        cell_type=_clean_identifier(match.group("type")),
        instance=_clean_identifier(match.group("instance")),
        ports=ports,
    )


def _parse_named_ports(port_text: str) -> dict[str, str]:
    ports: dict[str, str] = {}
    index = 0
    while index < len(port_text):
        dot = port_text.find(".", index)
        if dot < 0:
            break
        name_match = re.match(r"\.\s*([A-Za-z_$\\][^\s(]*)\s*\(", port_text[dot:])
        if not name_match:
            index = dot + 1
            continue
        port_name = _clean_identifier(name_match.group(1))
        open_index = dot + name_match.end() - 1
        close_index = _matching_paren(port_text, open_index)
        if close_index < 0:
            break
        ports[port_name] = _normalize_expr(port_text[open_index + 1 : close_index])
        index = close_index + 1
    return ports


def _matching_paren(text: str, open_index: int) -> int:
    depth = 0
    for index in range(open_index, len(text)):
        char = text[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _normalize_expr(value: str) -> str:
    return " ".join(value.replace("\n", " ").split())


def _clean_identifier(value: str) -> str:
    return value.strip()


def _cells_by_module(cells: list[VerilogCell]) -> dict[str, list[VerilogCell]]:
    by_module: dict[str, list[VerilogCell]] = {}
    for cell in cells:
        by_module.setdefault(cell.module, []).append(cell)
    return by_module


def _module_type_counts(cells_by_module: dict[str, list[VerilogCell]]) -> dict[str, dict[str, int]]:
    return {
        module: dict(Counter(cell.cell_type for cell in cells))
        for module, cells in sorted(cells_by_module.items())
    }


def _module_sequences(cells_by_module: dict[str, list[VerilogCell]], field: str) -> dict[str, list[str]]:
    return {
        module: [getattr(cell, field) for cell in cells]
        for module, cells in sorted(cells_by_module.items())
    }


def _shape_sequences(cells_by_module: dict[str, list[VerilogCell]]) -> dict[str, list[str]]:
    return {
        module: [cell.shape_signature for cell in cells]
        for module, cells in sorted(cells_by_module.items())
    }


def _port_sequences(cells_by_module: dict[str, list[VerilogCell]]) -> dict[str, list[tuple[str, tuple[tuple[str, str], ...]]]]:
    return {
        module: [(cell.cell_type, tuple(sorted(cell.ports.items()))) for cell in cells]
        for module, cells in sorted(cells_by_module.items())
    }


def _first_cell_diff(
    left_by_module: dict[str, list[VerilogCell]],
    right_by_module: dict[str, list[VerilogCell]],
) -> FirstCellDiff | None:
    for module in sorted(set(left_by_module) | set(right_by_module)):
        left_cells = left_by_module.get(module, [])
        right_cells = right_by_module.get(module, [])
        for index, (left_cell, right_cell) in enumerate(zip(left_cells, right_cells)):
            if left_cell != right_cell:
                return FirstCellDiff(
                    module=module,
                    index=index,
                    left=left_cell,
                    right=right_cell,
                    port_diff=_port_diff(left_cell, right_cell) if left_cell.cell_type == right_cell.cell_type else None,
                )
        if len(left_cells) != len(right_cells):
            index = min(len(left_cells), len(right_cells))
            return FirstCellDiff(
                module=module,
                index=index,
                left=left_cells[index] if index < len(left_cells) else None,
                right=right_cells[index] if index < len(right_cells) else None,
                port_diff=None,
            )
    return None


def _port_diff(left: VerilogCell, right: VerilogCell) -> PortDiff:
    left_ports = left.ports
    right_ports = right.ports
    shared = sorted(set(left_ports) & set(right_ports))
    return PortDiff(
        same_port_names=set(left_ports) == set(right_ports),
        same_ordered_port_names=list(left_ports) == list(right_ports),
        same_connection_multiset=Counter(left_ports.values()) == Counter(right_ports.values()),
        left_only_ports={name: left_ports[name] for name in sorted(set(left_ports) - set(right_ports))},
        right_only_ports={name: right_ports[name] for name in sorted(set(right_ports) - set(left_ports))},
        changed_ports={
            name: [left_ports[name], right_ports[name]]
            for name in shared
            if left_ports[name] != right_ports[name]
        },
    )


def _cell_port_drift_summary(
    left_by_module: dict[str, list[VerilogCell]],
    right_by_module: dict[str, list[VerilogCell]],
) -> CellPortDriftSummary:
    comparable_cells = 0
    changed_cells = 0
    same_value_multiset_changed_cells = 0
    different_value_multiset_changed_cells = 0
    same_value_multiset_types: Counter[str] = Counter()
    different_value_multiset_types: Counter[str] = Counter()
    same_value_multiset_port_sets: Counter[str] = Counter()
    different_value_multiset_port_sets: Counter[str] = Counter()
    same_value_multiset_samples: list[CellPortDriftSample] = []
    different_value_multiset_samples: list[CellPortDriftSample] = []

    for module in sorted(set(left_by_module) & set(right_by_module)):
        for cell_index, (left_cell, right_cell) in enumerate(zip(left_by_module[module], right_by_module[module])):
            if left_cell.cell_type != right_cell.cell_type or set(left_cell.ports) != set(right_cell.ports):
                continue
            comparable_cells += 1
            if left_cell.ports == right_cell.ports:
                continue
            changed_cells += 1
            changed_ports = tuple(
                port
                for port in sorted(set(left_cell.ports) & set(right_cell.ports))
                if left_cell.ports[port] != right_cell.ports[port]
            )
            changed_port_signature = f"{left_cell.cell_type}({','.join(changed_ports)})"
            if Counter(left_cell.ports.values()) == Counter(right_cell.ports.values()):
                same_value_multiset_changed_cells += 1
                same_value_multiset_types[left_cell.cell_type] += 1
                same_value_multiset_port_sets[changed_port_signature] += 1
                if len(same_value_multiset_samples) < 20:
                    same_value_multiset_samples.append(
                        _cell_port_drift_sample(module, cell_index, left_cell, right_cell, True)
                    )
            else:
                different_value_multiset_changed_cells += 1
                different_value_multiset_types[left_cell.cell_type] += 1
                different_value_multiset_port_sets[changed_port_signature] += 1
                if len(different_value_multiset_samples) < 20:
                    different_value_multiset_samples.append(
                        _cell_port_drift_sample(module, cell_index, left_cell, right_cell, False)
                    )

    return CellPortDriftSummary(
        comparable_cells=comparable_cells,
        changed_cells=changed_cells,
        same_value_multiset_changed_cells=same_value_multiset_changed_cells,
        different_value_multiset_changed_cells=different_value_multiset_changed_cells,
        same_value_multiset_cell_types=_count_samples(same_value_multiset_types),
        different_value_multiset_cell_types=_count_samples(different_value_multiset_types),
        same_value_multiset_changed_port_sets=_count_samples(same_value_multiset_port_sets),
        different_value_multiset_changed_port_sets=_count_samples(different_value_multiset_port_sets),
        same_value_multiset_cell_samples=same_value_multiset_samples,
        different_value_multiset_cell_samples=different_value_multiset_samples,
    )


def _cell_port_drift_sample(
    module: str,
    cell_index: int,
    left_cell: VerilogCell,
    right_cell: VerilogCell,
    same_value_multiset: bool,
) -> CellPortDriftSample:
    return CellPortDriftSample(
        module=module,
        cell_index=cell_index,
        cell_type=left_cell.cell_type,
        instance=left_cell.instance,
        left_line=left_cell.line,
        right_line=right_cell.line,
        same_value_multiset=same_value_multiset,
        changed_ports={
            port: [left_cell.ports[port], right_cell.ports[port]]
            for port in sorted(set(left_cell.ports) & set(right_cell.ports))
            if left_cell.ports[port] != right_cell.ports[port]
        },
    )


def _signal_rename_summary(
    left_by_module: dict[str, list[VerilogCell]],
    right_by_module: dict[str, list[VerilogCell]],
) -> SignalRenameSummary:
    comparable_connections = 0
    unchanged_connections = 0
    changed_connections = 0
    simple_changed_connections = 0
    complex_changed_connections = 0
    pair_counts: Counter[tuple[str, str, str]] = Counter()
    changed_modules: Counter[str] = Counter()
    changed_cell_types: Counter[str] = Counter()
    changed_ports: Counter[str] = Counter()
    changed_left_signals: Counter[str] = Counter()
    changed_right_signals: Counter[str] = Counter()
    changed_connection_samples: list[ChangedConnectionSample] = []
    left_to_right: dict[tuple[str, str], set[str]] = {}
    right_to_left: dict[tuple[str, str], set[str]] = {}

    for module in sorted(set(left_by_module) & set(right_by_module)):
        for cell_index, (left_cell, right_cell) in enumerate(zip(left_by_module[module], right_by_module[module])):
            if left_cell.cell_type != right_cell.cell_type:
                continue
            for port in sorted(set(left_cell.ports) & set(right_cell.ports)):
                left_signal = left_cell.ports[port]
                right_signal = right_cell.ports[port]
                comparable_connections += 1
                if left_signal == right_signal:
                    unchanged_connections += 1
                else:
                    changed_connections += 1
                    changed_modules[module] += 1
                    changed_cell_types[left_cell.cell_type] += 1
                    changed_ports[port] += 1
                    changed_left_signals[left_signal] += 1
                    changed_right_signals[right_signal] += 1
                    if len(changed_connection_samples) < 50:
                        changed_connection_samples.append(
                            ChangedConnectionSample(
                                module=module,
                                cell_index=cell_index,
                                cell_type=left_cell.cell_type,
                                instance=left_cell.instance,
                                port=port,
                                left_line=left_cell.line,
                                right_line=right_cell.line,
                                left_signal=left_signal,
                                right_signal=right_signal,
                            )
                        )
                if not (_is_simple_signal(left_signal) and _is_simple_signal(right_signal)):
                    if left_signal != right_signal:
                        complex_changed_connections += 1
                    continue
                left_key = (module, left_signal)
                right_key = (module, right_signal)
                left_to_right.setdefault(left_key, set()).add(right_signal)
                right_to_left.setdefault(right_key, set()).add(left_signal)
                if left_signal != right_signal:
                    simple_changed_connections += 1
                    pair_counts[(module, left_signal, right_signal)] += 1

    left_conflicts = _rename_conflicts(left_to_right)
    right_conflicts = _rename_conflicts(right_to_left)
    return SignalRenameSummary(
        comparable_connections=comparable_connections,
        unchanged_connections=unchanged_connections,
        changed_connections=changed_connections,
        simple_changed_connections=simple_changed_connections,
        complex_changed_connections=complex_changed_connections,
        left_signal_count=len(left_to_right),
        right_signal_count=len(right_to_left),
        left_conflict_count=sum(1 for targets in left_to_right.values() if len(targets) > 1),
        right_conflict_count=sum(1 for targets in right_to_left.values() if len(targets) > 1),
        consistent_signal_rename=(
            changed_connections > 0
            and complex_changed_connections == 0
            and all(len(targets) == 1 for targets in left_to_right.values())
            and all(len(targets) == 1 for targets in right_to_left.values())
        ),
        changed_signal_pairs=[
            SignalRenameSample(module=module, left_signal=left, right_signal=right, count=count)
            for (module, left, right), count in pair_counts.most_common(10)
        ],
        changed_connection_samples=changed_connection_samples,
        changed_modules=_count_samples(changed_modules),
        changed_cell_types=_count_samples(changed_cell_types),
        changed_ports=_count_samples(changed_ports),
        changed_left_signals=_count_samples(changed_left_signals),
        changed_right_signals=_count_samples(changed_right_signals),
        changed_signal_contexts=_changed_signal_contexts(
            changed_connection_samples,
            left_by_module,
            right_by_module,
        ),
        changed_signal_components=_changed_signal_components(pair_counts, left_by_module, right_by_module),
        left_conflicts=left_conflicts,
        right_conflicts=right_conflicts,
    )


def _changed_signal_components(
    pair_counts: Counter[tuple[str, str, str]],
    left_by_module: dict[str, list[VerilogCell]],
    right_by_module: dict[str, list[VerilogCell]],
) -> list[SignalRenameComponent]:
    by_module: dict[str, Counter[tuple[str, str]]] = defaultdict(Counter)
    for (module, left_signal, right_signal), count in pair_counts.items():
        by_module[module][(left_signal, right_signal)] += count

    components: list[SignalRenameComponent] = []
    for module, pairs in sorted(by_module.items()):
        left_signals = {left for left, _ in pairs}
        right_signals = {right for _, right in pairs}
        adjacency: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        for left_signal, right_signal in pairs:
            left_node = ("L", left_signal)
            right_node = ("R", right_signal)
            adjacency[left_node].append(right_node)
            adjacency[right_node].append(left_node)
        for signal in left_signals & right_signals:
            left_node = ("L", signal)
            right_node = ("R", signal)
            adjacency[left_node].append(right_node)
            adjacency[right_node].append(left_node)

        seen: set[tuple[str, str]] = set()
        for node in sorted(adjacency):
            if node in seen:
                continue
            queue = deque([node])
            seen.add(node)
            component_left: set[str] = set()
            component_right: set[str] = set()
            while queue:
                current = queue.popleft()
                if current[0] == "L":
                    component_left.add(current[1])
                else:
                    component_right.add(current[1])
                for neighbor in adjacency[current]:
                    if neighbor not in seen:
                        seen.add(neighbor)
                        queue.append(neighbor)

            component_pairs = [
                (left_signal, right_signal, count)
                for (left_signal, right_signal), count in pairs.items()
                if left_signal in component_left and right_signal in component_right
            ]
            if not component_pairs:
                continue
            left_only = sorted(component_left - component_right)
            right_only = sorted(component_right - component_left)
            components.append(
                SignalRenameComponent(
                    module=module,
                    changed_connections=sum(count for _, _, count in component_pairs),
                    left_signal_count=len(component_left),
                    right_signal_count=len(component_right),
                    shared_signal_count=len(component_left & component_right),
                    same_signal_set=component_left == component_right,
                    left_only_signals=left_only[:10],
                    right_only_signals=right_only[:10],
                    changed_signal_pairs=[
                        SignalRenameSample(
                            module=module,
                            left_signal=left_signal,
                            right_signal=right_signal,
                            count=count,
                        )
                        for left_signal, right_signal, count in sorted(
                            component_pairs,
                            key=lambda item: (-item[2], item[0], item[1]),
                        )[:10]
                    ],
                    neighborhood=_component_neighborhood(
                        left_by_module.get(module, []),
                        right_by_module.get(module, []),
                        component_left,
                        component_right,
                    ),
                )
            )
    return sorted(
        components,
        key=lambda component: (
            -component.changed_connections,
            component.module,
            component.left_only_signals,
            component.right_only_signals,
        ),
    )[:10]


def _signal_component_alignment_summary(
    components: list[SignalRenameComponent],
) -> SignalComponentAlignmentSummary:
    evaluated_alignments = [
        component.neighborhood.alignment
        for component in components
        if component.neighborhood.alignment.evaluated
    ]
    exact_mismatches = sum(alignment.exact_mismatched_cells or 0 for alignment in evaluated_alignments)
    value_multiset_mismatches = sum(
        alignment.value_multiset_mismatched_cells or 0 for alignment in evaluated_alignments
    )
    known_commutative = sum(
        alignment.known_commutative_exact_mismatched_cells or 0 for alignment in evaluated_alignments
    )
    commutative_normalized_mismatches = sum(
        alignment.commutative_normalized_mismatched_cells or 0 for alignment in evaluated_alignments
    )
    return SignalComponentAlignmentSummary(
        component_count=len(components),
        evaluated_component_count=len(evaluated_alignments),
        unevaluated_component_count=len(components) - len(evaluated_alignments),
        exact_mismatched_component_count=sum(
            1 for alignment in evaluated_alignments if (alignment.exact_mismatched_cells or 0) > 0
        ),
        exact_mismatched_cells=exact_mismatches,
        value_multiset_mismatched_cells=value_multiset_mismatches,
        known_commutative_exact_mismatched_cells=known_commutative,
        non_commutative_exact_mismatched_cells=max(exact_mismatches - known_commutative, 0),
        commutative_normalized_mismatched_cells=commutative_normalized_mismatches,
        all_evaluated_exact_mismatches_known_commutative=all(
            alignment.all_exact_mismatches_known_commutative for alignment in evaluated_alignments
        ),
        all_evaluated_same_after_commutative_normalization=all(
            alignment.same_after_commutative_normalization for alignment in evaluated_alignments
        ),
        all_evaluated_same_by_cell_value_multiset=all(
            alignment.same_by_cell_value_multiset for alignment in evaluated_alignments
        ),
    )


def _cell_port_drift_component_links(
    drift: CellPortDriftSummary,
    rename: SignalRenameSummary,
) -> list[CellPortDriftComponentLink]:
    components_by_module: dict[str, list[tuple[int, SignalRenameComponent]]] = defaultdict(list)
    for index, component in enumerate(rename.changed_signal_components):
        components_by_module[component.module].append((index, component))

    links: list[CellPortDriftComponentLink] = []
    for drift_class, samples in (
        ("same-value-multiset", drift.same_value_multiset_cell_samples),
        ("different-value-multiset", drift.different_value_multiset_cell_samples),
    ):
        for sample in samples:
            links.append(_cell_port_drift_component_link(drift_class, sample, components_by_module))
    return links


def _cell_port_drift_component_link(
    drift_class: str,
    sample: CellPortDriftSample,
    components_by_module: dict[str, list[tuple[int, SignalRenameComponent]]],
) -> CellPortDriftComponentLink:
    sample_pairs = {
        (values[0], values[1])
        for values in sample.changed_ports.values()
        if len(values) == 2 and _is_simple_signal(values[0]) and _is_simple_signal(values[1])
    }
    best: tuple[int, SignalRenameComponent] | None = None
    best_score: tuple[int, int, int] | None = None
    for component_index, component in components_by_module.get(sample.module, []):
        component_pairs = {(pair.left_signal, pair.right_signal) for pair in component.changed_signal_pairs}
        intersection = len(sample_pairs & component_pairs)
        if sample_pairs and sample_pairs <= component_pairs:
            subset_score = 1
        else:
            subset_score = 0
        score = (subset_score, intersection, component.changed_connections)
        if intersection == 0 and subset_score == 0:
            continue
        if best_score is None or score > best_score:
            best = (component_index, component)
            best_score = score

    if best is None:
        return CellPortDriftComponentLink(
            drift_class=drift_class,
            module=sample.module,
            cell_index=sample.cell_index,
            cell_type=sample.cell_type,
            instance=sample.instance,
            changed_ports=sample.changed_ports,
            component_index=None,
            component_changed_connections=None,
            component_left_signal_count=None,
            component_right_signal_count=None,
            component_shared_signal_count=None,
            component_same_signal_set=None,
            component_same_cell_type_counts=None,
            component_same_touch_signature_counts=None,
            component_alignment_evaluated=None,
            component_alignment_exact_mismatches=None,
            component_alignment_value_multiset_mismatches=None,
            component_alignment_known_commutative_exact_mismatches=None,
            component_alignment_commutative_normalized_mismatches=None,
            component_alignment_all_exact_mismatches_known_commutative=None,
            component_alignment_same_after_commutative_normalization=None,
            component_alignment_same_by_value_multiset=None,
            component_signal_pairs=[],
        )

    component_index, component = best
    neighborhood = component.neighborhood
    alignment = neighborhood.alignment
    return CellPortDriftComponentLink(
        drift_class=drift_class,
        module=sample.module,
        cell_index=sample.cell_index,
        cell_type=sample.cell_type,
        instance=sample.instance,
        changed_ports=sample.changed_ports,
        component_index=component_index,
        component_changed_connections=component.changed_connections,
        component_left_signal_count=component.left_signal_count,
        component_right_signal_count=component.right_signal_count,
        component_shared_signal_count=component.shared_signal_count,
        component_same_signal_set=component.same_signal_set,
        component_same_cell_type_counts=neighborhood.same_cell_type_counts,
        component_same_touch_signature_counts=neighborhood.same_touch_signature_counts,
        component_alignment_evaluated=alignment.evaluated,
        component_alignment_exact_mismatches=alignment.exact_mismatched_cells,
        component_alignment_value_multiset_mismatches=alignment.value_multiset_mismatched_cells,
        component_alignment_known_commutative_exact_mismatches=alignment.known_commutative_exact_mismatched_cells,
        component_alignment_commutative_normalized_mismatches=alignment.commutative_normalized_mismatched_cells,
        component_alignment_all_exact_mismatches_known_commutative=alignment.all_exact_mismatches_known_commutative,
        component_alignment_same_after_commutative_normalization=alignment.same_after_commutative_normalization,
        component_alignment_same_by_value_multiset=alignment.same_by_cell_value_multiset,
        component_signal_pairs=component.changed_signal_pairs,
    )


def _component_neighborhood(
    left_cells: list[VerilogCell],
    right_cells: list[VerilogCell],
    left_signals: set[str],
    right_signals: set[str],
) -> SignalComponentNeighborhood:
    left_touched = _component_touch_cells(left_cells, left_signals)
    right_touched = _component_touch_cells(right_cells, right_signals)
    left_types = Counter(cell.cell_type for _, cell, _ in left_touched)
    right_types = Counter(cell.cell_type for _, cell, _ in right_touched)
    left_touch_signatures = Counter(_touch_signature(cell, ports) for _, cell, ports in left_touched)
    right_touch_signatures = Counter(_touch_signature(cell, ports) for _, cell, ports in right_touched)
    return SignalComponentNeighborhood(
        left_cell_count=len(left_touched),
        right_cell_count=len(right_touched),
        same_cell_type_counts=left_types == right_types,
        same_touch_signature_counts=left_touch_signatures == right_touch_signatures,
        left_cell_types=_count_samples(left_types),
        right_cell_types=_count_samples(right_types),
        left_touch_signatures=_count_samples(left_touch_signatures),
        right_touch_signatures=_count_samples(right_touch_signatures),
        left_cell_samples=_component_cell_samples(left_touched),
        right_cell_samples=_component_cell_samples(right_touched),
        alignment=_component_alignment(left_touched, right_touched, left_signals, right_signals),
    )


def _component_touch_cells(
    cells: list[VerilogCell],
    signals: set[str],
) -> list[tuple[int, VerilogCell, dict[str, str]]]:
    touched = []
    for index, cell in enumerate(cells):
        ports = {port: value for port, value in cell.ports.items() if value in signals}
        if ports:
            touched.append((index, cell, ports))
    return touched


def _touch_signature(cell: VerilogCell, ports: dict[str, str]) -> str:
    return f"{cell.cell_type}({','.join(sorted(ports))})"


def _component_cell_samples(
    touched: list[tuple[int, VerilogCell, dict[str, str]]],
    limit: int = 10,
) -> list[SignalComponentCellSample]:
    return [
        SignalComponentCellSample(
            cell_index=index,
            cell_type=cell.cell_type,
            instance=cell.instance,
            line=cell.line,
            ports=ports,
        )
        for index, cell, ports in touched[:limit]
    ]


def _component_alignment(
    left_touched: list[tuple[int, VerilogCell, dict[str, str]]],
    right_touched: list[tuple[int, VerilogCell, dict[str, str]]],
    left_signals: set[str],
    right_signals: set[str],
    max_signals: int = 7,
) -> SignalComponentAlignment:
    signal_count = len(left_signals | right_signals)
    if left_signals != right_signals or signal_count > max_signals:
        return SignalComponentAlignment(
            evaluated=False,
            signal_count=signal_count,
            exact_mismatched_cells=None,
            value_multiset_mismatched_cells=None,
            known_commutative_exact_mismatched_cells=None,
            commutative_normalized_mismatched_cells=None,
            all_exact_mismatches_known_commutative=False,
            same_after_commutative_normalization=False,
            same_by_cell_value_multiset=False,
            right_to_left_signal_map=[],
            exact_mismatch_samples=[],
        )

    left_by_index = {index: (cell, ports) for index, cell, ports in left_touched}
    right_by_index = {index: (cell, ports) for index, cell, ports in right_touched}
    cell_indexes = sorted(set(left_by_index) | set(right_by_index))
    signals = sorted(left_signals)
    best_exact: int | None = None
    best_value_multiset: int | None = None
    best_map: dict[str, str] = {}

    for permutation in itertools.permutations(signals):
        mapping = dict(zip(signals, permutation))
        exact_mismatches = 0
        value_multiset_mismatches = 0
        for index in cell_indexes:
            _, left_ports = left_by_index.get(index, (None, {}))
            _, right_ports = right_by_index.get(index, (None, {}))
            mapped_right_ports = {port: mapping.get(value, value) for port, value in right_ports.items()}
            if mapped_right_ports != left_ports:
                exact_mismatches += 1
            if sorted(mapped_right_ports.values()) != sorted(left_ports.values()):
                value_multiset_mismatches += 1
        if (
            best_value_multiset is None
            or value_multiset_mismatches < best_value_multiset
            or (value_multiset_mismatches == best_value_multiset and exact_mismatches < (best_exact or 0))
        ):
            best_value_multiset = value_multiset_mismatches
            best_exact = exact_mismatches
            best_map = mapping

    known_commutative_exact_mismatches = _known_commutative_alignment_mismatches(
        cell_indexes, left_by_index, right_by_index, best_map
    )
    commutative_normalized_mismatches = _commutative_normalized_alignment_mismatches(
        cell_indexes, left_by_index, right_by_index, best_map
    )
    exact_mismatch_samples = _alignment_mismatch_samples(cell_indexes, left_by_index, right_by_index, best_map)

    return SignalComponentAlignment(
        evaluated=True,
        signal_count=signal_count,
        exact_mismatched_cells=best_exact,
        value_multiset_mismatched_cells=best_value_multiset,
        known_commutative_exact_mismatched_cells=known_commutative_exact_mismatches,
        commutative_normalized_mismatched_cells=commutative_normalized_mismatches,
        all_exact_mismatches_known_commutative=best_exact == known_commutative_exact_mismatches,
        same_after_commutative_normalization=commutative_normalized_mismatches == 0,
        same_by_cell_value_multiset=best_value_multiset == 0,
        right_to_left_signal_map=[
            SignalComponentPermutation(right_signal=right, left_signal=left)
            for right, left in sorted(best_map.items())
            if right != left
        ],
        exact_mismatch_samples=exact_mismatch_samples,
    )


def _known_commutative_alignment_mismatches(
    cell_indexes: list[int],
    left_by_index: dict[int, tuple[VerilogCell | None, dict[str, str]]],
    right_by_index: dict[int, tuple[VerilogCell | None, dict[str, str]]],
    mapping: dict[str, str],
) -> int:
    count = 0
    for index in cell_indexes:
        left_cell, left_ports = left_by_index.get(index, (None, {}))
        right_cell, right_ports = right_by_index.get(index, (None, {}))
        mapped_right_ports = {port: mapping.get(value, value) for port, value in right_ports.items()}
        if mapped_right_ports == left_ports:
            continue
        known, _ = _known_commutative_port_swap(left_cell, right_cell, left_ports, mapped_right_ports)
        if known:
            count += 1
    return count


def _commutative_normalized_alignment_mismatches(
    cell_indexes: list[int],
    left_by_index: dict[int, tuple[VerilogCell | None, dict[str, str]]],
    right_by_index: dict[int, tuple[VerilogCell | None, dict[str, str]]],
    mapping: dict[str, str],
) -> int:
    count = 0
    for index in cell_indexes:
        left_cell, left_ports = left_by_index.get(index, (None, {}))
        right_cell, right_ports = right_by_index.get(index, (None, {}))
        mapped_right_ports = {port: mapping.get(value, value) for port, value in right_ports.items()}
        if _commutative_normalized_ports(left_cell, left_ports) != _commutative_normalized_ports(
            right_cell, mapped_right_ports
        ):
            count += 1
    return count


def _commutative_normalized_ports(cell: VerilogCell | None, ports: dict[str, str]) -> dict[str, str]:
    if cell is None:
        return dict(ports)
    normalized = dict(ports)
    for group in _KNOWN_COMMUTATIVE_PORT_GROUPS.get(cell.cell_type, ()):
        observed_ports = sorted(set(normalized) & set(group))
        if len(observed_ports) < 2:
            continue
        observed_values = sorted(normalized[port] for port in observed_ports)
        for port, value in zip(observed_ports, observed_values):
            normalized[port] = value
    return normalized


def _alignment_mismatch_samples(
    cell_indexes: list[int],
    left_by_index: dict[int, tuple[VerilogCell | None, dict[str, str]]],
    right_by_index: dict[int, tuple[VerilogCell | None, dict[str, str]]],
    mapping: dict[str, str],
    limit: int = 10,
) -> list[SignalComponentAlignmentMismatch]:
    samples: list[SignalComponentAlignmentMismatch] = []
    for index in cell_indexes:
        left_cell, left_ports = left_by_index.get(index, (None, {}))
        right_cell, right_ports = right_by_index.get(index, (None, {}))
        mapped_right_ports = {port: mapping.get(value, value) for port, value in right_ports.items()}
        if mapped_right_ports == left_ports:
            continue
        known_commutative, commutative_group = _known_commutative_port_swap(
            left_cell, right_cell, left_ports, mapped_right_ports
        )
        samples.append(
            SignalComponentAlignmentMismatch(
                cell_index=index,
                left_cell_type=left_cell.cell_type if left_cell else "",
                right_cell_type=right_cell.cell_type if right_cell else "",
                left_instance=left_cell.instance if left_cell else "",
                right_instance=right_cell.instance if right_cell else "",
                left_ports=left_ports,
                mapped_right_ports=mapped_right_ports,
                same_value_multiset=sorted(mapped_right_ports.values()) == sorted(left_ports.values()),
                known_commutative_port_swap=known_commutative,
                commutative_port_group=commutative_group,
            )
        )
        if len(samples) >= limit:
            break
    return samples


def _known_commutative_port_swap(
    left_cell: VerilogCell | None,
    right_cell: VerilogCell | None,
    left_ports: dict[str, str],
    mapped_right_ports: dict[str, str],
) -> tuple[bool, list[str]]:
    if (
        left_cell is None
        or right_cell is None
        or left_cell.cell_type != right_cell.cell_type
        or set(left_ports) != set(mapped_right_ports)
        or sorted(left_ports.values()) != sorted(mapped_right_ports.values())
    ):
        return False, []

    changed_ports = {
        port
        for port in set(left_ports) | set(mapped_right_ports)
        if left_ports.get(port) != mapped_right_ports.get(port)
    }
    if not changed_ports:
        return False, []

    for group in _KNOWN_COMMUTATIVE_PORT_GROUPS.get(left_cell.cell_type, ()):
        group_ports = set(group)
        observed_group_ports = sorted(set(left_ports) & group_ports)
        if len(observed_group_ports) < 2 or not changed_ports <= group_ports:
            continue
        if any(left_ports.get(port) != mapped_right_ports.get(port) for port in set(left_ports) - group_ports):
            continue
        left_values = [left_ports[port] for port in observed_group_ports]
        right_values = [mapped_right_ports[port] for port in observed_group_ports]
        if sorted(left_values) == sorted(right_values) and left_values != right_values:
            return True, observed_group_ports

    return False, []


def _changed_signal_contexts(
    changed_connections: list[ChangedConnectionSample],
    left_by_module: dict[str, list[VerilogCell]],
    right_by_module: dict[str, list[VerilogCell]],
) -> list[ChangedSignalContext]:
    contexts = []
    seen: set[tuple[str, str, str]] = set()
    for sample in changed_connections:
        key = (sample.module, sample.left_signal, sample.right_signal)
        if key in seen:
            continue
        seen.add(key)
        contexts.append(
            _changed_signal_context(
                module=sample.module,
                left_signal=sample.left_signal,
                right_signal=sample.right_signal,
                left_cells=left_by_module.get(sample.module, []),
                right_cells=right_by_module.get(sample.module, []),
            )
        )
        if len(contexts) >= 10:
            break
    return contexts


def _changed_signal_context(
    module: str,
    left_signal: str,
    right_signal: str,
    left_cells: list[VerilogCell],
    right_cells: list[VerilogCell],
) -> ChangedSignalContext:
    left = _signal_connectivity(left_cells, left_signal)
    right = _signal_connectivity(right_cells, right_signal)
    left_driver_signatures = _ref_signatures(left.drivers)
    right_driver_signatures = _ref_signatures(right.drivers)
    left_load_signatures = _ref_signatures(left.loads)
    right_load_signatures = _ref_signatures(right.loads)
    return ChangedSignalContext(
        module=module,
        left_signal=left_signal,
        right_signal=right_signal,
        left=left,
        right=right,
        same_driver_signatures=left_driver_signatures == right_driver_signatures,
        same_load_signatures=left_load_signatures == right_load_signatures,
        left_driver_signatures=_count_samples(left_driver_signatures),
        right_driver_signatures=_count_samples(right_driver_signatures),
        left_load_signatures=_count_samples(left_load_signatures),
        right_load_signatures=_count_samples(right_load_signatures),
    )


def _ref_signatures(refs: list[CellPortRef]) -> Counter[str]:
    return Counter(f"{ref.cell_type}.{ref.port}" for ref in refs)


def _signal_connectivity(cells: list[VerilogCell], signal: str) -> SignalConnectivity:
    drivers: list[CellPortRef] = []
    loads: list[CellPortRef] = []
    driver_count = 0
    load_count = 0
    for index, cell in enumerate(cells):
        for port, connected in cell.ports.items():
            if connected != signal:
                continue
            ref = CellPortRef(
                cell_index=index,
                cell_type=cell.cell_type,
                instance=cell.instance,
                port=port,
                line=cell.line,
            )
            if _is_output_port(port):
                driver_count += 1
                if len(drivers) < 8:
                    drivers.append(ref)
            else:
                load_count += 1
                if len(loads) < 8:
                    loads.append(ref)
    return SignalConnectivity(
        signal=signal,
        driver_count=driver_count,
        load_count=load_count,
        drivers=drivers,
        loads=loads,
    )


def _is_output_port(port: str) -> bool:
    normalized = port.upper()
    if normalized in {"Y", "Z", "ZN", "Q", "QN", "S", "SO", "SUM", "CO", "CON", "COUT"}:
        return True
    return normalized.startswith(("Y", "Q", "Z"))


def _count_samples(counter: Counter[str], limit: int = 10) -> list[CountSample]:
    return [CountSample(name=name, count=count) for name, count in counter.most_common(limit)]


def _rename_conflicts(mapping: dict[tuple[str, str], set[str]]) -> list[SignalRenameConflict]:
    conflicts = []
    for (module, signal), targets in sorted(mapping.items()):
        if len(targets) > 1:
            conflicts.append(SignalRenameConflict(module=module, signal=signal, targets=sorted(targets)))
        if len(conflicts) >= 10:
            break
    return conflicts


def _is_simple_signal(expr: str) -> bool:
    if not expr or any(char.isspace() for char in expr):
        return False
    if any(char in expr for char in "{}(),"):
        return False
    if "'" in expr:
        return False
    return bool(re.match(r"^(\\[^ \t\r\n]+|[A-Za-z_$][A-Za-z0-9_$.\[\]:-]*|_[A-Za-z0-9_$.\[\]:-]+)$", expr))


def _print_comparison(comparison: VerilogNetlistComparison) -> None:
    print("[orfs-yosys-verilog-netlist-compare] summary")
    print(f"  left:  {comparison.left.path}")
    print(f"  right: {comparison.right.path}")
    print(f"  sha256: left={comparison.left.sha256} right={comparison.right.sha256}")
    print(f"  same sha256: {comparison.same_sha256}")
    print(f"  lines: left={comparison.left.line_count} right={comparison.right.line_count}")
    print(f"  modules: left={comparison.left.module_count} right={comparison.right.module_count}")
    print(f"  instances: left={comparison.left.total_instances} right={comparison.right.total_instances}")
    print(f"  same module names: {comparison.same_module_names}")
    print(f"  same cell type counts: {comparison.same_cell_type_counts}")
    print(f"  same per-module cell type counts: {comparison.same_module_cell_type_counts}")
    print(f"  same cell type order by module: {comparison.same_type_order_by_module}")
    print(f"  same instance order by module: {comparison.same_instance_order_by_module}")
    print(f"  same shape signatures by module: {comparison.same_shape_signatures_by_module}")
    print(f"  same port connections by order: {comparison.same_port_connections_by_order}")
    print(f"  same structural shape: {comparison.same_shape}")
    drift = comparison.cell_port_drift
    print(
        "  cell port drift: "
        f"comparable_cells={drift.comparable_cells}, "
        f"changed_cells={drift.changed_cells}, "
        f"same_value_multiset={drift.same_value_multiset_changed_cells}, "
        f"different_value_multiset={drift.different_value_multiset_changed_cells}"
    )
    if drift.same_value_multiset_cell_types:
        print(f"    same-value-multiset cell types: {_count_text(drift.same_value_multiset_cell_types)}")
    if drift.different_value_multiset_cell_types:
        print(f"    different-value-multiset cell types: {_count_text(drift.different_value_multiset_cell_types)}")
    if drift.same_value_multiset_changed_port_sets:
        print(
            "    same-value-multiset changed port sets: "
            f"{_count_text(drift.same_value_multiset_changed_port_sets)}"
        )
    if drift.different_value_multiset_changed_port_sets:
        print(
            "    different-value-multiset changed port sets: "
            f"{_count_text(drift.different_value_multiset_changed_port_sets)}"
        )
    if drift.same_value_multiset_cell_samples:
        print("    same-value-multiset drift samples:")
        for sample in drift.same_value_multiset_cell_samples[:5]:
            print(f"      {_cell_port_drift_sample_text(sample)}")
    if drift.different_value_multiset_cell_samples:
        print("    different-value-multiset drift samples:")
        for sample in drift.different_value_multiset_cell_samples[:5]:
            print(f"      {_cell_port_drift_sample_text(sample)}")
    if comparison.cell_port_drift_components:
        print("    drift sample component links:")
        for link in comparison.cell_port_drift_components[:10]:
            print(f"      {_cell_port_drift_component_link_text(link)}")
    rename = comparison.signal_rename
    print(
        "  signal rename map: "
        f"consistent={rename.consistent_signal_rename}, "
        f"changed={rename.changed_connections}, "
        f"simple_changed={rename.simple_changed_connections}, "
        f"complex_changed={rename.complex_changed_connections}, "
        f"left_conflicts={rename.left_conflict_count}, "
        f"right_conflicts={rename.right_conflict_count}"
    )
    if rename.changed_signal_pairs:
        print("  top changed signal pairs:")
        for sample in rename.changed_signal_pairs[:5]:
            print(f"    {sample.module}: {sample.left_signal} -> {sample.right_signal} ({sample.count})")
    if rename.changed_cell_types:
        print(f"  changed cell types: {_count_text(rename.changed_cell_types)}")
    if rename.changed_ports:
        print(f"  changed ports: {_count_text(rename.changed_ports)}")
    if rename.changed_modules:
        print(f"  changed modules: {_count_text(rename.changed_modules)}")
    if rename.changed_connection_samples:
        print("  first changed connections:")
        for sample in rename.changed_connection_samples[:5]:
            print(
                "    "
                f"{sample.module} index={sample.cell_index} "
                f"{sample.cell_type} {sample.instance}.{sample.port}: "
                f"{sample.left_signal} -> {sample.right_signal}"
            )
    if rename.changed_signal_contexts:
        print("  first changed signal contexts:")
        for context in rename.changed_signal_contexts[:3]:
            print(
                "    "
                f"{context.module}: {context.left_signal} "
                f"drivers/loads={context.left.driver_count}/{context.left.load_count} -> "
                f"{context.right_signal} "
                f"drivers/loads={context.right.driver_count}/{context.right.load_count}"
            )
    if rename.changed_signal_components:
        print("  changed signal components:")
        for component in rename.changed_signal_components[:3]:
            mismatch_text = ""
            if component.neighborhood.alignment.exact_mismatch_samples:
                mismatch = component.neighborhood.alignment.exact_mismatch_samples[0]
                mismatch_text = (
                    f" first_exact_mismatch={mismatch.left_cell_type}/{mismatch.right_cell_type}"
                    f" index={mismatch.cell_index}"
                    f" same_values={mismatch.same_value_multiset}"
                    f" commutative={mismatch.known_commutative_port_swap}"
                    f" group={','.join(mismatch.commutative_port_group)}"
                )
            print(
                "    "
                f"{component.module}: "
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
                f"{mismatch_text}"
            )
    alignment_summary = comparison.signal_component_alignment_summary
    if alignment_summary.component_count:
        print(
            "  signal component alignment summary: "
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
    if comparison.first_cell_diff:
        diff = comparison.first_cell_diff
        print(f"  first cell diff in module {diff.module} at instance index {diff.index}:")
        print(f"    left:  {_cell_text(diff.left)}")
        print(f"    right: {_cell_text(diff.right)}")
        if diff.port_diff:
            print(f"    same connection multiset: {diff.port_diff.same_connection_multiset}")
            if diff.port_diff.changed_ports:
                print(f"    changed ports: {diff.port_diff.changed_ports}")
    if comparison.left_cell_type_extra:
        print(f"  cell types extra in left:  {comparison.left_cell_type_extra}")
    if comparison.right_cell_type_extra:
        print(f"  cell types extra in right: {comparison.right_cell_type_extra}")


def _count_text(samples: list[CountSample]) -> str:
    return ", ".join(f"{sample.name}={sample.count}" for sample in samples[:5])


def _cell_port_drift_sample_text(sample: CellPortDriftSample) -> str:
    changed_ports = ", ".join(
        f"{port}:{values[0]}->{values[1]}" for port, values in sample.changed_ports.items()
    )
    return (
        f"{sample.module} index={sample.cell_index} "
        f"{sample.cell_type} {sample.instance} {changed_ports}"
    )


def _cell_port_drift_component_link_text(link: CellPortDriftComponentLink) -> str:
    changed_ports = ", ".join(
        f"{port}:{values[0]}->{values[1]}" for port, values in link.changed_ports.items()
    )
    if link.component_index is None:
        return (
            f"{link.drift_class} {link.module} index={link.cell_index} "
            f"{link.cell_type} {link.instance} {changed_ports} component=unmatched"
        )
    return (
        f"{link.drift_class} {link.module} index={link.cell_index} "
        f"{link.cell_type} {link.instance} {changed_ports} "
        f"component={link.component_index} "
        f"changed={link.component_changed_connections} "
        f"signals={link.component_left_signal_count}/{link.component_right_signal_count} "
        f"shared={link.component_shared_signal_count} "
        f"same_set={link.component_same_signal_set} "
        f"type_counts={link.component_same_cell_type_counts} "
        f"touch_sigs={link.component_same_touch_signature_counts} "
        f"align={link.component_alignment_same_by_value_multiset} "
        f"exact={link.component_alignment_exact_mismatches} "
        f"multiset={link.component_alignment_value_multiset_mismatches} "
        f"commutative_norm={link.component_alignment_commutative_normalized_mismatches} "
        f"commutative_exact={link.component_alignment_known_commutative_exact_mismatches} "
        f"all_commutative={link.component_alignment_all_exact_mismatches_known_commutative} "
        f"same_after_commutative_norm={link.component_alignment_same_after_commutative_normalization}"
    )


def _cell_text(cell: VerilogCell | None) -> str:
    if cell is None:
        return "missing"
    ports = ", ".join(f".{name}({value})" for name, value in cell.ports.items())
    return f"line {cell.line} {cell.cell_type} {cell.instance} ({ports})"


def _expectation_ok(comparison: VerilogNetlistComparison, expectation: str) -> bool:
    if expectation == "any":
        return True
    if expectation == "same":
        return comparison.identical
    if expectation == "different":
        return not comparison.identical
    if expectation == "same-shape":
        return comparison.same_shape
    raise ValueError(f"unknown expectation {expectation!r}")


_NON_CELL_STATEMENT_PREFIXES = {
    "assign",
    "defparam",
    "event",
    "genvar",
    "inout",
    "input",
    "integer",
    "localparam",
    "output",
    "parameter",
    "real",
    "realtime",
    "reg",
    "supply0",
    "supply1",
    "time",
    "tri",
    "wand",
    "wire",
    "wor",
}


if __name__ == "__main__":
    raise SystemExit(main())
