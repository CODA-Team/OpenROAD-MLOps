# SPDX-License-Identifier: BSD-3-Clause

from .. import openroad_helpers as oh


def run(ctx) -> None:
    ctx.design.readDb(ctx.env["ODB_FILE"])
    oh.write_verilog(ctx, ctx.env["VERILOG_FILE"])
