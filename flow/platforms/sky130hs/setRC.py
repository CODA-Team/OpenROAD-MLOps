# SPDX-License-Identifier: BSD-3-Clause

from orfs.platform_helpers import set_layer_rcs, set_via_resistances, set_wire_rc_layers


def run(ctx):
    set_layer_rcs(
        ctx,
        [
            ("li1", 7.176e-02, 1.499e-04),
            ("met1", 8.929e-04, 1.72375e-04),
            ("met2", 8.929e-04, 1.36233e-04),
            ("met3", 1.567e-04, 2.14962e-04),
            ("met4", 1.567e-04, 1.48128e-04),
            ("met5", 1.781e-05, 1.54087e-04),
        ],
    )
    set_via_resistances(
        ctx,
        [
            ("mcon", 9.249146e-3),
            ("via", 4.5e-3),
            ("via2", 3.368786e-3),
            ("via3", 0.376635e-3),
            ("via4", 0.00580e-3),
        ],
    )
    set_wire_rc_layers(ctx, signal="met2", clock="met5")
