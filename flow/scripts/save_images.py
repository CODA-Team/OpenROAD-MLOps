# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord


def run(ctx):
    ctx.reports_dir.mkdir(parents=True, exist_ok=True)
    ord.save_display_controls(ctx.design)
    try:
        _run(ctx)
    finally:
        ord.restore_display_controls(ctx.design)


def _run(ctx):
    block = ctx.design.getBlock()
    if block is None:
        raise RuntimeError("save_images requires a loaded OpenDB block")
    bbox = block.getBBox()
    resolution = ((bbox.yMax() - bbox.yMin()) / block.getDbUnitsPerMicron()) / 1000.0

    ord.select_marker_category(ctx.design, "DRC")
    ord.clear_highlights(ctx.design, -1)
    ord.clear_selections(ctx.design)
    ord.fit(ctx.design)

    _set_initial_visibility(ctx)

    ord.save_image(ctx.design, ctx.reports_dir / "final_all.webp", resolution=resolution)
    ord.set_display_controls(ctx.design, "Nets/Power", "visible", False)
    ord.set_display_controls(ctx.design, "Nets/Ground", "visible", False)
    ord.save_image(ctx.design, ctx.reports_dir / "final_routing.webp", resolution=resolution)

    ord.set_display_controls(ctx.design, "Shape Types/Routing/*", "visible", False)
    ord.set_display_controls(ctx.design, "Instances/Physical/Fill cell", "visible", False)
    ord.set_display_controls(ctx.design, "Misc/Instances/*", "visible", False)
    ord.save_image(ctx.design, ctx.reports_dir / "final_placement.webp", resolution=resolution)

    if ctx.env.get("PWR_NETS_VOLTAGES", "").strip():
        ord.set_display_controls(ctx.design, "Heat Maps/IR Drop", "visible", True)
        ord.set_heatmap(ctx.design, "IRDrop", "Layer", ctx.env["IR_DROP_LAYER"])
        ord.set_heatmap(ctx.design, "IRDrop", "ShowLegend", 1)
        ord.save_image(ctx.design, ctx.reports_dir / "final_ir_drop.webp", resolution=resolution)
        ord.set_display_controls(ctx.design, "Heat Maps/IR Drop", "visible", False)

    ord.set_display_controls(ctx.design, "Shape Types/Routing/*", "visible", True)
    ord.set_display_controls(ctx.design, "Nets/*", "visible", False)
    ord.set_display_controls(ctx.design, "Nets/Clock", "visible", True)
    ord.set_display_controls(ctx.design, "Instances/*", "visible", False)
    ord.set_display_controls(ctx.design, "Instances/StdCells/Clock tree/*", "visible", True)
    ord.set_display_controls(ctx.design, "Instances/StdCells/Sequential", "visible", True)
    ord.set_display_controls(ctx.design, "Instances/Macro", "visible", True)
    ord.select(ctx.design, name="clk*", type="Inst")
    ord.save_image(ctx.design, ctx.reports_dir / "final_clocks.webp", resolution=resolution)
    ord.clear_selections(ctx.design)

    ord.show_widget(ctx.design, "Clock Tree Viewer")
    for scene in ord.get_scenes(ctx.design):
        for clock_name in ord.get_clocks(ctx.design, "*"):
            sources = ord.get_property(
                ctx.design, clock_name, "sources", object_type="clock", quiet=True
            )
            if not sources:
                continue
            ord.save_clocktree_image(
                ctx.design,
                ctx.reports_dir / f"cts_{clock_name}.webp",
                clock=clock_name,
                width=1024,
                height=1024,
                scene=scene,
            )
            ord.select_clockviewer_clock(ctx.design, clock_name)
            ord.save_image(
                ctx.design,
                ctx.reports_dir / f"cts_{scene}_{clock_name}_layout.webp",
                resolution=resolution,
            )
    ord.hide_widget(ctx.design, "Clock Tree Viewer")

    ord.set_display_controls(ctx.design, "Nets/*", "visible", True)
    ord.set_display_controls(ctx.design, "Nets/Power", "visible", False)
    ord.set_display_controls(ctx.design, "Nets/Ground", "visible", False)
    ord.set_display_controls(ctx.design, "Shape Types/Routing/*", "visible", False)
    ord.set_display_controls(ctx.design, "Instances/*", "visible", True)
    ord.set_display_controls(ctx.design, "Instances/Physical/*", "visible", False)
    for pattern, highlight in (
        ("hold*", 0),
        ("input*", 1),
        ("output*", 1),
        ("repeater*", 3),
        ("fanout*", 3),
        ("load_slew*", 3),
        ("max_cap*", 3),
        ("max_length*", 3),
        ("wire*", 3),
        ("rebuffer*", 4),
        ("split*", 5),
    ):
        ord.select(ctx.design, name=pattern, type="Inst", highlight=highlight)
    ord.save_image(ctx.design, ctx.reports_dir / "final_resizer.webp", resolution=resolution)

    ord.clear_highlights(ctx.design, -1)
    ord.clear_selections(ctx.design)

    ord.set_display_controls(ctx.design, "Instances/*", "visible", True)
    ord.set_display_controls(ctx.design, "Instances/Physical/*", "visible", False)
    ord.set_display_controls(ctx.design, "Nets/*", "visible", False)
    ord.set_display_controls(ctx.design, "Heat Maps/Routing Congestion", "visible", True)
    ord.save_image(ctx.design, ctx.reports_dir / "final_congestion.webp", resolution=resolution)

    ord.set_display_controls(ctx.design, "Heat Maps/Routing Congestion", "visible", False)
    ord.set_display_controls(ctx.design, "Timing Path/*", "visible", True)
    ord.set_display_controls(ctx.design, "Nets/*", "visible", False)
    ord.set_display_controls(ctx.design, "Instances/*", "visible", True)
    ord.set_display_controls(ctx.design, "Shape Types/Routing/*", "visible", False)
    ord.show_worst_path(ctx.design)
    ord.save_image(ctx.design, ctx.reports_dir / "final_worst_path.webp", resolution=resolution)
    ord.set_display_controls(ctx.design, "Timing Path/*", "visible", False)


def _set_initial_visibility(ctx):
    for name, visible in (
        ("*", False),
        ("Layers/*", True),
        ("Nets/*", True),
        ("Instances/*", True),
        ("Shape Types/*", True),
        ("Misc/Instances/*", False),
        ("Misc/Instances/Pins", True),
        ("Misc/Instances/Blockages", True),
        ("Misc/Scale bar", True),
        ("Misc/Highlight selected", True),
        ("Misc/Detailed view", True),
    ):
        ord.set_display_controls(ctx.design, name, "visible", visible)
