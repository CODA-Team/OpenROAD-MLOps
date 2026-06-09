from orfs.platform_helpers import apply_macro_wrappers

WRAPPER_AROUND = {
    "gf12_1rf_lg11_w40_all": "gf12_1rf_lg11_w40_all_mod",
    "gf12_1rf_lg6_w22_all": "gf12_1rf_lg6_w22_all_mod",
    "gf12_1rf_lg8_w34_all": "gf12_1rf_lg8_w34_all_mod",
}

WRAPPER_BY = {value: key for key, value in WRAPPER_AROUND.items()}


def run(ctx):
    apply_macro_wrappers(ctx, WRAPPER_AROUND)
