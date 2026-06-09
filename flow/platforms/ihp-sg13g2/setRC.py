# SPDX-License-Identifier: BSD-3-Clause

from orfs.platform_helpers import set_layer_rcs, set_via_resistances, set_wire_rc_values


def run(ctx):
    # Correlation result from aes, gcd, ibex, riscv32i, spi.  Metal1 uses a
    # tiny positive capacitance to match the Tcl workaround.
    set_layer_rcs(
        ctx,
        [
            ("Metal1", 8.54576e-03, 1.0e-10),
            ("Metal2", 2.53519e-03, 1.69121e-04),
            ("Metal3", 1.54329e-03, 1.82832e-04),
            ("Metal4", 6.31424e-04, 1.66454e-04),
            ("Metal5", 6.84051e-04, 8.57431e-05),
        ],
    )
    set_wire_rc_values(
        ctx,
        signal_resistance=2.07259e-03,
        signal_capacitance=1.73072e-04,
        clock_resistance=2.48603e-03,
        clock_capacitance=1.44812e-04,
    )
    set_via_resistances(
        ctx,
        [
            ("Via1", 2.0e-3),
            ("Via2", 2.0e-3),
            ("Via3", 2.0e-3),
            ("Via4", 2.0e-3),
            ("TopVia1", 0.4e-3),
            ("TopVia2", 0.22e-3),
        ],
    )
