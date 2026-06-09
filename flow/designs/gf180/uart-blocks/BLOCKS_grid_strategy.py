from orfs.platform_helpers import run_gf180_uart_block_pdn


def run(ctx):
    run_gf180_uart_block_pdn(ctx, include_metal5=True, macro_cells="uart_rx")
