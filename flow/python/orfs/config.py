# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import subprocess
from fnmatch import fnmatch
from shutil import which
from dataclasses import dataclass
from pathlib import Path


_ASSIGN_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*([:+?]?=)\s*(.*)$")


def _strip_comment(line: str) -> str:
    out = []
    escaped = False
    for char in line:
        if escaped:
            out.append(char)
            escaped = False
            continue
        if char == "\\":
            out.append(char)
            escaped = True
            continue
        if char == "#":
            break
        out.append(char)
    return "".join(out).strip()


def _logical_lines(path: Path):
    pending = ""
    for raw in path.read_text().splitlines():
        line = _strip_comment(raw)
        if not line:
            if pending:
                yield pending
                pending = ""
            continue
        if line.endswith("\\"):
            pending += line[:-1].rstrip() + " "
            continue
        yield pending + line
        pending = ""
    if pending:
        yield pending


@dataclass
class FlowConfig:
    flow_home: Path
    repo_root: Path
    design_config: Path
    values: dict[str, str]

    def get(self, key: str, default: str = "") -> str:
        value = self.values.get(key, default)
        return self.expand(value)

    def words(self, key: str) -> list[str]:
        value = self.get(key)
        return shlex.split(value) if value else []

    def path(self, key: str) -> Path:
        value = self.get(key)
        return Path(value)

    def export_env(self) -> dict[str, str]:
        env = os.environ.copy()
        for key, value in self.values.items():
            env[key] = self.expand(value)
        python_root = str(self.flow_home / "python")
        current_pythonpath = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            python_root if not current_pythonpath else f"{python_root}{os.pathsep}{current_pythonpath}"
        )
        return env

    def expand(self, text: str) -> str:
        return _expand(text, self.values)


def load_flow_config(design_config: str | Path, overrides: dict[str, str] | None = None) -> FlowConfig:
    flow_home = Path(__file__).resolve().parents[2]
    repo_root = flow_home.parent
    design_config = Path(design_config)
    if not design_config.is_absolute():
        design_config = (flow_home / design_config).resolve()
    values: dict[str, str] = dict(os.environ)
    values.setdefault("FLOW_HOME", str(flow_home))
    values.setdefault("DESIGN_CONFIG", str(design_config))
    values.setdefault("DESIGN_HOME", "$(FLOW_HOME)/designs")
    values.setdefault("PLATFORM_HOME", "$(FLOW_HOME)/platforms")
    values.setdefault("UTILS_DIR", "$(FLOW_HOME)/util")
    values.setdefault("SCRIPTS_DIR", "$(FLOW_HOME)/scripts")
    values.setdefault("TEST_DIR", "$(FLOW_HOME)/test")
    values.setdefault("FLOW_VARIANT", "base")
    values.setdefault("WORK_HOME", ".")
    values.setdefault("PYTHON_EXE", "python3")

    parser = _ConfigParser(values, flow_home)
    parser.parse_file(design_config)
    values.setdefault("DESIGN_NICKNAME", values.get("DESIGN_NAME", ""))
    platform = _expand(values.get("PLATFORM", ""), values)
    platform_home = Path(_expand(values["PLATFORM_HOME"], values))
    platform_dir = values.get("PLATFORM_DIR", "")
    if platform_dir:
        values["PLATFORM_DIR"] = _expand(platform_dir, values)
    else:
        candidate = platform_home / platform
        values["PLATFORM_DIR"] = str(candidate if candidate.exists() else Path("platforms") / platform)
    parser.parse_file(Path(_expand(values["PLATFORM_DIR"], values)) / "config.mk", optional=True)
    _load_defaults(flow_home / "scripts" / "variables.json", values)
    if overrides:
        values.update(overrides)

    values.setdefault("DESIGN_DIR", str(design_config.parent))
    values.setdefault("DESIGN_NICKNAME", values.get("DESIGN_NAME", ""))
    values["LOG_DIR"] = "$(WORK_HOME)/logs/$(PLATFORM)/$(DESIGN_NICKNAME)/$(FLOW_VARIANT)"
    values["OBJECTS_DIR"] = "$(WORK_HOME)/objects/$(PLATFORM)/$(DESIGN_NICKNAME)/$(FLOW_VARIANT)"
    values["REPORTS_DIR"] = "$(WORK_HOME)/reports/$(PLATFORM)/$(DESIGN_NICKNAME)/$(FLOW_VARIANT)"
    values["RESULTS_DIR"] = "$(WORK_HOME)/results/$(PLATFORM)/$(DESIGN_NICKNAME)/$(FLOW_VARIANT)"
    _set_block_derived_values(values)
    _set_derived_defaults(values)
    values.setdefault(
        "OPENROAD_EXE",
        _default_exe(
            flow_home,
            "openroad",
            [
                "../tools/install/OpenROAD/bin/openroad",
            ],
        ),
    )
    values.setdefault("NUM_CORES", str(os.cpu_count() or 1))
    values.setdefault("OR_ARGS", "")
    values.setdefault("OPENROAD_ARGS", "-no_init -threads $(NUM_CORES) $(OR_ARGS)")
    values.setdefault("YOSYS_EXE", _default_exe(flow_home, "yosys", ["../tools/install/yosys/bin/yosys"]))
    values.setdefault("YOSYS_FLAGS", "-v 3")
    values.setdefault("ORFS_YOSYS_MODE", "subprocess")
    values.setdefault("ORFS_YOSYS_DIRECT_MODE", "auto")
    values.setdefault("ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH", "")
    values.setdefault("ORFS_SCRIPT_MODE", "auto")
    values.setdefault("ORFS_WRITE_NET_RC_MODE", "auto")
    values.setdefault("SYNTH_SCRIPT", "$(SCRIPTS_DIR)/synth.tcl")
    values.setdefault("SDC_FILE_CLOCK_PERIOD", "$(RESULTS_DIR)/clock_period.txt")
    values.setdefault("ORFS_SDC_MODE", "auto")
    values.setdefault("RULES_JSON", "$(DESIGN_DIR)/rules-$(FLOW_VARIANT).json")
    return FlowConfig(flow_home, repo_root, design_config, values)


def _append_words(values: dict[str, str], key: str, words: list[str]) -> None:
    if not words:
        return
    existing = values.get(key, "").strip()
    appended = " ".join(words)
    values[key] = f"{existing} {appended}".strip() if existing else appended


def _set_block_derived_values(values: dict[str, str]) -> None:
    blocks = shlex.split(_expand(values.get("BLOCKS", ""), values))
    if not blocks:
        return
    work_home = values.get("WORK_HOME", ".")
    platform = values.get("PLATFORM", "")
    nickname = values.get("DESIGN_NICKNAME", values.get("DESIGN_NAME", ""))
    variant = values.get("FLOW_VARIANT", "base")
    block_root = f"{work_home}/results/{platform}/{nickname}"

    block_lefs = [f"{block_root}_{block}/{variant}/{block}.lef" for block in blocks]
    block_typ_libs = [f"{block_root}_{block}/{variant}/{block}_typ.lib" for block in blocks]
    block_fast_libs = [f"{block_root}_{block}/{variant}/{block}_fast.lib" for block in blocks]
    block_slow_libs = [f"{block_root}_{block}/{variant}/{block}_slow.lib" for block in blocks]
    block_gds = [f"{block_root}_{block}/{variant}/6_final.gds" for block in blocks]
    block_cdl = [f"{block_root}_{block}/{variant}/6_final.cdl" for block in blocks]
    block_logs = [f"{work_home}/logs/{platform}/{nickname}_{block}/{variant}/" for block in blocks]

    values["BLOCK_LEFS"] = " ".join(block_lefs)
    values["BLOCK_TYP_LIBS"] = " ".join(block_typ_libs)
    values["BLOCK_FAST_LIBS"] = " ".join(block_fast_libs)
    values["BLOCK_SLOW_LIBS"] = " ".join(block_slow_libs)
    values["BLOCK_GDS"] = " ".join(block_gds)
    values["BLOCK_CDL"] = " ".join(block_cdl)
    values["BLOCK_LOG_FOLDERS"] = " ".join(block_logs)

    _append_words(values, "ADDITIONAL_LEFS", block_lefs)
    _append_words(values, "ADDITIONAL_LIBS", block_typ_libs)
    _append_words(values, "ADDITIONAL_TYP_LIBS", block_typ_libs)
    _append_words(values, "ADDITIONAL_FAST_LIBS", block_fast_libs)
    _append_words(values, "ADDITIONAL_SLOW_LIBS", block_slow_libs)
    _append_words(values, "ADDITIONAL_GDS", block_gds)
    if values.get("CDL_FILES", "").strip():
        _append_words(values, "CDL_FILES", block_cdl)

    # Makefile's BLOCKS flow presents each hardened child as a macro to the
    # parent.  The Python runner mirrors that explicitly so duplicate RTL
    # module definitions do not get synthesized into standard cells.
    _append_words(values, "SYNTH_BLACKBOXES", blocks)


def _set_derived_defaults(values: dict[str, str]) -> None:
    def set_if_empty(key: str, value: str) -> None:
        if not values.get(key, "").strip():
            values[key] = value

    stream_system = _expand(values.get("STREAM_SYSTEM", "GDS"), values).upper()
    stream_ext = "gds" if "GDS" in stream_system else "oas"
    set_if_empty("STREAM_SYSTEM", "GDS")
    set_if_empty("STREAM_SYSTEM_EXT", stream_ext)
    if stream_ext == "gds":
        set_if_empty("GDSOAS_FILES", "$(GDS_FILES)")
        set_if_empty("ADDITIONAL_GDSOAS", "$(ADDITIONAL_GDS)")
        set_if_empty("SEAL_GDSOAS", "$(SEAL_GDS)")
    else:
        set_if_empty("GDSOAS_FILES", "$(OAS_FILES)")
        set_if_empty("ADDITIONAL_GDSOAS", "$(ADDITIONAL_OAS)")
        set_if_empty("SEAL_GDSOAS", "$(SEAL_OAS)")
    set_if_empty("WRAPPED_GDSOAS", _wrapped_gdsoas_expr(values, stream_ext))
    set_if_empty("GDS_FINAL_FILE", "$(RESULTS_DIR)/6_final.$(STREAM_SYSTEM_EXT)")
    set_if_empty("GDS_MERGED_FILE", "$(RESULTS_DIR)/6_1_merged.$(STREAM_SYSTEM_EXT)")
    set_if_empty("WRAP_CFG", "$(PLATFORM_DIR)/wrapper.cfg")
    set_if_empty("RUN_LOG_NAME_STEM", "run")
    set_if_empty("RUN_YOSYS_ARGS", "-c $(SCRIPTS_DIR)/yosys_keep.tcl")


def _wrapped_gdsoas_expr(values: dict[str, str], stream_ext: str) -> str:
    wrap_lefs = shlex.split(_expand(values.get("WRAP_LEFS", ""), values))
    if not wrap_lefs:
        return ""
    objects_dir = values.get("OBJECTS_DIR", "$(WORK_HOME)/objects/$(PLATFORM)/$(DESIGN_NICKNAME)/$(FLOW_VARIANT)")
    names = []
    for lef in wrap_lefs:
        name = Path(lef).name
        if name.endswith(".lef"):
            name = name[:-4]
        names.append(f"{objects_dir}/{name}_mod.{stream_ext}")
    return " ".join(names)


class _ConfigParser:
    def __init__(self, values: dict[str, str], flow_home: Path):
        self.values = values
        self.flow_home = flow_home
        self.condition_stack: list[dict[str, bool]] = []

    def parse_file(self, path: Path, optional: bool = False) -> None:
        path = path.resolve()
        if not path.exists():
            if optional:
                return
            raise FileNotFoundError(path)
        initial_condition_depth = len(self.condition_stack)
        for line in _logical_lines(path):
            if self._handle_conditional(line):
                continue
            if not self._is_active():
                continue
            if line.startswith("include "):
                include_expr = _expand(line.split(None, 1)[1], self.values)
                for include in shlex.split(include_expr):
                    self.parse_file(self._resolve_include(path, include), optional=False)
                continue
            match = _ASSIGN_RE.match(line)
            if not match:
                continue
            key, op, value = match.groups()
            value = value.strip()
            if op == "?=" and key in self.values:
                continue
            if op == "+=":
                self.values[key] = (self.values.get(key, "") + " " + value).strip()
            else:
                self.values[key] = value
        if len(self.condition_stack) != initial_condition_depth:
            raise ValueError(f"{path}: unterminated conditional block")

    def _handle_conditional(self, line: str) -> bool:
        if line.startswith("ifeq "):
            self._push_condition(_eval_condition(line[5:], self.values, equal=True))
            return True
        if line.startswith("ifneq "):
            self._push_condition(_eval_condition(line[6:], self.values, equal=False))
            return True
        if line.startswith("else ifeq "):
            self._else_condition(_eval_condition(line[10:], self.values, equal=True))
            return True
        if line.startswith("else ifneq "):
            self._else_condition(_eval_condition(line[11:], self.values, equal=False))
            return True
        if line == "else":
            self._else()
            return True
        if line == "endif":
            if not self.condition_stack:
                raise ValueError("endif without matching ifeq/ifneq")
            self.condition_stack.pop()
            return True
        return False

    def _push_condition(self, condition: bool) -> None:
        parent_active = self._is_active()
        self.condition_stack.append(
            {
                "parent_active": parent_active,
                "active": parent_active and condition,
                "branch_taken": condition,
            }
        )

    def _else_condition(self, condition: bool) -> None:
        if not self.condition_stack:
            raise ValueError("else ifeq/ifneq without matching ifeq/ifneq")
        frame = self.condition_stack[-1]
        active = frame["parent_active"] and not frame["branch_taken"] and condition
        frame["active"] = active
        frame["branch_taken"] = frame["branch_taken"] or condition

    def _else(self) -> None:
        if not self.condition_stack:
            raise ValueError("else without matching ifeq/ifneq")
        frame = self.condition_stack[-1]
        frame["active"] = frame["parent_active"] and not frame["branch_taken"]
        frame["branch_taken"] = True

    def _is_active(self) -> bool:
        return all(frame["active"] for frame in self.condition_stack)

    def _resolve_include(self, current_file: Path, include: str) -> Path:
        include_path = Path(include)
        if include_path.is_absolute():
            return include_path
        local = current_file.parent / include_path
        if local.exists():
            return local
        return self.flow_home / include_path


def _load_defaults(path: Path, values: dict[str, str]) -> None:
    data = json.loads(path.read_text())
    for key, meta in data.items():
        if key not in values and meta.get("default") is not None:
            values[key] = str(meta["default"])


def _default_exe(flow_home: Path, path_name: str, repo_candidates: list[str]) -> str:
    for candidate in repo_candidates:
        path = (flow_home / candidate).resolve()
        if path.exists():
            return str(path)
    found = which(path_name)
    if found:
        return found
    return str((flow_home / repo_candidates[0]).resolve())


def _expand(text: str, values: dict[str, str]) -> str:
    result = text
    for _ in range(40):
        expanded = _expand_once(result, values)
        if expanded == result:
            return expanded
        result = expanded
    return result


def _expand_once(text: str, values: dict[str, str]) -> str:
    out = []
    index = 0
    while index < len(text):
        if text[index] == "$" and index + 1 < len(text) and text[index + 1] in "({":
            close = ")" if text[index + 1] == "(" else "}"
            end = _find_matching(text, index + 2, close)
            if end != -1:
                expr = text[index + 2:end]
                out.append(_eval_expr(expr.strip(), values))
                index = end + 1
                continue
        out.append(text[index])
        index += 1
    return "".join(out)


def _find_matching(text: str, start: int, close: str) -> int:
    depth = 0
    open_char = "(" if close == ")" else "{"
    quote = ""
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = ""
            continue
        if char in {"'", '"'}:
            quote = char
            continue
        if char == "$" and index + 1 < len(text) and text[index + 1] == open_char:
            depth += 1
        elif char == close:
            if depth == 0:
                return index
            depth -= 1
    return -1


def _eval_expr(expr: str, values: dict[str, str]) -> str:
    if " " not in expr:
        return values.get(_expand(expr, values), "")
    func, arg = expr.split(None, 1)
    if func == "origin":
        key = arg.strip()
        return "environment" if key in values else "undefined"
    if func == "if":
        args = _split_make_args(arg)
        condition = _expand(args[0], values).strip() if args else ""
        if condition:
            return _expand(args[1], values) if len(args) > 1 else ""
        return _expand(args[2], values) if len(args) > 2 else ""
    if func == "foreach":
        args = _split_make_args(arg)
        if len(args) < 3:
            return ""
        var, words, body = args[0].strip(), _expand(args[1], values).split(), args[2]
        old = values.get(var)
        out = []
        for word in words:
            values[var] = word
            out.append(_expand(body, values))
        if old is None:
            values.pop(var, None)
        else:
            values[var] = old
        return " ".join(item for item in out if item)

    arg = _expand(arg, values)
    if func == "wildcard":
        return " ".join(glob.glob(arg))
    if func == "sort":
        return " ".join(sorted(dict.fromkeys(arg.split())))
    if func == "abspath":
        return " ".join(str(Path(word).resolve()) for word in arg.split())
    if func == "realpath":
        return " ".join(str(Path(word).resolve()) for word in arg.split() if Path(word).exists())
    if func == "dir":
        return " ".join(str(Path(word).parent) + "/" for word in arg.split())
    if func == "notdir":
        return " ".join(Path(word).name for word in arg.split())
    if func == "strip":
        return " ".join(arg.split())
    if func == "word":
        args = _split_make_args(arg)
        if len(args) < 2:
            return ""
        index = int(args[0]) - 1
        words = args[1].split()
        return words[index] if 0 <= index < len(words) else ""
    if func == "wordlist":
        args = _split_make_args(arg)
        if len(args) < 3:
            return ""
        start = max(int(args[0]) - 1, 0)
        end = int(args[1])
        return " ".join(args[2].split()[start:end])
    if func == "words":
        return str(len(arg.split()))
    if func == "subst":
        args = _split_make_args(arg)
        if len(args) < 3:
            return ""
        return args[2].replace(args[0], args[1])
    if func == "patsubst":
        args = _split_make_args(arg)
        if len(args) < 3:
            return ""
        return " ".join(_patsubst_word(args[0], args[1], word) for word in args[2].split())
    if func == "filter":
        args = _split_make_args(arg)
        if len(args) < 2:
            return ""
        patterns = args[0].split()
        return " ".join(word for word in args[1].split() if any(_make_pattern_match(pattern, word) for pattern in patterns))
    if func == "addsuffix":
        args = _split_make_args(arg)
        if len(args) < 2:
            return ""
        return " ".join(word + args[0] for word in args[1].split())
    if func == "shell":
        return _run_make_shell(arg)
    return values.get(expr, "")


def _run_make_shell(command: str) -> str:
    # Preserve GNU Make $(shell ...) compatibility while keeping subprocess
    # invocation explicit and auditable.
    shell = which("sh") or "sh"
    return subprocess.check_output([shell, "-c", command.replace("$$", "$")], text=True).strip()


def _eval_condition(expr: str, values: dict[str, str], *, equal: bool) -> bool:
    left, right = _split_condition_args(expr)
    result = _strip_condition_quote(_expand(left, values)) == _strip_condition_quote(_expand(right, values))
    return result if equal else not result


def _split_condition_args(expr: str) -> tuple[str, str]:
    expr = expr.strip()
    if expr.startswith("(") and expr.endswith(")"):
        args = _split_make_args(expr[1:-1])
        if len(args) >= 2:
            return args[0], args[1]
    parts = shlex.split(expr, posix=True)
    if len(parts) < 2:
        return expr, ""
    return parts[0], parts[1]


def _strip_condition_quote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _split_make_args(text: str) -> list[str]:
    args = []
    current = []
    paren_depth = 0
    brace_depth = 0
    index = 0
    while index < len(text):
        char = text[index]
        if char == "$" and index + 1 < len(text) and text[index + 1] in "({":
            if text[index + 1] == "(":
                paren_depth += 1
            else:
                brace_depth += 1
            current.append(char)
            current.append(text[index + 1])
            index += 2
            continue
        if char == ")" and paren_depth:
            paren_depth -= 1
        elif char == "}" and brace_depth:
            brace_depth -= 1
        elif char == "," and paren_depth == 0 and brace_depth == 0:
            args.append("".join(current).strip())
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    args.append("".join(current).strip())
    return args


def _make_pattern_match(pattern: str, word: str) -> bool:
    return fnmatch(word, pattern.replace("%", "*"))


def _patsubst_word(pattern: str, replacement: str, word: str) -> str:
    if "%" not in pattern:
        return replacement if word == pattern else word
    prefix, suffix = pattern.split("%", 1)
    if not word.startswith(prefix) or not word.endswith(suffix):
        return word
    stem_end = len(word) - len(suffix) if suffix else len(word)
    stem = word[len(prefix):stem_end]
    return replacement.replace("%", stem)
