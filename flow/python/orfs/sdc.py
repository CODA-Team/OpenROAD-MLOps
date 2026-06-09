# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

from pathlib import Path
import re

try:
    from openroad import sta as _sta_module
except ImportError:
    _sta_module = None


class _StaProxy:
    def __getattr__(self, name):
        if _sta_module is None:
            raise ImportError(
                "openroad.sta is not available in this OpenROAD Python build; "
                "use ORFS_SDC_MODE=auto or ORFS_SDC_MODE=tcl for Tcl-compatible SDC, "
                "or rebuild/export the STA Python helper API before using ORFS_SDC_MODE=python"
            )
        return getattr(_sta_module, name)


sta = _StaProxy()


def read_sdc_file(design, filename: str | Path) -> None:
    """Read an ORFS SDC subset without invoking Tcl."""
    path = Path(filename)
    variables: dict[str, list[str]] = {}
    for words in _parse_commands(path.read_text()):
        if not words:
            continue
        words = _expand_words(design, words, variables)
        if not words:
            continue
        command, args = words[0], words[1:]
        if command == "set":
            if len(args) < 2:
                raise ValueError(f"{path}: set requires a variable and value")
            variables[args[0]] = args[1:]
            continue
        if command == "current_design":
            continue
        _dispatch(design, command, args, path)


def _dispatch(design, command: str, args: list[str], path: Path) -> None:
    opts, positional = _options(args)
    if command == "create_clock":
        sta.create_clock(
            design,
            positional,
            name=_one(opts, "-name"),
            period=_one(opts, "-period"),
            waveform=opts.get("-waveform", [None])[0],
            add="-add" in opts,
        )
    elif command == "set_input_delay":
        delay, objects = _delay_objects(positional, command)
        sta.set_input_delay(design, delay, objects, **_port_delay_kwargs(opts))
    elif command == "set_output_delay":
        delay, objects = _delay_objects(positional, command)
        sta.set_output_delay(design, delay, objects, **_port_delay_kwargs(opts))
    elif command == "set_driving_cell":
        objects = positional
        sta.set_driving_cell(
            design,
            objects,
            lib_cell=_one(opts, "-lib_cell") or _one(opts, "-cell"),
            library=_one(opts, "-library"),
            pin=_one(opts, "-pin"),
            from_pin=_one(opts, "-from_pin"),
            input_transition_rise=float(_one(opts, "-input_transition_rise") or 0.0),
            input_transition_fall=float(_one(opts, "-input_transition_fall") or 0.0),
            rise="-rise" in opts,
            fall="-fall" in opts,
            min="-min" in opts,
            max="-max" in opts,
        )
    elif command == "set_load":
        delay, objects = _delay_objects(positional, command)
        sta.set_load(
            design,
            float(delay),
            objects,
            rise="-rise" in opts,
            fall="-fall" in opts,
            min="-min" in opts,
            max="-max" in opts,
            subtract_pin_load="-subtract_pin_load" in opts,
            pin_load="-pin_load" in opts,
            wire_load="-wire_load" in opts,
        )
    elif command == "set_propagated_clock":
        sta.set_propagated_clock(design, positional)
    elif command == "unset_propagated_clock":
        sta.unset_propagated_clock(design, positional)
    elif command == "set_clock_latency":
        delay, objects = _delay_objects(positional, command)
        sta.set_clock_latency(
            design,
            delay,
            objects,
            source="-source" in opts,
            clock=_one(opts, "-clock"),
            rise="-rise" in opts,
            fall="-fall" in opts,
            min="-min" in opts,
            max="-max" in opts,
            early="-early" in opts,
            late="-late" in opts,
        )
    elif command in {"source", "include"}:
        include = Path(positional[0])
        if not include.is_absolute():
            include = path.parent / include
        read_sdc_file(design, include)
    else:
        raise NotImplementedError(f"{path}: SDC command '{command}' is not yet supported by pure Python ORFS")


def _delay_objects(positional: list[str], command: str):
    if len(positional) < 2:
        raise ValueError(f"{command} requires a value and object list")
    return positional[0], positional[1:]


def _port_delay_kwargs(opts: dict[str, list[str]]):
    return {
        "rise": "-rise" in opts,
        "fall": "-fall" in opts,
        "max": "-max" in opts,
        "min": "-min" in opts,
        "clock": _one(opts, "-clock"),
        "clock_fall": "-clock_fall" in opts,
        "reference_pin": _one(opts, "-reference_pin"),
        "source_latency_included": "-source_latency_included" in opts,
        "network_latency_included": "-network_latency_included" in opts,
        "add_delay": "-add_delay" in opts,
    }


def _one(opts: dict[str, list[str]], key: str):
    values = opts.get(key)
    return values[-1] if values else None


def _options(args: list[str]):
    opts: dict[str, list[str]] = {}
    positional: list[str] = []
    flags = {
        "-add",
        "-rise",
        "-fall",
        "-max",
        "-min",
        "-clock_fall",
        "-source_latency_included",
        "-network_latency_included",
        "-add_delay",
        "-subtract_pin_load",
        "-pin_load",
        "-wire_load",
        "-source",
        "-early",
        "-late",
        "-no_clocks",
        "-quiet",
    }
    index = 0
    while index < len(args):
        arg = args[index]
        if arg.startswith("-"):
            if arg in flags:
                opts.setdefault(arg, []).append("1")
                index += 1
            else:
                if index + 1 >= len(args):
                    raise ValueError(f"missing value for {arg}")
                opts.setdefault(arg, []).append(args[index + 1])
                index += 2
        else:
            positional.append(arg)
            index += 1
    return opts, positional


def _parse_commands(text: str):
    for command in _command_strings(_join_continuations(_strip_comments(text))):
        yield _parse_words(command)


def _strip_comments(text: str) -> str:
    lines = []
    for line in text.splitlines():
        out = []
        brace_depth = 0
        in_quote = False
        for char in line:
            if char == '"' and brace_depth == 0:
                in_quote = not in_quote
            elif not in_quote and char == "{":
                brace_depth += 1
            elif not in_quote and char == "}" and brace_depth:
                brace_depth -= 1
            elif not in_quote and brace_depth == 0 and char == "#":
                break
            out.append(char)
        lines.append("".join(out))
    return "\n".join(lines)


def _join_continuations(text: str) -> str:
    lines = []
    pending = ""
    for line in text.splitlines():
        stripped = line.rstrip()
        if stripped.endswith("\\"):
            pending += stripped[:-1] + " "
        else:
            lines.append(pending + stripped)
            pending = ""
    if pending:
        lines.append(pending)
    return "\n".join(lines)


def _command_strings(text: str):
    start = 0
    brace_depth = 0
    in_quote = False
    for index, char in enumerate(text):
        if char == '"' and brace_depth == 0:
            in_quote = not in_quote
        elif not in_quote and char == "{":
            brace_depth += 1
        elif not in_quote and char == "}" and brace_depth:
            brace_depth -= 1
        elif not in_quote and brace_depth == 0 and char in ";\n":
            command = text[start:index].strip()
            if command:
                yield command
            start = index + 1
    tail = text[start:].strip()
    if tail:
        yield tail


def _parse_words(command: str):
    words = []
    token = []
    brace_depth = 0
    bracket_depth = 0
    in_quote = False
    index = 0
    while index < len(command):
        char = command[index]
        if char == '"' and brace_depth == 0 and bracket_depth == 0:
            in_quote = not in_quote
            index += 1
            continue
        if not in_quote:
            if char == "{":
                if brace_depth:
                    token.append(char)
                brace_depth += 1
                index += 1
                continue
            if char == "}":
                brace_depth -= 1
                if brace_depth:
                    token.append(char)
                index += 1
                continue
            if char == "[":
                bracket_depth += 1
                token.append(char)
                index += 1
                continue
            if char == "]" and bracket_depth:
                bracket_depth -= 1
                token.append(char)
                index += 1
                continue
            if char.isspace() and brace_depth == 0 and bracket_depth == 0:
                if token:
                    words.append("".join(token))
                    token = []
                index += 1
                continue
        token.append(char)
        index += 1
    if token:
        words.append("".join(token))
    return words


def _expand_words(design, words: list[str], variables: dict[str, list[str]]) -> list[str]:
    expanded: list[str] = []
    for word in words:
        values = _eval_word(design, word, variables)
        expanded.extend(values)
    return expanded


def _eval_word(design, word: str, variables: dict[str, list[str]]) -> list[str]:
    if word.startswith("[") and word.endswith("]"):
        return _eval_subcommand(design, word[1:-1].strip(), variables)
    if word.startswith("$") and re.fullmatch(r"\$[A-Za-z_][A-Za-z0-9_]*", word):
        return variables.get(word[1:], [""])
    return [_replace_variables(word, variables)]


def _eval_subcommand(design, command: str, variables: dict[str, list[str]]) -> list[str]:
    words = _expand_words(design, _parse_words(command), variables)
    if not words:
        return []
    name, args = words[0], words[1:]
    if name == "expr":
        return [_eval_expr(" ".join(args), variables)]
    opts, positional = _options(args)
    if name in {"get_ports", "get_port"}:
        return [str(item) for item in sta.get_ports(design, positional or None)]
    if name in {"get_pins", "get_pin"}:
        return [str(item) for item in sta.get_pins(design, positional or None)]
    if name == "all_inputs":
        return [str(item) for item in sta.all_inputs(design, no_clocks="-no_clocks" in opts)]
    if name == "all_outputs":
        return [str(item) for item in sta.all_outputs(design)]
    if name == "all_clocks":
        return [str(item) for item in sta.all_clocks(design)]
    raise NotImplementedError(f"SDC command substitution '[{command}]' is not supported")


def _replace_variables(text: str, variables: dict[str, list[str]]) -> str:
    def repl(match):
        return " ".join(variables.get(match.group(1), [""]))

    return re.sub(r"\$([A-Za-z_][A-Za-z0-9_]*)", repl, text)


def _eval_expr(expr: str, variables: dict[str, list[str]]) -> str:
    expr = _replace_variables(expr, variables)
    if not re.fullmatch(r"[0-9eE+\-*/(). \t]+", expr):
        raise ValueError(f"unsupported SDC expr: {expr}")
    return str(eval(expr, {"__builtins__": {}}, {}))
