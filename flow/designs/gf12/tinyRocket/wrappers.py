from orfs.platform_helpers import apply_macro_wrappers

WRAPPER_AROUND = {
    "gf12_1rf_lg6_w32_all": "gf12_1rf_lg6_w32_all_mod",
    "gf12_1rf_lg6_w32_byte": "gf12_1rf_lg6_w32_byte_mod",
    "gf12_2rf_lg10_w32_bit": "gf12_2rf_lg10_w32_bit_mod",
}

WRAPPER_BY = {value: key for key, value in WRAPPER_AROUND.items()}


def run(ctx):
    apply_macro_wrappers(ctx, WRAPPER_AROUND)
