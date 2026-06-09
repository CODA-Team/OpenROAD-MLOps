# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
YOSYS_MAKEFILE = REPO / "tools" / "yosys" / "Makefile"
TECHMAP_CC = REPO / "tools" / "yosys" / "passes" / "techmap" / "techmap.cc"
FSM_EXTRACT_CC = REPO / "tools" / "yosys" / "passes" / "fsm" / "fsm_extract.cc"
RTLIL_H = REPO / "tools" / "yosys" / "kernel" / "rtlil.h"
RTLIL_CC = REPO / "tools" / "yosys" / "kernel" / "rtlil.cc"
REGISTER_CC = REPO / "tools" / "yosys" / "kernel" / "register.cc"
UTILS_H = REPO / "tools" / "yosys" / "kernel" / "utils.h"
YOSYS_DIRECT_PY = REPO / "flow" / "python" / "orfs" / "yosys_direct.py"


@dataclass(frozen=True)
class Evidence:
    path: str
    token: str
    present: bool
    meaning: str


@dataclass(frozen=True)
class TechmapSourceAudit:
    evidence: list[Evidence]
    conclusion: str

    @property
    def passed(self) -> bool:
        return all(item.present for item in self.evidence)


def audit_techmap_source() -> TechmapSourceAudit:
    evidence = [
        _evidence(
            TECHMAP_CC,
            "sort_cells<IdString::compare_ptr_by_name<RTLIL::Cell>>",
            "techmap's default cell worklist still uses IdString::compare_ptr_by_name",
        ),
        _evidence(
            UTILS_H,
            "std::map<T, int, C> node_to_index",
            "TopoSort traversal order is keyed by the supplied comparator",
        ),
        _evidence(
            RTLIL_H,
            "return (a == nullptr || b == nullptr) ? (a < b) : (a->name < b->name);",
            "compare_ptr_by_name compares object names through IdString::operator<",
        ),
        _evidence(
            RTLIL_H,
            "inline bool operator<(IdString rhs) const {\n\t\treturn index_ < rhs.index_;",
            "IdString::operator< compares global IdString indexes, not textual names",
        ),
        _evidence(
            RTLIL_H,
            "inline bool lt_by_name(IdString rhs) const",
            "Yosys has a textual-name comparator available",
        ),
        _evidence(
            RTLIL_H,
            "static std::vector<int> global_free_idx_list_",
            "IdString keeps a reusable free-index list for non-autoidx names",
        ),
        _evidence(
            RTLIL_CC,
            "int idx = global_free_idx_list_.back();",
            "new non-autoidx IdStrings reuse the last free index before extending storage",
        ),
        _evidence(
            RTLIL_CC,
            "global_free_idx_list_.push_back(i);",
            "OwningIdString garbage collection can add freed indexes back to the reusable list",
        ),
        _evidence(
            REGISTER_CC,
            "IdString::checkpoint();",
            "Yosys calls the IdString checkpoint hook after pass execution",
        ),
        _evidence(
            RTLIL_H,
            "YOSYS_SORT_ID_FREE_LIST",
            "the source has an optional compile-time hook to sort the IdString free list at checkpoints",
        ),
        _evidence(
            YOSYS_MAKEFILE,
            "CXXFLAGS += -DYOSYS_SORT_ID_FREE_LIST",
            "the local Yosys build enables deterministic IdString free-list sorting",
        ),
        _evidence(
            FSM_EXTRACT_CC,
            'module->addWire(stringf("$fsm_unconnect$%d", autoidx++), unconn_sig.size())',
            "fsm_extract creates the $fsm_unconnect names whose IdString indexes first diverge in the gcd xtrace probe",
        ),
        _evidence(
            TECHMAP_CC,
            "struct CompareCellByTextName",
            "experimental techmap comparator can order cells by textual name",
        ),
        _evidence(
            TECHMAP_CC,
            "-stable_cell_order",
            "experimental techmap command-line switch is present",
        ),
        _evidence(
            YOSYS_DIRECT_PY,
            "ORFS_YOSYS_DIRECT_STABLE_TECHMAP_ORDER",
            "direct pyosys enables stable techmap ordering only through an explicit env switch",
        ),
        _evidence(
            YOSYS_DIRECT_PY,
            "ORFS_YOSYS_DIRECT_STABLE_TECHMAP_SCOPE",
            "direct pyosys can scope stable techmap ordering to named techmap call sites",
        ),
    ]
    conclusion = (
        "techmap's default cell TopoSort remains sensitive to live IdString creation order. "
        "A byte-identical RTLIL checkpoint can still enter techmap with different "
        "IdString indexes in different pyosys/Tcl-compatible process histories. The "
        "current gcd xtrace probe narrows the first live-index divergence to fsm_extract "
        "$fsm_unconnect name creation, consistent with IdString free-index reuse before "
        "techmap later orders cells by IdString index. "
        "An experimental, default-off -stable_cell_order path now exists for rebuild-time "
        "A/B testing from direct pyosys."
    )
    return TechmapSourceAudit(evidence=evidence, conclusion=conclusion)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit Yosys source evidence for techmap IdString/order sensitivity."
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument("--strict", action="store_true", help="Return nonzero if expected source evidence is missing.")
    args = parser.parse_args(argv)

    report = audit_techmap_source()
    if args.json:
        print(json.dumps(asdict(report), indent=2, sort_keys=True))
    else:
        _print_report(report)

    if args.strict and not report.passed:
        return 1
    return 0


def _evidence(path: Path, token: str, meaning: str) -> Evidence:
    text = path.read_text()
    return Evidence(
        path=str(path.relative_to(REPO)),
        token=token,
        present=token in text,
        meaning=meaning,
    )


def _print_report(report: TechmapSourceAudit) -> None:
    print("Yosys techmap source audit")
    for item in report.evidence:
        status = "present" if item.present else "missing"
        print(f"  {status}: {item.path}")
        print(f"    token: {item.token}")
        print(f"    meaning: {item.meaning}")
    print(f"conclusion: {report.conclusion}")


if __name__ == "__main__":
    raise SystemExit(main())
