# SPDX-License-Identifier: BSD-3-Clause

from orfs.platform_helpers import set_layer_rcs, set_via_resistances, set_wire_rc_values


def run(ctx):
    set_layer_rcs(
        ctx,
        [
            ("M1", 7.04175e-02, 1.0e-10),
            ("M2", 2.97126e-02, 1.84542e-01),
            ("M3", 3.12872e-02, 1.53955e-01),
            ("M4", 1.80365e-02, 1.89434e-01),
            ("M5", 1.89936e-02, 1.71593e-01),
            ("M6", 1.18797e-02, 1.76146e-01),
            ("M7", 1.25097e-02, 1.47030e-01),
        ],
    )
    set_wire_rc_values(
        ctx,
        signal_resistance=3.23151e-02,
        signal_capacitance=1.73323e-01,
        clock_resistance=5.13971e-02,
        clock_capacitance=1.44549e-01,
    )
    set_via_resistances(
        ctx,
        [
            ("V1", 1.72e-02),
            ("V2", 1.72e-02),
            ("V3", 1.72e-02),
            ("V4", 1.18e-02),
            ("V5", 1.18e-02),
            ("V6", 8.20e-03),
            ("V7", 8.20e-03),
            ("V8", 6.30e-03),
        ],
    )
