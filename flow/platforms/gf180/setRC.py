# SPDX-License-Identifier: BSD-3-Clause

from orfs.platform_helpers import (
    metal_option,
    set_layer_rcs,
    set_via_resistances,
    set_wire_rc_layers,
    update_matching_via_resistance,
)


def run(ctx):
    set_layer_rcs(
        ctx,
        [
            ("Metal2", 3.85861e-04, 1.35357e-04),
            ("Metal3", 2.06673e-04, 1.46141e-04),
            ("Metal4", 1.68609e-04, 1.50688e-04),
            ("Metal5", 7.92778e-05, 1.55595e-04),
        ],
    )

    metal = metal_option(ctx)
    if metal == "6":
        set_wire_rc_layers(ctx, signal="Metal2", clock="Metal5")
    elif metal == "5":
        corner = ctx.env.get("CORNER", "")
        if corner == "WC":
            set_via_resistances(ctx, [(f"Via{i}", 16.845) for i in range(1, 5)])
            update_matching_via_resistance(ctx, old=4.5, new=16.845)
        elif corner == "BC":
            set_via_resistances(ctx, [(f"Via{i}", 4.23) for i in range(1, 5)])
            update_matching_via_resistance(ctx, old=4.5, new=4.23)
        set_wire_rc_layers(ctx, signal="Metal2", clock="Metal4")
    elif metal == "4":
        set_wire_rc_layers(ctx, signal="Metal2", clock="Metal3")
    elif metal in {"3", "2"}:
        set_wire_rc_layers(ctx, signal="Metal2", clock="Metal2")
