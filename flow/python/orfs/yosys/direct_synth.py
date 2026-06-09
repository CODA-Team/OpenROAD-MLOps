# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

from dataclasses import dataclass, field

from .direct_common import YosysDirectUnavailable


EXPANDED_SYNTH_SUPPORTED_OPTIONS: tuple[str, ...] = (
    "-top",
    "-auto-top",
    "-flatten",
    "-hieropt",
    "-encfile",
    "-lut",
    "-nofsm",
    "-noabc",
    "-booth",
    "-noalumacc",
    "-nordff",
    "-noshare",
    "-abc9",
    "-flowmap",
    "-no-rw-check",
    "-extra-map",
    "-relativeshare",
)

EXPANDED_SYNTH_INTENTIONALLY_UNSUPPORTED_OPTIONS: tuple[str, ...] = (
    "-run",
)


@dataclass
class SynthOptions:
    top: str = ""
    autotop: bool = False
    flatten: bool = False
    noalumacc: bool = False
    nofsm: bool = False
    noabc: bool = False
    noshare: bool = False
    flowmap: bool = False
    booth: bool = False
    hieropt: bool = False
    relative_share: bool = False
    lut: int = 0
    abc: str = "abc"
    extra_maps: list[str] = field(default_factory=list)
    fsm_args: list[str] = field(default_factory=list)
    memory_args: list[str] = field(default_factory=list)

    @classmethod
    def from_args(cls, args: list[str]) -> "SynthOptions":
        opts = cls()
        index = 0
        while index < len(args):
            arg = args[index]
            if arg == "-top":
                opts.top = _arg_value(args, index, arg)
                index += 2
            elif arg == "-auto-top":
                opts.autotop = True
                index += 1
            elif arg == "-flatten":
                opts.flatten = True
                index += 1
            elif arg == "-encfile":
                opts.fsm_args.extend(["-encfile", _arg_value(args, index, arg)])
                index += 2
            elif arg == "-lut":
                value = _arg_value(args, index, arg)
                try:
                    opts.lut = int(value)
                except ValueError as exc:
                    raise YosysDirectUnavailable(f"invalid integer value for -lut: {value}") from exc
                index += 2
            elif arg == "-nofsm":
                opts.nofsm = True
                index += 1
            elif arg == "-noabc":
                opts.noabc = True
                index += 1
            elif arg == "-booth":
                opts.booth = True
                index += 1
            elif arg == "-noalumacc":
                opts.noalumacc = True
                index += 1
            elif arg == "-nordff":
                opts.memory_args.append("-nordff")
                index += 1
            elif arg == "-noshare":
                opts.noshare = True
                index += 1
            elif arg == "-abc9":
                opts.abc = "abc9"
                index += 1
            elif arg == "-flowmap":
                opts.flowmap = True
                index += 1
            elif arg == "-no-rw-check":
                opts.memory_args.append("-no-rw-check")
                index += 1
            elif arg == "-extra-map":
                opts.extra_maps.append(_arg_value(args, index, arg))
                index += 2
            elif arg == "-hieropt":
                opts.hieropt = True
                index += 1
            elif arg == "-relativeshare":
                opts.relative_share = True
                index += 1
            else:
                raise YosysDirectUnavailable(f"unsupported synth argument for direct pyosys: {arg}")
        if opts.abc == "abc9" and not opts.lut:
            raise YosysDirectUnavailable("direct pyosys synth only supports -abc9 together with -lut")
        if opts.flowmap and not opts.lut:
            raise YosysDirectUnavailable("direct pyosys synth only supports -flowmap together with -lut")
        return opts


def _arg_value(args: list[str], index: int, option: str) -> str:
    if index + 1 >= len(args):
        raise YosysDirectUnavailable(f"missing value after {option}")
    return args[index + 1]
