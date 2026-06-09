# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2026-2026, The OpenROAD Authors

from __future__ import annotations

import openroad as ord
import odb

from . import common


def run(ctx) -> None:
    common.load(ctx, "6_final.odb", "6_final.sdc")
    ord.extract_parasitics(
        ctx.design,
        ext_model_file=ctx.env["RCX_RULES"],
        max_res=0,
        no_merge_via_res=True,
    )
    write_segment_rc_csv(ctx, ctx.results_dir / "6_segment_rc.csv")


def write_segment_rc_csv(ctx, filename) -> None:
    block = ctx.design.getBlock()
    if block is None:
        raise RuntimeError("write_segment_rc requires a loaded design block")

    filename.parent.mkdir(parents=True, exist_ok=True)
    layers = _routing_layers(ctx)
    dbu_per_micron = _dbu_per_micron(ctx)

    with filename.open("w") as stream:
        stream.write("# routing layers:")
        for layer in layers:
            stream.write(f" {layer.getName()}")
        stream.write("\n")

        for net in block.getNets():
            net_type = _net_type(net)
            if net_type is None or net.getWire() is None:
                continue
            net_name = _full_net_name(net)
            for layer, length_um, resistance, capacitance in _net_segments(net, dbu_per_micron):
                stream.write(
                    f"{net_name},{net_type},{layer},{length_um:.3e},"
                    f"{resistance:.3e},{capacitance:.3e}\n"
                )


def _routing_layers(ctx) -> list:
    tech = ctx.design.getDb().getTech()
    return [layer for layer in tech.getLayers() if layer.getRoutingLevel() != 0]


def _dbu_per_micron(ctx) -> float:
    db = ctx.design.getDb()
    if hasattr(db, "getDbuPerMicron"):
        return float(db.getDbuPerMicron())
    block = ctx.design.getBlock()
    if block is not None and hasattr(block, "getDbUnitsPerMicron"):
        return float(block.getDbUnitsPerMicron())
    raise RuntimeError("Unable to determine DBU per micron")


def _net_type(net) -> str | None:
    sig_type = str(net.getSigType())
    if sig_type == "CLOCK":
        return "clock"
    if sig_type == "SIGNAL":
        return "signal"
    return None


def _full_net_name(net) -> str:
    return str(net.getName()).replace(r"\[", "[").replace(r"\]", "]")


def _net_segments(net, dbu_per_micron: float):
    wire = net.getWire()
    seen_shape_ids: set[int] = set()
    for rseg in net.getRSegs():
        shape_id = int(rseg.getShapeId())
        shape = odb.dbShape()
        wire.getShape(shape_id, shape)
        if not shape.isSegment():
            continue
        if shape_id in seen_shape_ids:
            raise RuntimeError(
                f"Could not fetch segment parasitics data: shape {shape_id} "
                f"on net {net.getName()} has multiple rsegs."
            )
        seen_shape_ids.add(shape_id)
        length_um = max(shape.getDX(), shape.getDY()) / dbu_per_micron
        yield (
            shape.getTechLayer().getName(),
            length_um,
            rseg.getResistance(0),
            rseg.getTotalCapacitance(0),
        )
