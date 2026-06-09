# SPDX-License-Identifier: BSD-3-Clause

from orfs.platform_helpers import set_layer_rcs, set_wire_rc_layers


def run(ctx):
    # Liberty units are fF,kOhm.  These values mirror setRC.tcl and are
    # applied through the OpenROAD Python command facade.
    set_layer_rcs(
        ctx,
        [
            ("metal1", 5.4286e-03, 7.41819e-02),
            ("metal2", 3.70635e-03, 8.33611e-02),
            ("metal3", 3.57728e-03, 1.03981e-01),
            ("metal4", 1.47397e-03, 1.19150e-01),
            ("metal5", 1.49065e-03, 1.09256e-01),
            ("metal6", 1.50265e-03, 1.14168e-01),
            ("metal7", 2.64082e-04, 1.17491e-01),
            ("metal8", 1.89296e-04, 9.45346e-02),
            ("metal9", 3.42860e-05, 1.06091e-01),
            ("metal10", 3.86540e-05, 7.37095e-01),
        ],
    )
    set_wire_rc_layers(ctx, signal="metal3", clock="metal5")
