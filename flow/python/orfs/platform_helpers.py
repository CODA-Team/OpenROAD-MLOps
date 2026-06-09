# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import re

import openroad as ord


def configure_global_routing(
    ctx,
    *,
    adjustment: float,
    clock: bool = True,
    min_layer: str | None = None,
    max_layer: str | None = None,
    min_clock_layer: str | None = None,
) -> None:
    min_layer = min_layer or ctx.env["MIN_ROUTING_LAYER"]
    max_layer = max_layer or ctx.env["MAX_ROUTING_LAYER"]
    ord.set_global_routing_layer_adjustment(
        ctx.design,
        f"{min_layer}-{max_layer}",
        adjustment,
    )
    kwargs = {"signal": f"{min_layer}-{max_layer}"}
    if clock:
        kwargs["clock"] = f"{min_clock_layer or ctx.env['MIN_CLK_ROUTING_LAYER']}-{max_layer}"
    ord.set_routing_layers(ctx.design, **kwargs)


def configure_global_routing_adjustments(
    ctx,
    adjustments: list[tuple[str, float]],
    *,
    signal: str | None = None,
    clock: str | None = None,
) -> None:
    for layer_range, adjustment in adjustments:
        ord.set_global_routing_layer_adjustment(ctx.design, layer_range, adjustment)
    kwargs = {}
    if signal is not None:
        kwargs["signal"] = signal
    if clock is not None:
        kwargs["clock"] = clock
    if kwargs:
        ord.set_routing_layers(ctx.design, **kwargs)


def exclude_io_pin_regions(ctx, regions: list[str]) -> None:
    ord.exclude_io_pin_region(ctx.design, regions=regions)


def place_macros(ctx, macros: list[tuple[str, tuple[float, float], str]]) -> None:
    for macro_name, location, orientation in macros:
        ord.place_macro(
            ctx.design,
            macro_name=macro_name,
            location=[location[0], location[1]],
            orientation=orientation,
        )


def apply_macro_wrappers(ctx, around: dict[str, str]) -> None:
    """Swap loaded macro masters according to a Tcl MACRO_WRAPPERS-style map."""
    if not around:
        return
    db = ctx.tech.getDB()
    block = ctx.design.getBlock()
    if block is None:
        raise RuntimeError("OpenDB block is not loaded")
    for inst in block.getInsts():
        master = inst.getMaster()
        if master is None:
            continue
        old_name = master.getName()
        new_name = around.get(old_name)
        if new_name is None:
            continue
        new_master = db.findMaster(new_name)
        if new_master is None:
            raise RuntimeError(f"Wrapper master {new_name} not found for {old_name}")
        print(f"Replacing {old_name} with {new_name} for {inst.getName()}")
        inst.swapMaster(new_master)


def make_tracks(ctx, tracks: list[tuple[str, float, float, float, float]]) -> None:
    floorplan = ctx.design.getFloorplan()
    tech = ctx.tech.getDB().getTech()
    for layer, x_offset, x_pitch, y_offset, y_pitch in tracks:
        db_layer = tech.findLayer(layer)
        if db_layer is None:
            raise RuntimeError(f"Layer {layer} not found")
        floorplan.makeTracks(
            db_layer,
            _microns_to_mfg_grid(ctx, x_offset, allow_zero=True),
            _microns_to_mfg_grid(ctx, x_pitch),
            _microns_to_mfg_grid(ctx, y_offset, allow_zero=True),
            _microns_to_mfg_grid(ctx, y_pitch),
        )


def set_layer_rcs(ctx, values: list[tuple[str, float | None, float | None]]) -> None:
    for layer, resistance, capacitance in values:
        kwargs = {"layer": layer}
        if resistance is not None:
            kwargs["resistance"] = _resistance_per_distance_ui_to_sta(resistance)
        if capacitance is not None:
            kwargs["capacitance"] = _capacitance_per_distance_ui_to_sta(capacitance)
        ord.set_layer_rc(ctx.design, **kwargs)


def set_via_resistances(ctx, values: list[tuple[str, float]]) -> None:
    for via, resistance in values:
        ord.set_layer_rc(ctx.design, via=via, resistance=_resistance_ui_to_sta(resistance))


def set_wire_rc_layers(ctx, *, signal: str, clock: str) -> None:
    ord.set_wire_rc(ctx.design, signal=True, layer=signal)
    ord.set_wire_rc(ctx.design, clock=True, layer=clock)


def set_wire_rc_values(
    ctx,
    *,
    signal_resistance: float,
    signal_capacitance: float,
    clock_resistance: float,
    clock_capacitance: float,
) -> None:
    ord.set_wire_rc(
        ctx.design,
        signal=True,
        resistance=_resistance_per_distance_ui_to_sta(signal_resistance),
        capacitance=_capacitance_per_distance_ui_to_sta(signal_capacitance),
    )
    ord.set_wire_rc(
        ctx.design,
        clock=True,
        resistance=_resistance_per_distance_ui_to_sta(clock_resistance),
        capacitance=_capacitance_per_distance_ui_to_sta(clock_capacitance),
    )


def update_matching_via_resistance(ctx, *, old: float, new: float) -> None:
    tech = ctx.tech.getDB().getTech()
    old_sta = _resistance_ui_to_sta(old)
    new_sta = _resistance_ui_to_sta(new)
    for via in tech.getVias():
        if via.getResistance() == old_sta:
            via.setResistance(new_sta)


def _openroad_symbol(*names: str):
    for name in names:
        value = getattr(ord, name, None)
        if value is not None:
            return value
    raise RuntimeError(f"OpenROAD Python build does not expose any of: {', '.join(names)}")


def _unit_scale(unit_name: str) -> float:
    fn = _openroad_symbol("cmd_unit_scale_py", "cmd_unit_scale")
    return float(fn(unit_name))


def _capacitance_per_distance_ui_to_sta(value: float) -> float:
    fn = getattr(ord, "capacitance_per_distance_ui_to_sta_py", None)
    if fn is not None:
        return float(fn(value))
    fn = getattr(ord, "capacitance_per_distance_ui_to_sta", None)
    if fn is not None:
        return float(fn(value))
    return float(value) * _unit_scale("capacitance") / _unit_scale("distance")


def _resistance_per_distance_ui_to_sta(value: float) -> float:
    return float(value) * _unit_scale("resistance") / _unit_scale("distance")


def _resistance_ui_to_sta(value: float) -> float:
    return float(value) * _unit_scale("resistance")


def metal_option(ctx) -> str:
    match = re.search(r"(\d+)", ctx.env.get("METAL_OPTION", ""))
    return match.group(1) if match else ""


def run_tapcell(
    ctx,
    *,
    distance: float,
    tapcell_master: str,
    endcap_master: str | None = None,
    halo_width_x: float | None = None,
    halo_width_y: float | None = None,
) -> None:
    tap_mod = _tap_module()
    options = tap_mod.Options()
    options.dist = ctx.design.micronToDBU(distance)
    options.tapcell_master = _master(ctx, tapcell_master)
    if endcap_master is not None:
        options.endcap_master = _master(ctx, endcap_master)
    if halo_width_x is not None:
        options.halo_x = ctx.design.micronToDBU(halo_width_x)
    if halo_width_y is not None:
        options.halo_y = ctx.design.micronToDBU(halo_width_y)
    ctx.design.getTapcell().run(options)


def add_power_ground_connections(
    ctx,
    *,
    power: str = "VDD",
    ground: str = "VSS",
    power_pins: list[tuple[str, bool]] | None = None,
    ground_pins: list[tuple[str, bool]] | None = None,
    apply: bool = True,
) -> None:
    for pin_pattern, mark_power in power_pins or [(f"^{power}$", True)]:
        ord.add_global_connection(
            ctx.design,
            net_name=power,
            inst_pattern=".*",
            pin_pattern=pin_pattern,
            power=mark_power,
        )
    for pin_pattern, mark_ground in ground_pins or [(f"^{ground}$", True)]:
        ord.add_global_connection(
            ctx.design,
            net_name=ground,
            inst_pattern=".*",
            pin_pattern=pin_pattern,
            ground=mark_ground,
        )
    if apply:
        ord.global_connect(ctx.design)


def run_ihp_sg13g2_padframe(ctx) -> None:
    io_offset = float(ctx.env["IO_BONDPAD_SIZE"]) + float(ctx.env["IO_SEALRING_OFFSET"])
    for net_name, pin_pattern, power, ground in [
        ("VDD", "^vdd$", True, False),
        ("VSS", "^vss$", False, True),
        ("IOVDD", "^iovdd$", True, False),
        ("IOVSS", "^iovss$", False, True),
    ]:
        ord.add_global_connection(
            ctx.design,
            net_name=net_name,
            pin_pattern=pin_pattern,
            power=power,
            ground=ground,
        )
    io_length = float(ctx.env["IO_LENGTH"])
    ord.make_fake_io_site(ctx.design, name="IOLibSite", width=1, height=io_length)
    ord.make_fake_io_site(ctx.design, name="IOLibCSite", width=io_length, height=io_length)
    ord.make_io_sites(
        ctx.design,
        horizontal_site="IOLibSite",
        vertical_site="IOLibSite",
        corner_site="IOLibCSite",
        offset=io_offset,
    )
    for row, key in [
        ("IO_NORTH", "IO_NORTH_PINS"),
        ("IO_EAST", "IO_EAST_PINS"),
        ("IO_SOUTH", "IO_SOUTH_PINS"),
        ("IO_WEST", "IO_WEST_PINS"),
    ]:
        ord.place_pads(ctx.design, ctx.env[key], row=row)
    ord.place_corners(ctx.design, "sg13g2_Corner")
    filler_cells = ctx.env["IO_FILLER_CELLS"].split()
    for row in ["IO_NORTH", "IO_EAST", "IO_SOUTH", "IO_WEST"]:
        ord.place_io_fill(ctx.design, filler_cells, row=row)
    ord.connect_by_abutment(ctx.design)
    bondpad_y = float(ctx.env["IO_BONDPAD_SIZE"]) * -1.0
    ord.place_bondpad(
        ctx.design,
        _ihp_sg13g2_io_pad_instances(ctx),
        bond=ctx.env["IO_BONDPAD_NAME"],
        offset=[5.0, bondpad_y],
    )
    ord.remove_io_rows(ctx.design)


def set_io_pin_constraint_for_matching_ports(
    ctx,
    *,
    region: str,
    regex: str = ".*",
    direction: str = ".*",
    include_clock_regex: str | None = None,
) -> None:
    pins = match_ports(ctx, regex, direction=direction)
    if include_clock_regex is not None:
        pins.extend(match_ports(ctx, include_clock_regex, direction="input", is_clock=True))
    ord.set_io_pin_constraint(
        ctx.design,
        pin_names=" ".join(pins),
        region=region,
        group=True,
        order=True,
    )


def match_ports(
    ctx,
    regex: str,
    *,
    direction: str = ".*",
    is_clock: bool | None = None,
) -> list[str]:
    pattern = re.compile(regex)
    direction_pattern = re.compile(direction)
    clock_names = set()
    if is_clock is not None:
        try:
            clock_names = set(ord.all_clocks(ctx.design))
        except Exception:
            clock_names = set()
    matches = []
    for port in ord.get_ports(ctx.design, ".*", regexp=True):
        name = str(port)
        if not pattern.search(name):
            continue
        port_direction = _port_direction(ctx, name)
        if not direction_pattern.search(port_direction):
            continue
        if is_clock is not None:
            clock_match = name in clock_names or (not clock_names and re.search(r"clk|clock", name))
            if bool(is_clock) != bool(clock_match):
                continue
        matches.append(name)
    return natural_sort(matches)


def natural_sort(values: list[str]) -> list[str]:
    return sorted(values, key=_natural_key)


def run_nangate45_pdn(ctx) -> None:
    add_power_ground_connections(
        ctx,
        power_pins=[("^VDD$", True), ("^VDDPE$", False), ("^VDDCE$", False)],
        ground_pins=[("^VSS$", True), ("^VSSE$", False)],
    )
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="grid", voltage_domains="CORE", pins="metal7")
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="metal1", width=0.17, pitch=2.4, offset=0, followpins=True)
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="metal4", width=0.48, pitch=56.0, offset=2)
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="metal7", width=1.40, pitch=30.0, offset=2)
    ord.add_pdn_connect(ctx.design, grid="grid", layers="metal1 metal4")
    ord.add_pdn_connect(ctx.design, grid="grid", layers="metal4 metal7")
    ord.define_pdn_grid(
        ctx.design,
        name="CORE_macro_grid_1",
        voltage_domains="CORE",
        macro=True,
        orient="R0 R180 MX MY",
        halo=[2.0, 2.0, 2.0, 2.0],
        default=True,
    )
    ord.add_pdn_stripe(ctx.design, grid="CORE_macro_grid_1", layer="metal5", width=0.93, pitch=10.0, offset=2)
    ord.add_pdn_stripe(ctx.design, grid="CORE_macro_grid_1", layer="metal6", width=0.93, pitch=10.0, offset=2)
    ord.add_pdn_connect(ctx.design, grid="CORE_macro_grid_1", layers="metal4 metal5")
    ord.add_pdn_connect(ctx.design, grid="CORE_macro_grid_1", layers="metal5 metal6")
    ord.add_pdn_connect(ctx.design, grid="CORE_macro_grid_1", layers="metal6 metal7")
    ord.define_pdn_grid(
        ctx.design,
        name="CORE_macro_grid_2",
        voltage_domains="CORE",
        macro=True,
        orient="R90 R270 MXR90 MYR90",
        halo=[2.0, 2.0, 2.0, 2.0],
        default=True,
    )
    ord.add_pdn_stripe(ctx.design, grid="CORE_macro_grid_2", layer="metal6", width=0.93, pitch=40.0, offset=2)
    ord.add_pdn_connect(ctx.design, grid="CORE_macro_grid_2", layers="metal4 metal6")
    ord.add_pdn_connect(ctx.design, grid="CORE_macro_grid_2", layers="metal6 metal7")


def run_nangate45_gcd_m1_m4_m7_pdn(ctx) -> None:
    add_power_ground_connections(
        ctx,
        power_pins=[("^VDD$", True), ("^VDDPE$", False), ("^VDDCE$", False)],
        ground_pins=[("^VSS$", True), ("^VSSE$", False)],
    )
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="grid", voltage_domains="CORE")
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="metal1", width=0.17, pitch=2.4, offset=0, followpins=True)
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="metal4", width=0.48, pitch=28.0, offset=2)
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="metal7", width=1.40, pitch=15.0, offset=2)
    ord.add_pdn_connect(ctx.design, grid="grid", layers="metal1 metal4")
    ord.add_pdn_connect(ctx.design, grid="grid", layers="metal4 metal7")


def run_asap7_pdn(ctx) -> None:
    add_power_ground_connections(
        ctx,
        power_pins=[("^VDD$", True), ("^VDDPE$", False), ("^VDDCE$", False)],
        ground_pins=[("^VSS$", True), ("^VSSE$", False)],
    )
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="top", voltage_domains="CORE", pins="M6")
    ord.add_pdn_stripe(ctx.design, grid="top", layer="M1", width=0.018, pitch=0.54, offset=0, followpins=True)
    ord.add_pdn_stripe(ctx.design, grid="top", layer="M2", width=0.018, pitch=0.54, offset=0, followpins=True)
    ord.add_pdn_stripe(ctx.design, grid="top", layer="M5", width=0.12, spacing=0.072, pitch=5.4, offset=0.300)
    ord.add_pdn_stripe(ctx.design, grid="top", layer="M6", width=0.288, spacing=0.096, pitch=5.4, offset=0.513)
    ord.add_pdn_connect(ctx.design, grid="top", layers="M1 M2")
    ord.add_pdn_connect(ctx.design, grid="top", layers="M2 M5")
    ord.add_pdn_connect(ctx.design, grid="top", layers="M5 M6")
    for name, orient in [
        ("CORE_macro_grid_1", "R0 R180 MX MY"),
        ("CORE_macro_grid_2", "R90 R270 MXR90 MYR90"),
    ]:
        ord.define_pdn_grid(
            ctx.design,
            name=name,
            voltage_domains="CORE",
            macro=True,
            orient=orient,
            halo=[2.0, 2.0, 2.0, 2.0],
            default=True,
        )
        ord.add_pdn_connect(ctx.design, grid=name, layers="M4 M5")


def run_asap7_block_pdn(ctx) -> None:
    add_power_ground_connections(ctx, apply=False)
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="top", voltage_domains="CORE", pins="M5")
    ord.add_pdn_ring(ctx.design, grid="top", layers="M5 M4", widths=[0.12, 0.12], spacings=[0.072], core_offsets=[0.084])
    ord.add_pdn_stripe(ctx.design, grid="top", layer="M1", width=0.018, pitch=0.54, offset=0, followpins=True)
    ord.add_pdn_stripe(ctx.design, grid="top", layer="M2", width=0.018, pitch=0.54, offset=0, followpins=True)
    ord.add_pdn_stripe(
        ctx.design,
        grid="top",
        layer="M5",
        width=0.12,
        spacing=0.072,
        pitch=2.976,
        offset=1.5,
        extend_to_core_ring=True,
    )
    ord.add_pdn_connect(ctx.design, grid="top", layers="M1 M2")
    ord.add_pdn_connect(ctx.design, grid="top", layers="M2 M5")
    ord.add_pdn_connect(ctx.design, grid="top", layers="M4 M5")


def run_asap7_blocks_pdn(ctx) -> None:
    add_power_ground_connections(ctx, apply=False)
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="top", voltage_domains="CORE", pins="M6")
    ord.add_pdn_stripe(ctx.design, grid="top", layer="M1", width=0.018, pitch=0.54, offset=0, followpins=True)
    ord.add_pdn_stripe(ctx.design, grid="top", layer="M2", width=0.018, pitch=0.54, offset=0, followpins=True)
    ord.add_pdn_ring(ctx.design, grid="top", layers="M5 M6", widths=[0.504, 0.544], spacings=[0.096], core_offsets=[0.504])
    ord.add_pdn_stripe(
        ctx.design,
        grid="top",
        layer="M5",
        width=0.12,
        spacing=0.072,
        pitch=2.16,
        offset=1.50,
        extend_to_core_ring=True,
    )
    ord.add_pdn_stripe(
        ctx.design,
        grid="top",
        layer="M6",
        width=0.288,
        spacing=0.096,
        pitch=4.32,
        offset=1.504,
        extend_to_core_ring=True,
    )
    ord.add_pdn_connect(ctx.design, grid="top", layers="M1 M2")
    ord.add_pdn_connect(ctx.design, grid="top", layers="M2 M5")
    ord.add_pdn_connect(ctx.design, grid="top", layers="M5 M6")
    halo_x = float(ctx.env["MACRO_ROWS_HALO_X"])
    halo_y = float(ctx.env["MACRO_ROWS_HALO_Y"])
    ord.define_pdn_grid(
        ctx.design,
        name="ElementGrid",
        voltage_domains="CORE",
        macro=True,
        cells=_macro_master_names(ctx),
        halo=[halo_x, halo_y, halo_x, halo_y],
    )
    ord.add_pdn_connect(ctx.design, grid="ElementGrid", layers="M5 M6")


def run_gf180_uart_block_pdn(ctx, *, include_metal5: bool, macro_cells: str | None = None) -> None:
    add_power_ground_connections(
        ctx,
        power_pins=[
            ("^VDD$", True),
            ("^VDDPE$", False),
            ("^VDDCE$", False),
            ("^VDDP$", False),
            ("^VDDC$", False),
            ("^VNW$", False),
        ],
        ground_pins=[
            ("^VSS$", True),
            ("^VSSE$", False),
            ("^VSSC$", False),
            ("^VPW$", False),
        ],
        apply=False,
    )
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="block", voltage_domains="CORE")
    ord.add_pdn_stripe(ctx.design, grid="block", layer="Metal1", width=0.900, pitch=5.040, offset=0, followpins=True)
    ord.add_pdn_stripe(ctx.design, grid="block", layer="Metal4", width=4.480, spacing=0.56, pitch=44.8, offset=22.4)
    if include_metal5:
        ord.add_pdn_stripe(ctx.design, grid="block", layer="Metal5", width=4.480, pitch=89.6, offset=44.8)
    ord.add_pdn_connect(ctx.design, grid="block", layers="Metal1 Metal4")
    if include_metal5:
        ord.add_pdn_connect(ctx.design, grid="block", layers="Metal4 Metal5")
    if macro_cells is not None:
        ord.define_pdn_grid(
            ctx.design,
            name="BlocksGrid",
            voltage_domains="CORE",
            macro=True,
            cells=macro_cells,
            halo=[2.0, 2.0, 2.0, 2.0],
        )
        ord.add_pdn_connect(ctx.design, grid="BlocksGrid", layers="Metal4 Metal5")


def run_ihp_sg13g2_pdn(ctx) -> None:
    add_power_ground_connections(
        ctx,
        power_pins=[("^VDD$", True), ("^VDDPE$", False), ("^VDDCE$", False)],
        ground_pins=[("^VSS$", True), ("^VSSE$", False)],
    )
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="grid", voltage_domains="CORE", pins="TopMetal1 TopMetal2")
    ord.add_pdn_ring(
        ctx.design,
        grid="grid",
        layers="TopMetal1 TopMetal2",
        widths=[5.0],
        spacings=[2.0],
        core_offsets=[4.5],
        connect_to_pads=True,
    )
    ord.add_pdn_stripe(
        ctx.design,
        grid="grid",
        layer="Metal1",
        width=0.44,
        pitch=7.56,
        offset=0,
        followpins=True,
        extend_to_core_ring=True,
    )
    ord.add_pdn_stripe(
        ctx.design,
        grid="grid",
        layer="TopMetal1",
        width=2.200,
        pitch=75.6,
        offset=13.600,
        extend_to_core_ring=True,
    )
    ord.add_pdn_stripe(
        ctx.design,
        grid="grid",
        layer="TopMetal2",
        width=2.200,
        pitch=75.6,
        offset=13.600,
        extend_to_core_ring=True,
    )
    ord.add_pdn_connect(ctx.design, grid="grid", layers="Metal1 TopMetal1")
    ord.add_pdn_connect(ctx.design, grid="grid", layers="TopMetal1 TopMetal2")


def run_ihp_sg13g2_i2c_gpio_expander_pdn(ctx) -> None:
    _ihp_sg13g2_global_connections(ctx)
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="grid", voltage_domains="CORE", pins="TopMetal1 TopMetal2")
    ord.add_pdn_stripe(
        ctx.design,
        grid="grid",
        layer="Metal1",
        width=0.44,
        pitch=7.56,
        offset=0,
        followpins=True,
        extend_to_core_ring=True,
    )
    ord.add_pdn_ring(
        ctx.design,
        grid="grid",
        layers="Metal5 TopMetal1",
        widths=[8.0],
        spacings=[5.0],
        core_offsets=[4.5],
        connect_to_pads=True,
    )
    ord.add_pdn_stripe(
        ctx.design,
        grid="grid",
        layer="TopMetal1",
        width=4.0,
        pitch=60.0,
        offset=10.0,
        extend_to_core_ring=True,
    )
    ord.add_pdn_stripe(
        ctx.design,
        grid="grid",
        layer="TopMetal2",
        width=4.0,
        pitch=60.0,
        offset=10.0,
        extend_to_core_ring=True,
    )
    ord.add_pdn_connect(ctx.design, grid="grid", layers="Metal1 TopMetal1")
    ord.add_pdn_connect(ctx.design, grid="grid", layers="Metal5 TopMetal1")
    ord.add_pdn_connect(ctx.design, grid="grid", layers="Metal5 TopMetal2")
    ord.add_pdn_connect(ctx.design, grid="grid", layers="TopMetal1 TopMetal2")
    ord.define_pdn_grid(
        ctx.design,
        name="CORE_macro_grid_1",
        voltage_domains="CORE",
        macro=True,
        cells="I2cDeviceCtrl",
        grid_over_boundary=True,
    )
    ord.add_pdn_connect(ctx.design, grid="CORE_macro_grid_1", layers="Metal4 TopMetal1")
    ord.add_pdn_connect(ctx.design, grid="CORE_macro_grid_1", layers="Metal5 TopMetal1")


def run_ihp_sg13g2_i2c_device_ctrl_pdn(ctx) -> None:
    _ihp_sg13g2_global_connections(ctx)
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="grid", voltage_domains="CORE", pins="Metal4 Metal5")
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="Metal1", width=0.44, pitch=7.56, offset=0, followpins=True)
    ord.add_pdn_ring(ctx.design, grid="grid", layers="Metal4 Metal5", widths=[3.0], spacings=[2.0], core_offsets=[4.5])
    ord.add_pdn_stripe(
        ctx.design,
        grid="grid",
        layer="Metal4",
        width=2.0,
        pitch=40.0,
        offset=10.0,
        extend_to_core_ring=True,
    )
    ord.add_pdn_stripe(
        ctx.design,
        grid="grid",
        layer="Metal5",
        width=2.0,
        pitch=40.0,
        offset=10.0,
        extend_to_core_ring=True,
    )
    ord.add_pdn_connect(ctx.design, grid="grid", layers="Metal1 Metal4")
    ord.add_pdn_connect(ctx.design, grid="grid", layers="Metal4 Metal5")


def run_sky130_pdn(ctx, *, followpin_pitch: float) -> None:
    for net_name, pin_pattern, power, ground in [
        ("VDD", "^VDD$", True, False),
        ("VDD", "^VDDPE$", False, False),
        ("VDD", "^VDDCE$", False, False),
        ("VDD", "VPWR", False, False),
        ("VDD", "VPB", False, False),
        ("VSS", "^VSS$", False, True),
        ("VSS", "^VSSE$", False, False),
        ("VSS", "VGND", False, False),
        ("VSS", "VNB", False, False),
    ]:
        ord.add_global_connection(
            ctx.design,
            net_name=net_name,
            inst_pattern=".*",
            pin_pattern=pin_pattern,
            power=power,
            ground=ground,
        )
    ord.global_connect(ctx.design)
    ord.set_voltage_domain(ctx.design, name="CORE", power="VDD", ground="VSS")
    ord.define_pdn_grid(ctx.design, name="grid", voltage_domains="CORE", pins="met5")
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="met1", width=0.48, pitch=followpin_pitch, offset=0, followpins=True)
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="met4", width=1.600, pitch=27.140, offset=13.570)
    ord.add_pdn_stripe(ctx.design, grid="grid", layer="met5", width=1.600, pitch=27.200, offset=13.600)
    ord.add_pdn_connect(ctx.design, grid="grid", layers="met1 met4")
    ord.add_pdn_connect(ctx.design, grid="grid", layers="met4 met5")
    for name, orient in [
        ("CORE_macro_grid_1", "R0 R180 MX MY"),
        ("CORE_macro_grid_2", "R90 R270 MXR90 MYR90"),
    ]:
        ord.define_pdn_grid(
            ctx.design,
            name=name,
            voltage_domains="CORE",
            macro=True,
            orient=orient,
            halo=[2.0, 2.0, 2.0, 2.0],
            default=True,
            grid_over_boundary=True,
        )
        ord.add_pdn_connect(ctx.design, grid=name, layers="met4 met5")


def _master(ctx, name: str):
    master = ctx.tech.getDB().findMaster(name)
    if master is None:
        raise RuntimeError(f"Master {name} not found")
    return master


def _ihp_sg13g2_global_connections(ctx) -> None:
    for net_name, pin_pattern, power, ground in [
        ("VDD", "^VDD$", True, False),
        ("VDD", "^VDDPE$", False, False),
        ("VDD", "^VDDCE$", False, False),
        ("VSS", "^VSS$", False, True),
        ("VSS", "^VSSE$", False, False),
        ("VDD", "VDD!", True, False),
        ("VSS", "VSS!", False, True),
    ]:
        ord.add_global_connection(
            ctx.design,
            net_name=net_name,
            inst_pattern=".*",
            pin_pattern=pin_pattern,
            power=power,
            ground=ground,
        )
    ord.global_connect(ctx.design)


def _ihp_sg13g2_io_pad_instances(ctx) -> list[str]:
    pads = []
    for key in ["IO_NORTH_PINS", "IO_EAST_PINS", "IO_SOUTH_PINS", "IO_WEST_PINS"]:
        pads.extend(ctx.env.get(key, "").split())
    return pads


def _port_direction(ctx, port_name: str) -> str:
    try:
        value = ord.get_property(ctx.design, port_name, "direction", object_type="port", quiet=True)
        if value is not None:
            return str(value)
    except Exception:
        pass
    block = ctx.design.getBlock()
    if block is not None:
        bterm = block.findBTerm(port_name)
        if bterm is not None and hasattr(bterm, "getIoType"):
            return str(bterm.getIoType()).split(".")[-1].lower()
    return ""


def _natural_key(value: str):
    result = []
    for part in re.split(r"(\d+)", value):
        if part == "":
            continue
        result.append(int(part) if part.isdigit() else part)
    return result


def _microns_to_mfg_grid(ctx, value: float, *, allow_zero: bool = False) -> int:
    value = float(value)
    if value < 0 or (value == 0 and not allow_zero):
        kind = "offset" if allow_zero else "pitch"
        raise ValueError(f"Track {kind} must be {'non-negative' if allow_zero else 'positive'}")
    tech = ctx.tech.getDB().getTech()
    dbu = tech.getDbUnitsPerMicron()
    raw = value * dbu
    if tech.hasManufacturingGrid():
        grid = tech.getManufacturingGrid()
        return round(round(raw / grid) * grid)
    return round(raw)


def _macro_master_names(ctx) -> list[str]:
    names = {
        inst.getMaster().getName()
        for inst in ctx.design.getBlock().getInsts()
        if inst.getMaster() is not None and inst.getMaster().isBlock()
    }
    return sorted(names)


def _tap_module():
    try:
        from openroad import tap_py

        return tap_py
    except ImportError:
        pass
    try:
        import tap

        return tap
    except ImportError:
        from openroad import tap

        return tap
