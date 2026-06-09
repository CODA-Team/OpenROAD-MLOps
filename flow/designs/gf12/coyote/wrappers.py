from orfs.platform_helpers import apply_macro_wrappers

WRAPPER_AROUND = {
    "gf12_1rf_lg6_w80_bit": "gf12_1rf_lg6_w80_bit_mod",
    "gf12_1rf_lg8_w128_all": "gf12_1rf_lg8_w128_all_mod",
    "gf12_2rf_lg6_w44_bit": "gf12_2rf_lg6_w44_bit_mod",
    "gf12_2rf_lg8_w64_bit": "gf12_2rf_lg8_w64_bit_mod",
}

WRAPPER_BY = {value: key for key, value in WRAPPER_AROUND.items()}


def run(ctx):
    apply_macro_wrappers(ctx, WRAPPER_AROUND)
