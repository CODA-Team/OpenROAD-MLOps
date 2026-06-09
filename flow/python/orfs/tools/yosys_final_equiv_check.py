# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.config import load_flow_config


@dataclass
class FinalEquivSummary:
    design_config: str
    top_module: str
    direct_netlist: str
    tcl_compatible_netlist: str
    yosys: str
    work_dir: str
    script: str
    log: str
    rtlil: str
    return_code: int
    proven: int
    unproven: int
    unproven_outputs: int
    unproven_internal: int
    output_ports: list[str]
    unproven_signals: list[str]
    full_equivalence: bool
    observable_output_equivalence: bool
    base_case_failed: bool
    timed_out: bool


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run a Yosys final-netlist equivalence check between direct-pyosys "
            "and Tcl-compatible pyosys outputs."
        )
    )
    parser.add_argument("--design-config", required=True, help="Design config.mk, relative to flow/ unless absolute.")
    parser.add_argument("--direct-netlist", required=True, help="Direct-pyosys mapped Verilog netlist.")
    parser.add_argument("--tcl-compatible-netlist", required=True, help="Tcl-compatible mapped Verilog netlist.")
    parser.add_argument("--work-dir", default="orfs_py_yosys_final_equiv", help="Directory for the Yosys script/log/RTLIL dump.")
    parser.add_argument("--top", help="Top module. Defaults to DESIGN_NAME from config.mk.")
    parser.add_argument("--yosys", help="Yosys executable. Defaults to tools/install/yosys/bin/yosys when present.")
    parser.add_argument("--seq", type=int, default=10, help="Sequence depth for equiv_simple/equiv_induct.")
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=0.0,
        help="Optional Yosys runtime timeout. Default 0 means no timeout.",
    )
    parser.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Override one flow variable while resolving config/libs. May be passed multiple times.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--expect",
        choices=("any", "observable", "full"),
        default="observable",
        help="Exit expectation. observable accepts proven top outputs with internal unproven points.",
    )
    args = parser.parse_args(argv)

    summary = run_final_equiv_check(
        design_config=args.design_config,
        direct_netlist=Path(args.direct_netlist),
        tcl_compatible_netlist=Path(args.tcl_compatible_netlist),
        work_dir=Path(args.work_dir),
        overrides=_parse_overrides(args.overrides),
        top=args.top,
        yosys=Path(args.yosys) if args.yosys else None,
        seq=args.seq,
        timeout_seconds=args.timeout_seconds,
    )
    if args.json:
        print(json.dumps(asdict(summary), indent=2, sort_keys=True))
    else:
        print_summary(summary)

    if args.expect == "any":
        return 0
    if args.expect == "full":
        return 0 if summary.full_equivalence else 1
    return 0 if summary.observable_output_equivalence else 1


def run_final_equiv_check(
    *,
    design_config: str,
    direct_netlist: Path,
    tcl_compatible_netlist: Path,
    work_dir: Path,
    overrides: dict[str, str] | None = None,
    top: str | None = None,
    yosys: Path | None = None,
    seq: int = 10,
    timeout_seconds: float = 0.0,
) -> FinalEquivSummary:
    config = load_flow_config(design_config, overrides=overrides or {})
    top_module = top or config.get("DESIGN_NAME")
    if not top_module:
        raise ValueError("top module is empty; pass --top or set DESIGN_NAME")

    direct_netlist = _resolve(direct_netlist)
    tcl_compatible_netlist = _resolve(tcl_compatible_netlist)
    if not direct_netlist.exists():
        raise FileNotFoundError(direct_netlist)
    if not tcl_compatible_netlist.exists():
        raise FileNotFoundError(tcl_compatible_netlist)

    liberty_files = [Path(item) for item in config.words("LIB_FILES")]
    if not liberty_files:
        liberty_files = [Path(item) for item in config.words("LIB_FILES_NOIRDROP")]
    if not liberty_files:
        raise ValueError("no LIB_FILES or LIB_FILES_NOIRDROP found in flow config")

    yosys_exe = yosys or _default_yosys(config)
    work_dir = _resolve(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    script_path = work_dir / "final_equiv.ys"
    log_path = work_dir / "final_equiv.log"
    rtlil_path = work_dir / "final_equiv.rtlil"
    script_path.write_text(
        _yosys_script(
            top_module=top_module,
            direct_netlist=direct_netlist,
            tcl_compatible_netlist=tcl_compatible_netlist,
            liberty_files=liberty_files,
            rtlil_path=rtlil_path,
            seq=seq,
        )
    )

    timed_out = False
    return_code = 0
    with log_path.open("w") as log_stream:
        try:
            proc = subprocess.run(
                [str(yosys_exe), "-s", str(script_path)],
                text=True,
                stdout=log_stream,
                stderr=subprocess.STDOUT,
                check=False,
                timeout=timeout_seconds if timeout_seconds > 0 else None,
            )
            return_code = proc.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            return_code = 124
            log_stream.write(
                f"\n[orfs-yosys-final-equiv] timed out after {timeout_seconds:.1f} seconds\n"
            )

    yosys_output = log_path.read_text(errors="replace")

    output_ports = sorted(_top_outputs(direct_netlist, top_module))
    proven, unproven = _equiv_counts(yosys_output)
    unproven_signals = _unproven_signals(yosys_output)
    unproven_outputs = sum(1 for signal in unproven_signals if _signal_base(signal) in output_ports)
    full_equivalence = return_code == 0 and unproven == 0
    observable_output_equivalence = return_code == 0 and unproven_outputs == 0 and proven > 0

    return FinalEquivSummary(
        design_config=str(config.design_config),
        top_module=top_module,
        direct_netlist=str(direct_netlist),
        tcl_compatible_netlist=str(tcl_compatible_netlist),
        yosys=str(yosys_exe),
        work_dir=str(work_dir),
        script=str(script_path),
        log=str(log_path),
        rtlil=str(rtlil_path),
        return_code=return_code,
        proven=proven,
        unproven=unproven,
        unproven_outputs=unproven_outputs,
        unproven_internal=max(unproven - unproven_outputs, 0),
        output_ports=output_ports,
        unproven_signals=unproven_signals,
        full_equivalence=full_equivalence,
        observable_output_equivalence=observable_output_equivalence,
        base_case_failed="Proof for base case failed" in yosys_output,
        timed_out=timed_out,
    )


def print_summary(summary: FinalEquivSummary) -> None:
    print("[orfs-yosys-final-equiv] summary")
    print(f"  top:        {summary.top_module}")
    print(f"  yosys:      {summary.yosys}")
    print(f"  direct:     {summary.direct_netlist}")
    print(f"  tcl-compat: {summary.tcl_compatible_netlist}")
    print(f"  log:        {summary.log}")
    print(f"  rtlil:      {summary.rtlil}")
    print(f"  proven:     {summary.proven}")
    print(f"  unproven:   {summary.unproven}")
    print(f"    outputs:  {summary.unproven_outputs}")
    print(f"    internal: {summary.unproven_internal}")
    print(f"  full equivalence:              {summary.full_equivalence}")
    print(f"  observable output equivalence: {summary.observable_output_equivalence}")
    if summary.timed_out:
        print("  note: Yosys equivalence check timed out before completing")
    if summary.base_case_failed:
        print("  note: equiv_induct reported a failed base case for remaining internal points")
    if summary.unproven_signals:
        print("  unproven signals:")
        for signal in summary.unproven_signals[:20]:
            print(f"    {signal}")
        if len(summary.unproven_signals) > 20:
            print(f"    ... {len(summary.unproven_signals) - 20} more")


def _parse_overrides(items: list[str]) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"--set expects KEY=VALUE, got {item!r}")
        key, value = item.split("=", 1)
        if not key.strip():
            raise ValueError(f"--set expects non-empty KEY, got {item!r}")
        overrides[key.strip()] = value
    return overrides


def _yosys_script(
    *,
    top_module: str,
    direct_netlist: Path,
    tcl_compatible_netlist: Path,
    liberty_files: list[Path],
    rtlil_path: Path,
    seq: int,
) -> str:
    read_libs = "\n".join(_read_liberty_line(path) for path in liberty_files)
    return "\n".join(
        [
            read_libs,
            f"read_verilog {_yosys_token(direct_netlist)}",
            f"hierarchy -top {_yosys_id(top_module)}",
            "setattr -unset keep_hierarchy",
            "setattr -mod -unset keep_hierarchy",
            "flatten",
            "async2sync",
            "dffunmap",
            "opt_clean",
            "design -stash gold",
            read_libs,
            f"read_verilog {_yosys_token(tcl_compatible_netlist)}",
            f"hierarchy -top {_yosys_id(top_module)}",
            "setattr -unset keep_hierarchy",
            "setattr -mod -unset keep_hierarchy",
            "flatten",
            "async2sync",
            "dffunmap",
            "opt_clean",
            "design -stash gate",
            "design -import gold -as gold",
            "design -import gate -as gate",
            "equiv_make gold gate equiv",
            "prep -top equiv",
            f"equiv_simple -seq {seq}",
            f"equiv_induct -seq {seq}",
            "equiv_status",
            f"write_rtlil {_yosys_token(rtlil_path)}",
            "",
        ]
    )


def _read_liberty_line(path: Path) -> str:
    return "read_liberty -ignore_miss_func -ignore_miss_data_latch " + _yosys_token(path)


def _equiv_counts(text: str) -> tuple[int, int]:
    matches = re.findall(r"Of those cells\s+(\d+)\s+are proven and\s+(\d+)\s+are unproven", text)
    if matches:
        proven, unproven = matches[-1]
        return int(proven), int(unproven)
    matches = re.findall(r"Proved\s+(\d+)\s+previously unproven \$equiv cells", text)
    if matches:
        return int(matches[-1]), 0
    return 0, 0


def _unproven_signals(text: str) -> list[str]:
    signals: list[str] = []
    pattern = re.compile(r"^\s+Unproven \$equiv .*?:\s+(.+)$")
    for line in text.splitlines():
        match = pattern.match(line)
        if not match:
            continue
        left = match.group(1).split()[0]
        signals.append(left)
    return signals


def _top_outputs(path: Path, top_module: str) -> set[str]:
    text = path.read_text(errors="replace")
    module_re = re.compile(rf"^\s*module\s+{re.escape(top_module)}\b", re.MULTILINE)
    match = module_re.search(text)
    if not match:
        return set()
    end = text.find("endmodule", match.end())
    if end == -1:
        return set()
    body = text[match.end():end]
    outputs: set[str] = set()
    for raw_line in body.splitlines():
        line = raw_line.split("//", 1)[0].strip()
        if not line.startswith("output"):
            continue
        line = line.rstrip(";")
        line = re.sub(r"\[[^\]]+\]", " ", line)
        line = re.sub(r"\b(output|wire|reg|logic|signed)\b", " ", line)
        for item in line.split(","):
            name = item.strip().split()[-1:] or [""]
            clean = name[0].strip().lstrip("\\")
            if clean:
                outputs.add(clean)
    return outputs


def _signal_base(signal: str) -> str:
    signal = signal.strip().lstrip("\\")
    signal = re.sub(r"_(gold|gate)$", "", signal)
    signal = signal.split("[", 1)[0].strip()
    return signal


def _default_yosys(config) -> Path:
    local = config.repo_root / "tools" / "install" / "yosys" / "bin" / "yosys"
    if local.exists():
        return local
    configured = Path(config.get("YOSYS_EXE"))
    if configured.exists():
        return configured
    raise FileNotFoundError(local)


def _resolve(path: Path) -> Path:
    return path if path.is_absolute() else (Path.cwd() / path).resolve()


def _yosys_token(path: Path) -> str:
    value = str(path)
    if re.search(r"\s", value):
        raise ValueError(f"Yosys script path contains whitespace: {value}")
    return value


def _yosys_id(name: str) -> str:
    if re.match(r"^[A-Za-z_][A-Za-z0-9_$]*$", name):
        return name
    escaped = name if name.startswith("\\") else "\\" + name
    return escaped


if __name__ == "__main__":
    raise SystemExit(main())
