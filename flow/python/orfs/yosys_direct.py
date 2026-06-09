# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import os
import re
import shutil
import subprocess
import importlib.util
import inspect
from pathlib import Path

from .yosys.direct_common import YosysDirectUnavailable
from .yosys.direct_policy import (
    DIRECT_STAGE_BY_SCRIPT,
    direct_python_hook_for_script,
    direct_stage_for_script,
    direct_unavailable_reason,
)
from .yosys.direct_runtime import (
    DirectYosysRuntime,
    _id_string,
    _rtlil_id,
    _token,
    env,
    env_bool,
    env_exists,
    pairs,
    path_env,
    words,
)
from .yosys.direct_synth import SynthOptions


def run_stage(stage: str, ys, design, log_path: Path) -> None:
    runner = DirectYosys(ys, design, log_path)
    if stage == "yosys_load":
        runner.run_yosys_load()
        return
    if stage == "yosys_keep":
        runner.run_yosys_keep()
        return
    if stage == "util":
        runner.run_util()
        return
    if stage == "synth_preamble":
        runner.run_synth_preamble()
        return
    if stage == "asap7_cva6_canonicalize":
        runner.run_asap7_cva6_canonicalize()
        return
    if stage == "synth_stdcells":
        runner.run_synth_stdcells()
        return
    if stage == "synth_wrap_operators":
        runner.run_synth_wrap_operators()
        return
    if stage == "canonicalize":
        runner.run_canonicalize()
        return
    if stage == "synth":
        runner.run_synth()
        return
    raise YosysDirectUnavailable(f"unknown direct pyosys stage {stage}")


class DirectYosys(DirectYosysRuntime):
    def run_util(self) -> None:
        self._ensure_supported("util")
        self._log_direct_note("util.tcl helper procs are internalized by direct pyosys runtime helpers")

    def run_synth_preamble(self) -> None:
        self._ensure_supported("synth_preamble")
        self._log_direct_note("synth_preamble.tcl helper setup is internalized by direct pyosys")
        self._abc_args(self._lib_args(), self._dont_use_args())

    def run_yosys_load(self) -> None:
        self._ensure_supported("yosys_load")
        self._read_stdcells()
        self.run("read_verilog", path_env("RESULTS_DIR") / "1_synth.v")

    def run_yosys_keep(self) -> None:
        self._ensure_supported("yosys_keep")
        self.run_yosys_load()
        self.run_raw(["tee", "-o", str(path_env("REPORTS_DIR") / "keep.txt"), "ls", "A:keep_hierarchy=1"])

    def run_canonicalize(self) -> None:
        self._ensure_supported("canonicalize")
        self._read_design_sources()
        self.run("hierarchy", "-check", "-top", env("DESIGN_NAME"))
        self._run_canonicalize_hook()
        self.run("opt_clean", "-purge")
        if env_bool("SYNTH_REPEATABLE_BUILD"):
            self.run("setattr", "-unset", "src", "*")
            self.run("setattr", "-mod", "-unset", "src", "*")
        self.run("write_rtlil", path_env("RESULTS_DIR") / "1_1_yosys_canonicalize.rtlil")

    def run_asap7_cva6_canonicalize(self) -> None:
        self._ensure_supported("asap7_cva6_canonicalize")
        self.run("delete", "cva6/o:rvfi_probes_o*")

    def run_synth_stdcells(self) -> None:
        self._ensure_supported("synth_stdcells")
        self._read_stdcells()

    def run_synth_wrap_operators(self) -> None:
        self._ensure_supported("synth_wrap_operators")
        self._wrap_operators()

    def _run_canonicalize_hook(self) -> None:
        py_hook = None
        if env_exists("SYNTH_CANONICALIZE_PY"):
            py_hook = direct_python_hook_for_script(env("SYNTH_CANONICALIZE_PY"))
            if py_hook is None:
                raise YosysDirectUnavailable(
                    f"SYNTH_CANONICALIZE_PY={env('SYNTH_CANONICALIZE_PY')} does not define run_pyosys(runner)"
                )
        elif env_exists("SYNTH_CANONICALIZE_TCL"):
            py_hook = direct_python_hook_for_script(env("SYNTH_CANONICALIZE_TCL"))

        if py_hook is not None:
            self._run_python_pyosys_hook(py_hook)
            return

        if not env_exists("SYNTH_CANONICALIZE_TCL"):
            return
        stage = direct_stage_for_script(env("SYNTH_CANONICALIZE_TCL"))
        if stage == "asap7_cva6_canonicalize":
            self.run_asap7_cva6_canonicalize()
            return
        raise YosysDirectUnavailable(
            f"unsupported direct pyosys canonicalize hook: {env('SYNTH_CANONICALIZE_TCL')}"
        )

    def _run_python_pyosys_hook(self, path: Path) -> None:
        spec = importlib.util.spec_from_file_location(f"_orfs_pyosys_hook_{path.stem}", path)
        if spec is None or spec.loader is None:
            raise YosysDirectUnavailable(f"unable to import direct pyosys hook {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        hook = getattr(module, "run_pyosys", None)
        if hook is None:
            raise YosysDirectUnavailable(f"direct pyosys hook {path} must define run_pyosys(runner)")
        if not callable(hook):
            raise YosysDirectUnavailable(f"direct pyosys hook {path} run_pyosys must be callable")
        if inspect.iscoroutinefunction(hook):
            raise YosysDirectUnavailable(f"direct pyosys hook {path} run_pyosys must be a synchronous function")
        self._log_direct_note(f"running direct pyosys hook {path}")
        hook(self)

    def run_synth(self) -> None:
        self._ensure_supported("synth")
        checkpoint = Path(env("SYNTH_CHECKPOINT")) if env_exists("SYNTH_CHECKPOINT") else path_env("RESULTS_DIR") / "1_1_yosys_canonicalize.rtlil"
        self._read_checkpoint(checkpoint)
        if env_exists("SYNTH_BLACKBOXES"):
            for module in words("SYNTH_BLACKBOXES"):
                self.try_run("blackbox", module)
        self.run("hierarchy", "-check", "-top", env("DESIGN_NAME"))
        if env_bool("SYNTH_GUT"):
            self.run("delete", f"{env('DESIGN_NAME')}/c:*")

        if env_exists("SYNTH_KEEP_MODULES"):
            for module in words("SYNTH_KEEP_MODULES"):
                self.run("select", module, f"{module}\\$*")
                self.run("setattr", "-mod", "-set", "keep_hierarchy", "1")
                self.run("select", "-clear")

        separator = env("SYNTH_HIER_SEPARATOR")
        if separator:
            self.run("scratchpad", "-set", "flatten.separator", separator)

        synth_full_args = words("SYNTH_ARGS")
        if env_exists("SYNTH_OPERATIONS_ARGS"):
            synth_full_args.extend(words("SYNTH_OPERATIONS_ARGS"))
        else:
            synth_full_args.extend(["-extra-map", str(path_env("FLOW_HOME") / "platforms" / "common" / "lcu_kogge_stone.v")])
        if env_exists("SYNTH_OPT_HIER"):
            synth_full_args.append("-hieropt")

        if env_exists("SYNTH_CHECKPOINT") and env_bool("SYNTH_SKIP_KEEP"):
            self._run_synth_range("", "fine", flatten=True, extra_args=synth_full_args)
        elif env_exists("SYNTH_CHECKPOINT"):
            self._run_synth_range("coarse", "fine", flatten=True, extra_args=synth_full_args)
        elif env_bool("SYNTH_HIERARCHICAL"):
            self._run_synth_range("", "fine", extra_args=[])
            if env_exists("SYNTH_MINIMUM_KEEP_SIZE"):
                self._convert_liberty_areas()
                self.run("keep_hierarchy", "-min_cost", env("SYNTH_MINIMUM_KEEP_SIZE"))
            else:
                self.run("keep_hierarchy")
            self._run_synth_range("coarse", "fine", flatten=True, extra_args=synth_full_args)
        else:
            self._run_synth_range("", "fine", flatten=True, extra_args=synth_full_args)
        self._dump_trace("post_initial_synth")

        if env_bool("SYNTH_MOCK_LARGE_MEMORIES"):
            self._mock_large_memories()

        self.run("json", "-o", path_env("RESULTS_DIR") / "mem.json")
        subprocess.run(
            [
                env("PYTHON_EXE") or "python3",
                str(path_env("SCRIPTS_DIR") / "mem_dump.py"),
                "--max-bits",
                env("SYNTH_MEMORY_MAX_BITS"),
                str(path_env("RESULTS_DIR") / "mem.json"),
            ],
            check=True,
        )

        if env_exists("SYNTH_RETIME_MODULES"):
            self.run("select", *words("SYNTH_RETIME_MODULES"))
            self.run("opt", "-fast", "-full")
            self.run("memory_map")
            self.run("opt", "-full")
            self.run(*self._techmap_cmd(label="retime_techmap"))
            self.run("abc", "-dff", "-script", path_env("SCRIPTS_DIR") / "abc_retime.script")
            self.run("select", "-clear")

        wrapped_operators = env_bool("SYNTH_WRAPPED_OPERATORS") or env_bool("SWAP_ARITH_OPERATORS")
        if wrapped_operators:
            self._wrap_operators()
        else:
            self._log_cell_type_order("before second fine-stage replay")
            self._run_synth_range(
                "fine",
                "",
                top=env("DESIGN_NAME"),
                noabc=True,
                extra_args=synth_full_args,
                diagnostic_label="second_fine_replay",
            )
            self._log_cell_type_order("after second fine-stage replay")
        self._dump_trace("post_second_fine")
        self.run("chformal", "-remove")
        self.run("delete", "t:$print")
        # Tcl uses `renames -wire` because `yosys -import` avoids Tcl's builtin
        # `rename` command.  In direct pyosys this is the native Yosys pass.
        self.run("rename", "-wire")
        self.run("opt", "-purge")
        self._dump_trace("post_rename_opt")

        if env_exists("ADDER_MAP_FILE") and (not wrapped_operators or not self._design_has_extracted_operators()):
            self.run("extract_fa")
            self.run(*self._techmap_cmd(label="adder_map_file"), "-map", env("ADDER_MAP_FILE"))
            self.run(*self._techmap_cmd(label="adder_techmap"))
            self.run("opt", "-fast", "-purge")
        self._dump_trace("post_adder_map")

        if env_exists("LATCH_MAP_FILE"):
            self.run(*self._techmap_cmd(label="latch_map"), "-map", env("LATCH_MAP_FILE"))
        self._dump_trace("post_latch_map")

        lib_args = self._lib_args()
        dont_use_args = self._dont_use_args()
        if env_exists("DFF_LIB_FILE"):
            self.run("dfflibmap", "-liberty", env("DFF_LIB_FILE"), *dont_use_args)
        elif env_exists("DFF_MAP_FILE"):
            legalize_args = self._dfflegalize_args(path_env("DFF_MAP_FILE"))
            self.run("dfflegalize", *legalize_args)
            self.run(*self._techmap_cmd(label="dff_map"), "-map", env("DFF_MAP_FILE"))
        else:
            self.run("dfflibmap", *lib_args, *dont_use_args)

        self.run("opt")
        self._dump_trace("post_dff_map")
        self.run("setundef", "-zero")
        self._dump_debug_design("preabc")
        abc_args = self._abc_args(lib_args, dont_use_args)
        if wrapped_operators:
            self.run("scratchpad", "-set", "abc9.script", str(path_env("SCRIPTS_DIR") / "abc_speed_gia_only.script"))
            self.run("abc_new", *abc_args[2:])
            self.run("delete", "t:$specify*")
        else:
            self.run("abc", *abc_args)
        self._dump_debug_design("postabc")
        self.run("splitnets")
        self.run("opt_clean", "-purge")
        self.run("hilomap", "-singleton", "-hicell", *words("TIEHI_CELL_AND_PORT"), "-locell", *words("TIELO_CELL_AND_PORT"))
        if env_bool("SYNTH_INSBUF"):
            self.run("insbuf", "-buf", *words("MIN_BUF_CELL_AND_PORTS"))

        self.run_raw(["tee", "-o", str(path_env("REPORTS_DIR") / "synth_check.txt"), "check"])
        self.run_raw(["tee", "-o", str(path_env("REPORTS_DIR") / "synth_stat.txt"), "stat", "-hierarchy", *lib_args])
        if wrapped_operators:
            self.run("check", "-assert")
        else:
            self.run("check", "-assert", "-mapped")
        self.run("write_verilog", "-nohex", "-nodec", path_env("RESULTS_DIR") / "1_2_yosys.v")
        shutil.copy2(path_env("SDC_FILE"), path_env("RESULTS_DIR") / "1_synth.sdc")

    def _ensure_supported(self, stage: str) -> None:
        reason = _direct_unavailable_reason_from_env(stage)
        if reason:
            raise YosysDirectUnavailable(reason)

    def _read_checkpoint(self, file: Path) -> None:
        if file.suffix == ".json":
            self.run("read_json", file)
        else:
            self.run("read_rtlil", file)

    def _run_synth_range(
        self,
        run_from: str,
        run_to: str,
        *,
        flatten: bool = False,
        top: str = "",
        noabc: bool = False,
        extra_args: list[str],
        diagnostic_label: str = "",
    ) -> None:
        if _synth_strategy() == "native":
            self._run_native_synth_range(
                run_from,
                run_to,
                flatten=flatten,
                top=top,
                noabc=noabc,
                extra_args=extra_args,
                diagnostic_label=diagnostic_label,
            )
            return

        opts = SynthOptions.from_args(extra_args)
        if flatten:
            opts.flatten = True
        if top:
            opts.top = top
        if noabc:
            opts.noabc = True

        labels = ["begin", "coarse", "fine", "check"]
        from_index = labels.index(run_from or "begin")
        to_index = len(labels) if not run_to else labels.index(run_to)

        def enabled(label: str) -> bool:
            index = labels.index(label)
            return from_index <= index < to_index

        hieropt_flag = ["-hier"] if opts.hieropt else []
        self._log_direct_note(
            "expanded synth "
            f"-run {(run_from or '')}:{(run_to or '')} "
            f"flatten={int(opts.flatten)} top={opts.top or '<auto>'} noabc={int(opts.noabc)}"
        )

        if enabled("begin"):
            if opts.top:
                self.run("hierarchy", "-check", "-top", opts.top)
            elif opts.flatten or opts.autotop:
                self.run("hierarchy", "-check", "-auto-top")
            else:
                self.run("hierarchy", "-check")

        if enabled("coarse"):
            self.run("proc")
            if opts.flatten:
                self.run("flatten")
            self.run("opt_expr")
            self.run("opt_clean")
            self.run("check")
            self.run("opt", "-nodffe", "-nosdff")
            if not opts.nofsm:
                self.run("fsm", *opts.fsm_args)
            self.run("opt", *hieropt_flag)
            self.run("wreduce")
            self.run("peepopt")
            self.run("opt_clean")
            if opts.lut:
                self.run(
                    *self._techmap_cmd(relative_share=opts.relative_share, label=f"{diagnostic_label or 'synth'}_cmp2lut"),
                    "-map",
                    "+/cmp2lut.v",
                    "-map",
                    "+/cmp2lcu.v",
                    "-D",
                    f"LUT_WIDTH={opts.lut}",
                )
            if opts.booth:
                self.run("booth")
            if not opts.noalumacc:
                self.run("alumacc")
            if not opts.noshare:
                self.run("share")
            self.run("opt", *hieropt_flag)
            self.run("memory", "-nomap", *opts.memory_args)
            self.run("opt_clean")

        if enabled("fine"):
            if diagnostic_label:
                self._dump_trace(f"{diagnostic_label}_begin")
            self.run("opt", "-fast", "-full", *hieropt_flag)
            if diagnostic_label:
                self._dump_trace(f"{diagnostic_label}_after_opt_fast_full")
            self.run("memory_map")
            if diagnostic_label:
                self._dump_trace(f"{diagnostic_label}_after_memory_map")
            self.run("opt", "-full")
            if diagnostic_label:
                self._dump_trace(f"{diagnostic_label}_after_opt_full")
            if diagnostic_label:
                self._log_cell_type_order(f"{diagnostic_label}: before techmap")
            self._reload_before_techmap_if_requested(diagnostic_label or "synth_fine")
            if opts.extra_maps:
                techmap_args = [
                    *self._techmap_cmd(
                        relative_share=opts.relative_share,
                        label=f"{diagnostic_label or 'synth_fine'}_techmap",
                    ),
                    "-map",
                    "+/techmap.v",
                ]
                for file in opts.extra_maps:
                    techmap_args.extend(["-map", file])
                self.run(*techmap_args)
            else:
                self.run(
                    *self._techmap_cmd(
                        relative_share=opts.relative_share,
                        label=f"{diagnostic_label or 'synth_fine'}_techmap",
                    )
                )
            if diagnostic_label:
                self._log_cell_type_order(f"{diagnostic_label}: after techmap")
                self._dump_trace(f"{diagnostic_label}_after_techmap")
            if opts.noabc and opts.lut:
                self._reload_before_techmap_if_requested(f"{diagnostic_label or 'synth_fine'}_gate2lut")
                self.run(
                    *self._techmap_cmd(
                        relative_share=opts.relative_share,
                        label=f"{diagnostic_label or 'synth_fine'}_gate2lut",
                    ),
                    "-map",
                    "+/gate2lut.v",
                    "-D",
                    f"LUT_WIDTH={opts.lut}",
                )
                if diagnostic_label:
                    self._dump_trace(f"{diagnostic_label}_after_gate2lut")
                self.run("clean")
                self.run("opt_lut")
                if diagnostic_label:
                    self._dump_trace(f"{diagnostic_label}_after_opt_lut")
            elif opts.flowmap:
                self.run("flowmap", "-maxlut", str(opts.lut))
                if diagnostic_label:
                    self._dump_trace(f"{diagnostic_label}_after_flowmap")
            self.run("opt", "-fast", *hieropt_flag)
            if diagnostic_label:
                self._dump_trace(f"{diagnostic_label}_after_opt_fast")
            if not opts.noabc and not opts.flowmap:
                if opts.lut:
                    self.run(opts.abc, "-lut", str(opts.lut))
                else:
                    self.run(opts.abc)
                if diagnostic_label:
                    self._dump_trace(f"{diagnostic_label}_after_internal_abc")
                self.run("opt", "-fast")
                if diagnostic_label:
                    self._dump_trace(f"{diagnostic_label}_after_internal_abc_opt_fast")

        if enabled("check"):
            self.run("hierarchy", "-check")
            self.run("stat")
            self.run("check")
            if diagnostic_label:
                self._dump_trace(f"{diagnostic_label}_after_check")

    def _run_native_synth_range(
        self,
        run_from: str,
        run_to: str,
        *,
        flatten: bool,
        top: str,
        noabc: bool,
        extra_args: list[str],
        diagnostic_label: str,
    ) -> None:
        args = ["synth"]
        if top:
            args.extend(["-top", top])
        if flatten:
            args.append("-flatten")
        args.extend(["-run", f"{run_from or ''}:{run_to or ''}"])
        if noabc:
            args.append("-noabc")
        args.extend(extra_args)

        self._log_direct_note(
            "native synth "
            f"-run {(run_from or '')}:{(run_to or '')} "
            f"flatten={int(flatten)} top={top or '<auto>'} noabc={int(noabc)}"
        )
        if diagnostic_label:
            self._log_direct_note(
                f"{diagnostic_label} uses native Yosys synth; set "
                "ORFS_YOSYS_DIRECT_SYNTH_STRATEGY=expanded for per-pass RTLIL traces"
            )
        self.run(*args)

    def _reload_before_techmap_if_requested(self, label: str) -> None:
        if not env_bool("ORFS_YOSYS_DIRECT_RELOAD_BEFORE_TECHMAP"):
            return
        safe_label = re.sub(r"[^A-Za-z0-9_.-]+", "_", label or "techmap")
        checkpoint = path_env("OBJECTS_DIR") / f"yosys_direct_reload_{safe_label}.rtlil"
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        self._log_direct_note(f"reload fence before techmap: {checkpoint}")
        self.run("write_rtlil", checkpoint)
        self.run("design", "-reset")
        self.run("read_rtlil", checkpoint)

    def _techmap_cmd(self, *, relative_share: bool = False, label: str = "") -> list[str]:
        args = ["techmap"]
        if relative_share:
            args.append("-relativeshare")
        if self._use_stable_techmap_order(label):
            args.append("-stable_cell_order")
        return args

    def _use_stable_techmap_order(self, label: str) -> bool:
        if not env_bool("ORFS_YOSYS_DIRECT_STABLE_TECHMAP_ORDER"):
            return False
        scopes = [item.strip() for item in env("ORFS_YOSYS_DIRECT_STABLE_TECHMAP_SCOPE", "all").split(",")]
        scopes = [item for item in scopes if item]
        return "all" in scopes or label in scopes

    def _read_design_sources(self) -> None:
        self._read_stdcells()
        include_args = [f"-I{path}" for path in words("VERILOG_INCLUDE_DIRS")]
        frontend = env("SYNTH_HDL_FRONTEND")
        if frontend == "slang":
            self._read_slang(include_args)
        elif frontend == "":
            self._read_verilog(include_args)
        else:
            raise YosysDirectUnavailable(f"unsupported HDL frontend for direct pyosys: {frontend}")

    def _read_stdcells(self) -> None:
        libs = words("LIB_FILES")
        if not libs:
            raise YosysDirectUnavailable(
                "LIB_FILES is empty; direct pyosys standard-cell loading requires at least one Liberty file"
            )
        self.run("read_liberty", "-overwrite", "-setattr", "liberty_cell", "-lib", *libs)
        self.run(
            "read_liberty",
            "-overwrite",
            "-setattr",
            "liberty_cell",
            "-unit_delay",
            "-wb",
            "-ignore_miss_func",
            "-ignore_buses",
            *libs,
        )
        if env_exists("UNSET_ABC9_BOX_CELLS"):
            self.run("setattr", "-mod", "-unset", "abc9_box", *words("UNSET_ABC9_BOX_CELLS"))

    def _read_slang(self, include_args: list[str]) -> None:
        self.run("plugin", "-i", env("SLANG_PLUGIN_PATH"))
        slang_args = [
            "-D",
            "SYNTHESIS",
            "--keep-hierarchy",
            "--compat=vcs",
            "--ignore-assertions",
            "--top",
            env("DESIGN_NAME"),
            *include_args,
            *words("VERILOG_DEFINES"),
            *words("VERILOG_FILES"),
        ]
        if env_exists("CLKGATE_MAP_FILE"):
            slang_args.append(env("CLKGATE_MAP_FILE"))
        for key, value in pairs("VERILOG_TOP_PARAMS"):
            slang_args.extend(["-G", f"{key}={value}"])
        if env_exists("ADDITIONAL_LIBS"):
            for name in self._select_lines("select", "-list-mod", "=A:liberty_cell"):
                slang_args.extend(["--blackboxed-module", name])
        for name in words("SYNTH_BLACKBOXES"):
            slang_args.extend(["--blackboxed-module", name])
        slang_args.extend(words("SYNTH_SLANG_ARGS"))
        self.run("read_slang", *slang_args)
        self.run("setattr", "-unset", "init")

    def _read_verilog(self, include_args: list[str]) -> None:
        self.run("verilog_defaults", "-push")
        if env_exists("VERILOG_DEFINES"):
            self.run("verilog_defaults", "-add", *words("VERILOG_DEFINES"))
        for file in words("VERILOG_FILES"):
            self.run("read_verilog", "-defer", "-sv", *include_args, file)
        if env_exists("CLKGATE_MAP_FILE"):
            self.run("read_verilog", "-defer", env("CLKGATE_MAP_FILE"))
        self.run("verilog_defaults", "-pop")
        for key, value in pairs("VERILOG_TOP_PARAMS"):
            self.run("chparam", "-set", key, value, env("DESIGN_NAME"))
        if env_exists("SYNTH_BLACKBOXES"):
            self.run("hierarchy", "-check", "-top", env("DESIGN_NAME"))
            for name in words("SYNTH_BLACKBOXES"):
                self.run("blackbox", name)

    def _abc_args(self, lib_args: list[str], dont_use_args: list[str]) -> list[str]:
        script = path_env("SCRIPTS_DIR") / ("abc_area.script" if env_bool("ABC_AREA") else "abc_speed.script")
        constr_path = path_env("OBJECTS_DIR") / "abc.constr"
        constr_path.parent.mkdir(parents=True, exist_ok=True)
        constr_path.write_text(f"set_driving_cell {env('ABC_DRIVER_CELL')}\nset_load {env('ABC_LOAD_IN_FF')}\n")
        abc_args = ["-script", str(script), *lib_args, *dont_use_args, "-constr", str(constr_path)]
        clock_file = path_env("SDC_FILE_CLOCK_PERIOD")
        if clock_file.exists():
            clock_period = clock_file.read_text().strip()
            if clock_period:
                abc_args.extend(["-D", clock_period])
        if env_bool("ORFS_YOSYS_ABC_DEBUG"):
            abc_args.extend(["-nocleanup", "-showtmp"])
        return abc_args

    def _dump_debug_design(self, label: str) -> None:
        if not env_bool("ORFS_YOSYS_DEBUG_RTLIL_DUMPS") and not env_bool("ORFS_YOSYS_DEBUG_DUMPS"):
            return
        prefix = path_env("OBJECTS_DIR") / f"yosys_debug_{label}"
        prefix.parent.mkdir(parents=True, exist_ok=True)
        self.run("write_rtlil", f"{prefix}.rtlil")
        if env_bool("ORFS_YOSYS_DEBUG_DUMPS"):
            self.run("write_blif", "-icells", "-conn", "-attr", "-param", "-cname", f"{prefix}.blif")

    def _dump_trace(self, label: str) -> None:
        if not env_bool("ORFS_YOSYS_DEBUG_RTLIL_TRACE"):
            return
        prefix = path_env("OBJECTS_DIR") / f"yosys_trace_{label}"
        prefix.parent.mkdir(parents=True, exist_ok=True)
        self.run("write_rtlil", f"{prefix}.rtlil")

    def _log_cell_type_order(self, label: str) -> None:
        if not env_bool("ORFS_YOSYS_DIRECT_DIAGNOSTIC"):
            return
        interesting_types = set(words("ORFS_YOSYS_DIRECT_DIAGNOSTIC_TYPES"))
        with self.log_path.open("a") as log:
            log.write(f"\n[orfs-direct-pyosys-diagnostic] {label}\n")
            found_match = False
            type_counts: dict[str, int] = {}
            for module_id, module in self.design.modules_.items():
                if module.get_bool_attribute(r"\blackbox"):
                    continue
                module_name = _id_string(module_id)
                matches = []
                for cell_id, cell in module.cells_.items():
                    cell_type = _id_string(cell.type)
                    type_counts[cell_type] = type_counts.get(cell_type, 0) + 1
                    if interesting_types and cell_type not in interesting_types:
                        continue
                    matches.append(f"{_id_string(cell_id)}:{cell_type}")
                if matches:
                    found_match = True
                    log.write(f"  {module_name}: {' '.join(matches)}\n")
            if interesting_types and not found_match:
                log.write("  no matching cells in omitted modules\n")
                summary = " ".join(f"{cell_type}:{count}" for cell_type, count in sorted(type_counts.items()))
                log.write(f"  available type counts: {summary}\n")

    def _lib_args(self) -> list[str]:
        args: list[str] = []
        for lib in words("LIB_FILES"):
            args.extend(["-liberty", lib])
        return args

    def _dont_use_args(self) -> list[str]:
        args: list[str] = []
        for cell in words("DONT_USE_CELLS"):
            args.extend(["-dont_use", cell])
        return args

    def _dfflegalize_args(self, file_path: Path) -> list[str]:
        pattern = re.compile(r"^[ \t]*module[ \t]+([A-Za-z_$][A-Za-z0-9_$]*)", re.IGNORECASE)
        args: list[str] = []
        for line in file_path.read_text().splitlines():
            match = pattern.search(line)
            if match:
                args.extend(["-cell", match.group(1), "x"])
        return args

    def _select_lines(self, *args) -> list[str]:
        # Tcl uses `tee -q -s result.string select ...`, but pyosys run_pass()
        # does not expose that Tcl result channel through Design.scratchpad.
        # Capture through a temporary file instead.
        tmp = self.log_path.with_suffix(self.log_path.suffix + ".select.tmp")
        try:
            self.run_raw(["tee", "-q", "-o", str(tmp), *map(str, args)])
            if not tmp.exists():
                return []
            return [line.strip() for line in tmp.read_text().splitlines() if line.strip()]
        finally:
            tmp.unlink(missing_ok=True)

    def _mock_large_memories(self) -> None:
        self.run("memory_collect")
        max_bits = int(env("SYNTH_MEMORY_MAX_BITS"))
        report_path = path_env("REPORTS_DIR") / "synth_mocked_memories.txt"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_lines: list[str] = []

        for path in self._select_lines("select", "-list", "t:$mem_v2"):
            if "/" not in path:
                raise YosysDirectUnavailable(f"unexpected memory select path: {path}")
            module_name, instance_name = path.split("/", 1)
            module = self.design.module(_rtlil_id(module_name))
            if not module:
                raise YosysDirectUnavailable(f"unable to resolve memory module {module_name}")
            cell = module.cell(_rtlil_id(instance_name))
            if not cell:
                raise YosysDirectUnavailable(f"unable to resolve memory cell {path}")

            width = cell.getParam(r"\WIDTH").as_int()
            size = cell.getParam(r"\SIZE").as_int()
            nbits = width * size
            with self.log_path.open("a") as log:
                log.write(f"Memory {path} has dimensions {size} x {width} = {nbits}\n")

            if nbits > max_bits:
                cell.setParam(r"\SIZE", self.ys.Const(1))
                report_lines.append(f"{module_name}:\n  width: {width}\n  size: {size}\n")
                with self.log_path.open("a") as log:
                    log.write(f"Shrunk memory {path} from {size} rows to 1\n")
                if env_bool("SYNTH_KEEP_MOCKED_MEMORIES"):
                    self.run("select", "-module", module_name)
                    self.run("setattr", "-mod", "-set", "keep_hierarchy", "1")
                    self.run("select", "-clear")

        report_path.write_text("".join(report_lines))

    def _convert_liberty_areas(self) -> None:
        self.run("cellmatch", "-derive_luts", "=A:liberty_cell")
        found_cell = ""
        found_cell_area = 0.0
        for cell_name in self._select_lines("select", "-list-mod", "=*/a:lut=4'b0111", "%m"):
            module = self.design.module(_rtlil_id(cell_name))
            if not module:
                continue
            if not module.has_attribute(r"\area"):
                with self.log_path.open("a") as log:
                    log.write(f"Cell {cell_name} missing area information\n")
                continue
            area = float(module.get_string_attribute(r"\area"))
            if found_cell == "" or area < found_cell_area:
                found_cell = cell_name
                found_cell_area = area
        if found_cell == "":
            raise YosysDirectUnavailable("reference nand2 cell not found")

        for box_name in self._select_lines("select", "-list-mod", "=A:area", "=A:liberty_cell", "%i"):
            module = self.design.module(_rtlil_id(box_name))
            if not module:
                continue
            area = float(module.get_string_attribute(r"\area"))
            gate_eq = int(area / found_cell_area)
            module.set_string_attribute(r"\gate_cost_equivalent", str(gate_eq))

    def _wrap_operators(self) -> None:
        deferred_cells = [
            (
                "$alu",
                "ALU_{A_WIDTH}_{A_SIGNED}_{B_WIDTH}_{B_SIGNED}_{Y_WIDTH}{%unused}",
                [
                    ("HAN_CARLSON", ["-map", "+/choices/han-carlson.v"]),
                    ("KOGGE_STONE", ["-map", "+/choices/kogge-stone.v"]),
                    ("SKLANSKY", ["-map", "+/choices/sklansky.v"]),
                    ("BRENT_KUNG", []),
                ],
            ),
            (
                "$macc",
                "MACC_{CONFIG}_{Y_WIDTH}{%unused}",
                [
                    ("BOOTH", ["-max_iter", "1", "-map", str(path_env("SCRIPTS_DIR") / "synth_wrap_operators-booth.v")]),
                    ("BASE", ["-map", "+/choices/han-carlson.v"]),
                ],
            ),
        ]
        deferred_cells[0] = self._reorder_deferred_cell(deferred_cells[0], "SYNTH_WRAPPED_ADDERS")
        deferred_cells[1] = self._reorder_deferred_cell(deferred_cells[1], "SYNTH_WRAPPED_MULTIPLIERS")

        techmap_args: list[str] = []
        for cell_type, _, _ in deferred_cells:
            techmap_args.extend(["-dont_map", cell_type])
        self.run(*self._techmap_cmd(label="wrap_operators_initial"), *techmap_args)

        for cell_type, naming_template, architectures in deferred_cells:
            if not architectures:
                continue
            default_suffix = architectures[0][0]
            self.run(
                "wrapcell",
                "-setattr",
                "arithmetic_operator",
                "-setattr",
                "copy_pending",
                "-formatattr",
                "implements_operator",
                naming_template,
                "-formatattr",
                "architecture",
                default_suffix,
                "-formatattr",
                "source_cell",
                cell_type,
                "-name",
                f"{naming_template}_{default_suffix}",
                f"t:{cell_type}",
                "r:A_WIDTH>=10",
                "r:Y_WIDTH>=14",
                "%i",
                "%i",
            )

            for modname in self._select_lines("select", "-list-mod", "A:arithmetic_operator", "A:copy_pending", "%i"):
                self.run("setattr", "-mod", "-unset", "copy_pending", modname)
                module = self.design.module(_rtlil_id(modname))
                if not module:
                    raise YosysDirectUnavailable(f"unable to resolve wrapped operator module {modname}")
                base = module.get_string_attribute(r"\implements_operator")
                self.run("setattr", "-set", "implements_operator", f'"{base}"', f"t:{modname}")
                for suffix, _ in architectures[1:]:
                    newname = f"{base}_{suffix}"
                    self.run("copy", modname, newname)
                    self.run("setattr", "-mod", "-set", "architecture", f'"{suffix}"', newname)

            for suffix, extra_map_args in architectures:
                self.run(
                    "techmap",
                    "-map",
                    "+/techmap.v",
                    *extra_map_args,
                    f"A:source_cell={cell_type}",
                    f"A:architecture={suffix}",
                    "%i",
                )
                self.run("delete", f"A:source_cell={cell_type}", f"A:architecture={suffix}", "%i", "t:$macc", "%m", "%i")

        self.run("opt", "-fast", "-full")
        self.run("memory_map")
        self.run("opt", "-full")
        self.run("chformal", "-remove")
        self.run("setattr", "-mod", "-set", "abc9_script", "+&dch;&nf -R 5;", "A:arithmetic_operator")
        self.run("setattr", "-mod", "-set", "abc9_box", "1", "A:arithmetic_operator")
        self.run(*self._techmap_cmd(label="wrap_operators_han_carlson"), "-map", "+/techmap.v", "-map", "+/choices/han-carlson.v")

    def _reorder_deferred_cell(self, cell_def, env_var: str):
        value = env(env_var)
        if not value:
            return cell_def
        cell_type, naming_template, architectures = cell_def
        choice_map = {name: (name, args) for name, args in architectures}
        new_architectures = []
        for name in value.split(","):
            name = name.strip()
            if name in choice_map:
                new_architectures.append(choice_map[name])
            else:
                with self.log_path.open("a") as log:
                    log.write(f"Warning: Unknown choice '{name}' ignored for {env_var}\n")
        return cell_type, naming_template, new_architectures

    def _design_has_extracted_operators(self) -> bool:
        lines = self._select_lines("select", "-count", "a:implements_operator")
        if not lines:
            return False
        return int(lines[0].split()[0]) > 0

def _direct_unavailable_reason_from_env(stage: str) -> str:
    class EnvConfig:
        def get(self, key: str, default: str = "") -> str:
            return os.environ.get(key, default)

    return direct_unavailable_reason(EnvConfig(), stage)


def _synth_strategy() -> str:
    strategy = env("ORFS_YOSYS_DIRECT_SYNTH_STRATEGY", "expanded").strip().lower()
    if strategy not in {"native", "expanded"}:
        raise YosysDirectUnavailable(
            "ORFS_YOSYS_DIRECT_SYNTH_STRATEGY must be one of native or expanded"
        )
    return strategy
