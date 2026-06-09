# SPDX-License-Identifier: BSD-3-Clause

import openroad as ord

from . import common


def run(ctx) -> None:
    common.load(ctx, "6_final.odb", "6_final.sdc")
    ord.write_cdl(
        ctx.design,
        str(ctx.results_dir / "6_final.cdl"),
        masters=ctx.env.get("CDL_FILE", ""),
    )
