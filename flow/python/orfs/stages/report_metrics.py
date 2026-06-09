# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

from pathlib import Path

import openroad as ord

from .. import openroad_helpers as oh


def set_metrics_stage(ctx, fmt: str) -> None:
    """Set the OpenROAD metrics key format for the current stage."""
    try:
        import utl  # type: ignore

        if hasattr(utl, "set_metrics_stage"):
            utl.set_metrics_stage(fmt)
            return
    except ImportError:
        pass
    raise RuntimeError("report_metrics requires direct utl.set_metrics_stage")


def report_metrics(
    ctx,
    stage: int,
    when: str,
    include_erc: bool = True,
    include_clock_skew: bool = True,
) -> Path | None:
    """Python entry for the common ORFS report_metrics flow.

    The metric emitters and report text sections use direct Python bindings.
    The legacy Tcl command strings below are retained only as readable mapping
    breadcrumbs back to the original ORFS Tcl script.
    """
    if _env_bool(ctx, "SKIP_REPORT_METRICS"):
        return None

    print(f"Report metrics stage {stage}, {when}...")
    filename = ctx.reports_dir / f"{stage}_{when.replace(' ', '_')}.rpt"
    filename.parent.mkdir(parents=True, exist_ok=True)
    filename.write_text("")

    _report_section(ctx, filename, when, "report_tns", "report_tns", direct_func="report_tns_text")
    _call_metric(ctx, "report_tns_metric")
    _call_metric(ctx, "report_tns_metric", setup=False, hold=True)

    _report_section(ctx, filename, when, "report_wns", "report_wns", direct_func="report_wns_text")

    _report_section(
        ctx,
        filename,
        when,
        "report_worst_slack",
        "report_worst_slack",
        direct_func="report_worst_slack_text",
    )
    _call_metric(ctx, "report_worst_slack_metric")
    _call_metric(ctx, "report_worst_slack_metric", setup=False, hold=True)

    _report_section(
        ctx,
        filename,
        when,
        "report_clock_min_period",
        "report_clock_min_period -include_port_paths",
        direct_func="report_clock_min_period_text",
        direct_kwargs={"include_port_paths": True},
    )
    _call_metric(ctx, "report_fmax_metric")

    if include_clock_skew and _env_bool(ctx, "REPORT_CLOCK_SKEW"):
        _report_section(
            ctx,
            filename,
            when,
            "report_clock_skew",
            "report_clock_skew",
            direct_func="report_clock_skew_text",
        )
        _call_metric(ctx, "report_clock_skew_metric")
        _call_metric(ctx, "report_clock_skew_metric", setup=False, hold=True)

    _report_section(
        ctx,
        filename,
        when,
        "report_checks -path_delay min",
        "report_checks -path_delay min -fields {slew cap input net fanout} "
        "-format full_clock_expanded",
        direct_func="report_checks_text",
        direct_kwargs={
            "path_delay": "min",
            "fields": ["slew", "cap", "input", "net", "fanout"],
            "format": "full_clock_expanded",
        },
    )
    _report_section(
        ctx,
        filename,
        when,
        "report_checks -path_delay max",
        "report_checks -path_delay max -fields {slew cap input net fanout} "
        "-format full_clock_expanded",
        direct_func="report_checks_text",
        direct_kwargs={
            "path_delay": "max",
            "fields": ["slew", "cap", "input", "net", "fanout"],
            "format": "full_clock_expanded",
        },
    )
    _report_section(
        ctx,
        filename,
        when,
        "report_checks -unconstrained",
        "report_checks -unconstrained -fields {slew cap input net fanout} "
        "-format full_clock_expanded",
        direct_func="report_checks_text",
        direct_kwargs={
            "path_delay": "max",
            "unconstrained": True,
            "fields": ["slew", "cap", "input", "net", "fanout"],
            "format": "full_clock_expanded",
        },
    )

    if include_erc:
        _report_section(
            ctx,
            filename,
            when,
            "report_check_types -max_slew -max_cap -max_fanout -violators",
            "report_check_types -max_slew -max_capacitance -max_fanout -violators",
            direct_func="report_check_types_text",
            direct_kwargs={
                "max_slew": True,
                "max_capacitance": True,
                "max_fanout": True,
                "violators": True,
            },
        )
        _call_metric(ctx, "report_erc_metrics")
        _append_direct_value_sections(ctx, filename, when)
        _append_critical_path_sections(ctx, filename, when)

    _append_power_section(ctx, filename, when)
    return filename


def _report_section(
    ctx,
    filename: Path,
    when: str,
    title: str,
    legacy_command: str,
    *,
    direct_func: str | None = None,
    direct_kwargs: dict | None = None,
) -> None:
    _append_report_header(filename, f"{when} {title}")
    _ = legacy_command
    if direct_func is None:
        raise RuntimeError(f"{title} requires a direct OpenROAD report text API")
    _append_direct_report_text(ctx, filename, direct_func, **(direct_kwargs or {}))


def _append_report_header(filename: Path, title: str) -> None:
    with filename.open("a") as stream:
        stream.write("\n==========================================================================\n")
        stream.write(f"{title}\n")
        stream.write("--------------------------------------------------------------------------\n")


def _call_metric(ctx, name: str, **kwargs) -> None:
    function = getattr(ord, name, None)
    if function is None:
        raise RuntimeError(f"report_metrics requires direct OpenROAD API {name}")
    function(ctx.design, **kwargs)


def _append_direct_report_text(ctx, filename: Path, function_name: str, **kwargs) -> None:
    function = getattr(ord, function_name, None)
    if function is None:
        raise RuntimeError(f"report_metrics requires direct OpenROAD API {function_name}")
    text = function(ctx.design, **kwargs)
    with filename.open("a") as stream:
        stream.write(str(text))
        if text and not str(text).endswith("\n"):
            stream.write("\n")


def _append_direct_value_sections(ctx, filename: Path, when: str) -> None:
    direct_values = _timing_erc_summary(ctx)
    values = (
        ("max_slew_check_slack", "max_slew_check_slack", "sta::max_slew_check_slack", None),
        ("max_slew_check_limit", "max_slew_check_limit", "sta::max_slew_check_limit", None),
        ("max_fanout_check_slack", "max_fanout_check_slack", "sta::max_fanout_check_slack", None),
        ("max_fanout_check_limit", "max_fanout_check_limit", "sta::max_fanout_check_limit", None),
        ("max_capacitance_check_slack", "max_capacitance_check_slack", "sta::max_capacitance_check_slack", None),
        ("max_capacitance_check_limit", "max_capacitance_check_limit", "sta::max_capacitance_check_limit", None),
        ("max_slew_violation_count", "max_slew_violation_count", "sta::max_slew_violation_count", "max slew violation count"),
        ("max_fanout_violation_count", "max_fanout_violation_count", "sta::max_fanout_violation_count", "max fanout violation count"),
        ("max_cap_violation_count", "max_capacitance_violation_count", "sta::max_capacitance_violation_count", "max cap violation count"),
        ("setup_violation_count", "setup_violation_count", "sta::endpoint_violation_count max", "setup violation count"),
        ("hold_violation_count", "hold_violation_count", "sta::endpoint_violation_count min", "hold violation count"),
    )
    for title, key, legacy_command, prefix in values:
        _append_value_section(filename, when, title, prefix=prefix, direct_values=direct_values, direct_key=key)
        _ = legacy_command
        if title.endswith("_check_limit"):
            _append_slack_limit_section(ctx, filename, when, title.removesuffix("_check_limit"), direct_values=direct_values)


def _append_value_section(
    filename: Path,
    when: str,
    title: str,
    *,
    prefix: str | None = None,
    direct_values: dict[str, str],
    direct_key: str | None = None,
) -> str:
    _append_report_header(filename, f"{when} {title}")
    if direct_key in direct_values:
        value = direct_values[direct_key]
    else:
        raise RuntimeError(f"timing_erc_summary missing {direct_key or title}")
    text = f"{prefix} {value}" if prefix else value
    with filename.open("a") as stream:
        stream.write(f"{text}\n")
    return value


def _append_slack_limit_section(ctx, filename: Path, when: str, metric: str, direct_values: dict[str, str]) -> None:
    _ = ctx
    limit = _safe_float(direct_values.get(f"{metric}_check_limit", ""))
    if limit is None or limit >= 1e30:
        return
    slack = _safe_float(direct_values.get(f"{metric}_check_slack", ""))
    if slack is None or limit == 0.0:
        return
    _append_literal_section(filename, f"{when} {metric}_check_slack_limit", f"{slack / limit:.4f}")


def _timing_erc_summary(ctx) -> dict[str, str]:
    function = getattr(ord, "timing_erc_summary", None)
    if function is None:
        raise RuntimeError("report_metrics requires direct OpenROAD API timing_erc_summary")
    return function(ctx.design)


def _append_critical_path_sections(ctx, filename: Path, when: str) -> None:
    timing_scalars = _timing_report_scalar_summary(ctx)
    delay, slack = _critical_path_delay_slack(timing_scalars)
    if _has_registers(timing_scalars):
        _report_section(
            ctx,
            filename,
            when,
            "report_checks -path_delay max reg to reg",
            "report_checks -path_delay max -from [all_registers] -to [all_registers] -format full_clock_expanded",
            direct_func="report_checks_text",
            direct_kwargs={
                "path_delay": "max",
                "from_all_registers": True,
                "to_all_registers": True,
                "format": "full_clock_expanded",
            },
        )
        _report_section(
            ctx,
            filename,
            when,
            "report_checks -path_delay min reg to reg",
            "report_checks -path_delay min -from [all_registers] -to [all_registers] -format full_clock_expanded",
            direct_func="report_checks_text",
            direct_kwargs={
                "path_delay": "min",
                "from_all_registers": True,
                "to_all_registers": True,
                "format": "full_clock_expanded",
            },
        )
        for title, value in (
            (
                "critical path target clock latency max path",
                _path_clock_latency("max", "target_clk_delay", timing_scalars),
            ),
            (
                "critical path target clock latency min path",
                _path_clock_latency("min", "target_clk_delay", timing_scalars),
            ),
            (
                "critical path source clock latency min path",
                _path_clock_latency("min", "source_clk_latency", timing_scalars),
            ),
        ):
            _append_literal_section(filename, f"{when} {title}", value)
    else:
        print("No registers in design")

    _append_literal_section(filename, f"{when} critical path delay", delay)
    _append_literal_section(filename, f"{when} critical path slack", slack)
    delay_float = _safe_float(delay)
    slack_float = _safe_float(slack)
    if delay_float is not None and delay_float != 0.0 and slack_float is not None:
        value = f"{slack_float / delay_float * 100:4f}"
    else:
        value = "N/A (0 delay)"
    _append_literal_section(filename, f"{when} slack div critical path delay", value)


def _append_power_section(ctx, filename: Path, when: str) -> None:
    _append_report_header(filename, f"{when} report_power")
    mode = _report_power_mode(ctx)
    if mode == "off" or (mode == "finish" and when.strip().lower() != "finish"):
        with filename.open("a") as stream:
            stream.write(
                "Skipped direct report_power for this metrics stage; "
                f"ORFS_REPORT_POWER_MODE={mode}.\n"
            )
        return

    corners = ctx.env.get("CORNERS", "").split()
    if corners:
        for corner in corners:
            with filename.open("a") as stream:
                stream.write(f"Corner: {corner}\n")
            _append_power_text(ctx, filename, corner=corner)
            _call_metric(ctx, "report_power_metric", corner=corner)
    else:
        _append_power_text(ctx, filename)
        _call_metric(ctx, "report_power_metric")


def _report_power_mode(ctx) -> str:
    mode = ctx.env.get("ORFS_REPORT_POWER_MODE", "off").strip().lower()
    if mode not in {"finish", "all", "off"}:
        raise ValueError("ORFS_REPORT_POWER_MODE must be one of finish, all, or off")
    return mode


def _append_power_text(ctx, filename: Path, *, corner: str | None = None) -> None:
    function = getattr(ord, "report_power_text", None)
    if function is None:
        raise RuntimeError("report_metrics requires direct OpenROAD API report_power_text")
    text = function(ctx.design, corner=corner)
    with filename.open("a") as stream:
        stream.write(str(text))
        if text and not str(text).endswith("\n"):
            stream.write("\n")


def _critical_path_delay_slack(timing_scalars: dict[str, str]) -> tuple[str, str]:
    delay = timing_scalars.get("critical_path_delay")
    slack = timing_scalars.get("critical_path_slack")
    if delay is not None and slack is not None:
        return delay, slack
    raise RuntimeError("timing_report_scalar_summary missing critical path delay/slack")


def _path_clock_latency(
    path_delay: str,
    accessor: str,
    timing_scalars: dict[str, str],
) -> str:
    key = {
        ("max", "target_clk_delay"): "input_to_register_target_clk_delay_max_path",
        ("min", "target_clk_delay"): "input_to_register_target_clk_delay_min_path",
        ("min", "source_clk_latency"): "input_to_register_source_clk_latency_min_path",
    }.get((path_delay, accessor))
    if key is not None and key in timing_scalars:
        return timing_scalars[key]
    return "0"


def _has_registers(timing_scalars: dict[str, str]) -> bool:
    if "register_count" in timing_scalars:
        try:
            return int(timing_scalars["register_count"]) != 0
        except ValueError:
            pass
    raise RuntimeError("timing_report_scalar_summary missing register_count")


def _timing_report_scalar_summary(ctx) -> dict[str, str]:
    function = getattr(ord, "timing_report_scalar_summary", None)
    if function is None:
        raise RuntimeError("report_metrics requires direct OpenROAD API timing_report_scalar_summary")
    return function(ctx.design)


def _append_literal_section(filename: Path, title: str, value: str) -> None:
    _append_report_header(filename, title)
    with filename.open("a") as stream:
        stream.write(f"{value}\n")


def _safe_float(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        return None


def _env_bool(ctx, key: str) -> bool:
    return oh.env_flag(ctx.env, key)
