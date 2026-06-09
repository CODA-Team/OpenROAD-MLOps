# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


REPO = Path(__file__).resolve().parents[4]
FLOW = REPO / "flow"
PYTHON_DIR = FLOW / "python"
sys.path.insert(0, str(PYTHON_DIR))

from orfs.config import load_flow_config
from orfs.pyosys_debug import enable_xtrace_from_env
from orfs.tools.yosys_techmap_log_compare import TechmapLogSummary, compare_techmap_logs
from orfs.yosys_helpers import _pyosys_pythonpath


@dataclass
class ProbeRun:
    mode: str
    log: str
    rtlil: str
    sha256: str


@dataclass
class IsolatedTechmapSummary:
    input_rtlil: str
    techmap_args: list[str]
    run_tail: bool
    direct: ProbeRun
    tcl_compatible: ProbeRun
    output_same: bool
    log_comparison: TechmapLogSummary

    @property
    def equivalent(self) -> bool:
        return self.output_same and self.log_comparison.identical

    @property
    def has_difference(self) -> bool:
        return not self.equivalent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run one isolated Yosys techmap from the same RTLIL checkpoint in direct and Tcl-compatible pyosys modes."
    )
    parser.add_argument("rtlil", help="RTLIL checkpoint to read before techmap.")
    parser.add_argument(
        "--design-config",
        default="designs/nangate45/gcd/config.mk",
        help="Design config.mk used only to resolve the pyosys import path.",
    )
    parser.add_argument(
        "--work-dir",
        default="orfs_py_yosys_isolated_techmap_probe",
        help="Directory for logs and isolated RTLIL outputs.",
    )
    parser.add_argument(
        "--map",
        dest="maps",
        action="append",
        default=[],
        help="Add one techmap -map argument. Defaults to +/techmap.v and common lcu_kogge_stone.v.",
    )
    parser.add_argument(
        "--run-tail",
        action="store_true",
        help="After techmap, also run opt -fast, hierarchy -check, stat, and check before writing RTLIL.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--expect",
        choices=("any", "same", "different"),
        default="any",
        help="Optional expectation for script use.",
    )
    parser.add_argument(
        "--child-mode",
        choices=("direct", "tclcompat"),
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--log", help=argparse.SUPPRESS)
    parser.add_argument("--out", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.child_mode:
        _run_child(
            args.child_mode,
            Path(args.rtlil).resolve(),
            Path(args.log).resolve(),
            Path(args.out).resolve(),
            _techmap_args(args.maps),
            args.run_tail,
        )
        return 0

    summary = run_probe(
        rtlil=Path(args.rtlil).resolve(),
        design_config=args.design_config,
        work_dir=Path(args.work_dir).resolve(),
        techmap_args=_techmap_args(args.maps),
        run_tail=args.run_tail,
    )
    if args.json:
        print(json.dumps(asdict(summary), indent=2, sort_keys=True))
    else:
        _print_summary(summary)

    return 0 if _expectation_ok(summary, args.expect) else 1


def run_probe(
    rtlil: Path,
    design_config: str,
    work_dir: Path,
    techmap_args: list[str],
    run_tail: bool = False,
) -> IsolatedTechmapSummary:
    if not rtlil.exists():
        raise FileNotFoundError(rtlil)
    work_dir.mkdir(parents=True, exist_ok=True)
    config = load_flow_config(design_config)
    env = os.environ.copy()
    env["PYTHONPATH"] = _pyosys_pythonpath(config, env)

    direct = _run_mode("direct", rtlil, work_dir, techmap_args, run_tail, env)
    tcl = _run_mode("tclcompat", rtlil, work_dir, techmap_args, run_tail, env)
    log_comparison = compare_techmap_logs(Path(direct.log), Path(tcl.log))
    return IsolatedTechmapSummary(
        input_rtlil=str(rtlil),
        techmap_args=techmap_args,
        run_tail=run_tail,
        direct=direct,
        tcl_compatible=tcl,
        output_same=direct.sha256 == tcl.sha256,
        log_comparison=log_comparison,
    )


def _run_mode(
    mode: str,
    rtlil: Path,
    work_dir: Path,
    techmap_args: list[str],
    run_tail: bool,
    env: dict[str, str],
) -> ProbeRun:
    log = work_dir / f"{mode}.log"
    out = work_dir / f"{mode}.rtlil"
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--child-mode",
        mode,
        "--log",
        str(log),
        "--out",
        str(out),
        str(rtlil),
    ]
    for map_file in _map_files_from_techmap_args(techmap_args):
        command.extend(["--map", map_file])
    if run_tail:
        command.append("--run-tail")
    print(f"[orfs-yosys-isolated-techmap] running {mode}: {shlex.join(command)}")
    subprocess.run(command, check=True, env=env)
    return ProbeRun(mode=mode, log=str(log), rtlil=str(out), sha256=_sha256(out))


def _run_child(mode: str, rtlil: Path, log: Path, out: Path, techmap_args: list[str], run_tail: bool) -> None:
    from pyosys import libyosys as ys

    enable_xtrace_from_env(ys)
    log.parent.mkdir(parents=True, exist_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    design = ys.Design()
    commands = [
        ["read_rtlil", str(rtlil)],
        techmap_args,
    ]
    if run_tail:
        commands.extend(
            [
                ["opt", "-fast"],
                ["hierarchy", "-check"],
                ["stat"],
                ["check"],
            ]
        )
    commands.append(["write_rtlil", str(out)])
    if mode == "direct":
        log.write_text("")
        for command in commands:
            ys.run_pass(f"tee -a {_token(str(log))} {_command(command)}", design)
        return

    script = out.with_suffix(".tcl")
    script.write_text("yosys -import\n" + "\n".join(_command(command) for command in commands) + "\n")
    ys.run_pass(f"tee -o {_token(str(log))} tcl {_token(str(script))}", design)


def _techmap_args(maps: list[str]) -> list[str]:
    if not maps:
        maps = ["+/techmap.v", str(FLOW / "platforms" / "common" / "lcu_kogge_stone.v")]
    args = ["techmap"]
    for map_file in maps:
        args.extend(["-map", map_file])
    return args


def _map_files_from_techmap_args(args: list[str]) -> list[str]:
    if not args or args[0] != "techmap":
        raise ValueError(f"expected techmap command args, got {args!r}")
    maps: list[str] = []
    index = 1
    while index < len(args):
        if args[index] != "-map" or index + 1 >= len(args):
            raise ValueError(f"expected only techmap -map FILE args, got {args!r}")
        maps.append(args[index + 1])
        index += 2
    return maps


def _command(args: list[str]) -> str:
    return " ".join(_token(arg) for arg in args)


def _token(value: str) -> str:
    if re.search(r"\s", value):
        raise ValueError(f"Yosys token contains whitespace and cannot be passed safely: {value}")
    return value


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _print_summary(summary: IsolatedTechmapSummary) -> None:
    print("[orfs-yosys-isolated-techmap] summary")
    print(f"  input: {summary.input_rtlil}")
    print(f"  techmap: {' '.join(summary.techmap_args)}")
    print(f"  run tail: {summary.run_tail}")
    print(f"  direct rtlil: {summary.direct.rtlil}")
    print(f"  tcl rtlil:    {summary.tcl_compatible.rtlil}")
    print(f"  direct sha256: {summary.direct.sha256}")
    print(f"  tcl sha256:    {summary.tcl_compatible.sha256}")
    print(f"  output same: {summary.output_same}")
    print(f"  techmap use tuples same: {summary.log_comparison.same_use_tuples}")
    if summary.log_comparison.first_type_diff:
        diff = summary.log_comparison.first_type_diff
        print(f"  first type diff at index {diff.index}: {diff.left} vs {diff.right}")


def _expectation_ok(summary: IsolatedTechmapSummary, expectation: str) -> bool:
    if expectation == "any":
        return True
    if expectation == "same":
        return summary.equivalent
    if expectation == "different":
        return summary.has_difference
    raise ValueError(f"unknown expectation {expectation!r}")


if __name__ == "__main__":
    raise SystemExit(main())
