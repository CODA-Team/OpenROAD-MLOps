# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord
import re

from .. import openroad_helpers as oh
from . import common


def run(ctx) -> None:
    stem = ctx.env.get("ABSTRACT_SOURCE", "").strip() or "6_final"
    common.load(ctx, f"{stem}.odb", f"{stem}.sdc")
    spef = ctx.results_dir / f"{stem}.spef"
    read_spef = ctx.env.get("ORFS_ABSTRACT_READ_SPEF", "1").strip().lower()
    if spef.exists() and read_spef not in {"0", "false", "no", "off"}:
        oh.read_sta_spef(ctx, spef)
    else:
        common.estimate_placement(ctx)
    common.set_propagated_clocks(ctx)
    ord.set_clock_latency(ctx.design, 0, ord.all_clocks(ctx.design), source=True)

    corners = ctx.env.get("CORNERS", "").split()
    skip_timing = ctx.env.get("ORFS_ABSTRACT_SKIP_TIMING_MODEL", "").strip().lower() in {"1", "true", "yes", "on"}
    if skip_timing:
        outputs = (
            [ctx.results_dir / f"{ctx.env['DESIGN_NAME']}_{corner}.lib" for corner in corners]
            if corners
            else [ctx.results_dir / f"{ctx.env['DESIGN_NAME']}_typ.lib"]
        )
        for output in outputs:
            print(f"Writing blackbox Liberty fallback to {output}")
            _write_blackbox_liberty(ctx, output)
    elif corners:
        write_scenes = ctx.env.get("ORFS_ABSTRACT_WRITE_SCENES", "").strip().lower() in {"1", "true", "yes", "on"}
        for corner in corners:
            output = ctx.results_dir / f"{ctx.env['DESIGN_NAME']}_{corner}.lib"
            if write_scenes:
                ord.write_timing_model(ctx.design, str(output), scene=corner)
            else:
                print(f"Writing default timing model to {output}; set ORFS_ABSTRACT_WRITE_SCENES=1 to use scene-specific models.")
                ord.write_timing_model(ctx.design, str(output))
    else:
        ord.write_timing_model(
            ctx.design,
            str(ctx.results_dir / f"{ctx.env['DESIGN_NAME']}_typ.lib"),
        )
    ord.write_abstract_lef(
        ctx.design,
        str(ctx.results_dir / f"{ctx.env['DESIGN_NAME']}.lef"),
        bloat_factor=None,
        bloat_occupied_layers=True,
    )


def _write_blackbox_liberty(ctx, output) -> None:
    block = ctx.design.getBlock()
    if block is None:
        raise RuntimeError("OpenDB block is not loaded")
    bbox = block.getBBox()
    dbu = block.getDbUnitsPerMicron()
    area = ((bbox.xMax() - bbox.xMin()) / dbu) * ((bbox.yMax() - bbox.yMin()) / dbu)
    lines = [
        f'library ("{_liberty_string(output.stem)}") {{',
        '  delay_model : "table_lookup";',
        '  time_unit : "1ns";',
        '  voltage_unit : "1V";',
        '  current_unit : "1mA";',
        '  pulling_resistance_unit : "1kohm";',
        '  leakage_power_unit : "1nW";',
        '  capacitive_load_unit (1.0, "pf");',
    ]
    pg_terms, pins, buses = _collect_bterms(block)
    for base, entries in sorted(buses.items()):
        indexes = sorted(index for index, _ in entries)
        width = max(indexes) - min(indexes) + 1
        lines.extend(
            [
                f'  type ("{_liberty_string(base)}_bus") {{',
                "    base_type : array;",
                "    data_type : bit;",
                f"    bit_width : {width};",
                f"    bit_from : {max(indexes)};",
                f"    bit_to : {min(indexes)};",
                "    downto : true;",
                "  }",
            ]
        )
    lines.extend(
        [
        f'  cell ("{_liberty_string(ctx.env["DESIGN_NAME"])}") {{',
        f"    area : {area:.6f};",
        "    dont_touch : true;",
        ]
    )
    for bterm in pg_terms:
        name = bterm.getName()
        sig_type = str(bterm.getSigType()).upper()
        pg_type = "primary_power" if sig_type == "POWER" else "primary_ground"
        lines.extend(
            [
                f'    pg_pin ("{_liberty_string(name)}") {{',
                f"      pg_type : {pg_type};",
                f'      voltage_name : "{_liberty_string(name)}";',
                "    }",
            ]
        )
    for base, entries in sorted(buses.items()):
        direction = _liberty_direction(str(entries[0][1].getIoType()))
        lines.extend(
            [
                f'    bus ("{_liberty_string(base)}") {{',
                f'      bus_type : "{_liberty_string(base)}_bus";',
                f"      direction : {direction};",
                "      capacitance : 0.001;",
                "    }",
            ]
        )
    for bterm in pins:
        name = bterm.getName()
        direction = _liberty_direction(str(bterm.getIoType()))
        lines.extend(
            [
                f'    pin ("{_liberty_string(name)}") {{',
                f"      direction : {direction};",
                "      capacitance : 0.001;",
                "    }",
            ]
        )
    lines.extend(["  }", "}"])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n")


def _collect_bterms(block):
    pg_terms = []
    pins = []
    buses = {}
    bus_re = re.compile(r"^(.+)\[(\d+)\]$")
    for bterm in block.getBTerms():
        sig_type = str(bterm.getSigType()).upper()
        if sig_type in {"POWER", "GROUND"}:
            pg_terms.append(bterm)
            continue
        match = bus_re.match(bterm.getName())
        if match:
            buses.setdefault(match.group(1), []).append((int(match.group(2)), bterm))
        else:
            pins.append(bterm)
    return pg_terms, pins, buses


def _liberty_direction(io_type: str) -> str:
    value = io_type.upper()
    if value == "OUTPUT":
        return "output"
    if value == "INOUT":
        return "inout"
    return "input"


def _liberty_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')
