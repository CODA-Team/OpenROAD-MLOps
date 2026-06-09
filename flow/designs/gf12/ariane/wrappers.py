from orfs.platform_helpers import apply_macro_wrappers

WRAPPER_AROUND = {
    "gf12lp_1rf_lg8_w64_byte": "gf12lp_1rf_lg8_w64_byte_mod",
}

WRAPPER_BY = {value: key for key, value in WRAPPER_AROUND.items()}


def run(ctx):
    apply_macro_wrappers(ctx, WRAPPER_AROUND)
