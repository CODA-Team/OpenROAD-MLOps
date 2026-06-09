# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
PYTHON_DIR = REPO / "flow" / "python"
OPENROAD_PYTHON_DIR = REPO / "tools" / "OpenROAD" / "python" / "openroad"


TOKENS = (
    "evalTclString(",
    "eval_tcl(",
    "source_tcl_file(",
    "run_tcl_compatible(",
    "write_net_rc_script.tcl",
)


@dataclass(frozen=True)
class AllowedBridge:
    path: str
    scan_token: str
    marker: str
    category: str
    reason: str
    next_step: str


@dataclass(frozen=True)
class BridgeUse:
    path: str
    line: int
    token: str
    text: str
    status: str
    category: str
    reason: str
    next_step: str


@dataclass(frozen=True)
class BridgeAudit:
    uses: list[BridgeUse]

    @property
    def unknown_count(self) -> int:
        return sum(1 for use in self.uses if use.status == "unknown")


ALLOWED_BRIDGES = (
    AllowedBridge(
        "flow/python/orfs/compat.py",
        "evalTclString(",
        "return ctx.design.evalTclString(script)",
        "compat-infrastructure",
        "The only raw OpenROAD Tcl evaluator entry point allowed in Python ORFS runtime.",
        "Keep all raw evalTclString use contained here and expose audited higher-level helpers.",
    ),
    AllowedBridge(
        "flow/python/orfs/compat.py",
        "eval_tcl(",
        "def eval_tcl(ctx, script: str) -> str:",
        "compat-infrastructure",
        "Central Tcl evaluator used by explicitly audited compatibility bridges.",
        "Keep as the only low-level Tcl execution primitive.",
    ),
    AllowedBridge(
        "flow/python/orfs/compat.py",
        "eval_tcl(",
        'return eval_tcl(ctx, f"source {_tcl_quote(str(path))}")',
        "compat-infrastructure",
        "Central Tcl evaluator used by explicitly audited compatibility bridges.",
        "Keep as the only low-level Tcl execution primitive.",
    ),
    AllowedBridge(
        "flow/python/orfs/compat.py",
        "source_tcl_file(",
        "def source_tcl_file(ctx, filename: str | Path) -> str:",
        "compat-infrastructure",
        "Central Tcl source helper used by script-pair compatibility paths.",
        "Keep all source-style fallback routed through this helper.",
    ),
    AllowedBridge(
        "flow/python/orfs/compat.py",
        "source_tcl_file(",
        "source_tcl_file(ctx, value)",
        "script-pair-compat",
        "Legacy explicit Tcl hooks and customization variables remain supported.",
        "Prefer same-path Python companions or explicit *_PY hooks for new flows.",
    ),
    AllowedBridge(
        "flow/python/orfs/compat.py",
        "source_tcl_file(",
        "source_tcl_file(ctx, tcl_value)",
        "script-pair-compat",
        "ORFS_SCRIPT_MODE=tcl and legacy Tcl-only hook variables are compatibility paths.",
        "Keep reducing actual users by adding direct Python companions.",
    ),
    AllowedBridge(
        "flow/python/orfs/compat.py",
        "source_tcl_file(",
        "source_tcl_file(ctx, path)",
        "script-pair-compat",
        "Explicit Tcl script-pair fallback is required to keep old Tcl customizations working.",
        "Do not add new callers without recording them in this audit.",
    ),
    AllowedBridge(
        "flow/python/orfs/openroad_helpers.py",
        "source_tcl_file(",
        "source_tcl_file(ctx, sdc_path)",
        "sdc-compat",
        "Default ORFS_SDC_MODE=auto/tcl intentionally executes original SDC Tcl.",
        "Use ORFS_SDC_MODE=python only for the restricted parser subset.",
    ),
    AllowedBridge(
        "flow/python/orfs/runner.py",
        "write_net_rc_script.tcl",
        'script = config.flow_home / "util" / "write_net_rc_script.tcl"',
        "rc-csv-tcl",
        "Legacy ORFS_WRITE_NET_RC_MODE=tcl keeps the original RC CSV Tcl script available.",
        "Default write_net_rc should stay on the direct Python OpenROAD stage after the rebuilt SWIG API is available.",
    ),
)


def audit_bridges() -> BridgeAudit:
    uses: list[BridgeUse] = []
    for path in _runtime_python_files():
        rel = _rel(path)
        for lineno, line in enumerate(path.read_text().splitlines(), start=1):
            for token in TOKENS:
                if token not in line:
                    continue
                if _is_direct_non_bridge(line, token):
                    continue
                match = _match_allowed(rel, line, token, ALLOWED_BRIDGES)
                uses.append(
                    BridgeUse(
                        path=rel,
                        line=lineno,
                        token=token,
                        text=line.strip(),
                        status="allowed" if match else "unknown",
                        category=match.category if match else "",
                        reason=match.reason if match else "",
                        next_step=match.next_step if match else "",
                    )
                )
    return BridgeAudit(uses=uses)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit intentional Tcl bridges left in the Python ORFS runtime.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument("--strict", action="store_true", help="Fail if any Tcl bridge use is not explicitly allowed.")
    args = parser.parse_args(argv)

    report = audit_bridges()
    if args.json:
        print(json.dumps(asdict(report), indent=2, sort_keys=True))
    else:
        _print_report(report)

    if args.strict and report.unknown_count:
        return 1
    return 0


def _runtime_python_files() -> list[Path]:
    orfs_files = [
        PYTHON_DIR / "orfs_flow.py",
        *sorted((PYTHON_DIR / "orfs").rglob("*.py")),
        *sorted((REPO / "flow" / "scripts").glob("*.py")),
        *sorted((REPO / "flow" / "platforms").rglob("*.py")),
        *sorted((REPO / "flow" / "designs").rglob("*.py")),
    ]
    runtime_files = [
        path
        for path in orfs_files
        if "/tools/" not in path.as_posix()
        and path.name != "__init__.py"
        and path.exists()
    ]
    runtime_files.extend(
        path
        for path in sorted(OPENROAD_PYTHON_DIR.rglob("*.py"))
        if path.name != "__init__.py"
    )
    return runtime_files


def _match_allowed(
    rel: str,
    line: str,
    token: str,
    allowed: tuple[AllowedBridge, ...],
) -> AllowedBridge | None:
    # Match the most specific source marker first.  Some audited bridge uses
    # contain a generic token such as source_tcl_file( plus a narrower call
    # shape; reporting the narrower category keeps the residual inventory useful.
    by_specificity = sorted(
        allowed,
        key=lambda item: len(item.marker),
        reverse=True,
    )
    for item in by_specificity:
        if item.path == rel and item.scan_token == token and item.marker in line:
            return item
    return None


def _is_direct_non_bridge(line: str, token: str) -> bool:
    return False


def _print_report(report: BridgeAudit) -> None:
    categories: dict[str, int] = {}
    for use in report.uses:
        category = use.category or "unknown"
        categories[category] = categories.get(category, 0) + 1
    print(f"Tcl bridge uses: {len(report.uses)}")
    for category, count in sorted(categories.items()):
        print(f"  {category}: {count}")
    unknown = [use for use in report.uses if use.status == "unknown"]
    if unknown:
        print("Unknown Tcl bridge uses:")
        for use in unknown:
            print(f"  {use.path}:{use.line}: {use.text}")


def _rel(path: Path) -> str:
    return path.resolve().relative_to(REPO).as_posix()


if __name__ == "__main__":
    raise SystemExit(main())
