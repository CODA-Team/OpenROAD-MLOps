# Python ORFS Workflow

This page describes the experimental Python ORFS workflow added alongside the
existing Makefile/Tcl flow.  The legacy flow remains the default production
path.  The Python workflow is intended to let users drive OpenROAD stages from
Python while keeping Tcl compatibility during the migration.

## Current Status

- OpenROAD supports both Tcl and Python command execution.
- The Python ORFS runner replaces Makefile stage orchestration with
  `flow/python/orfs_flow.py`.
- OpenROAD flow stages are Python modules under `flow/python/orfs/stages/`.
  They call the OpenROAD Python API exposed through SWIG instead of sourcing
  the old OpenROAD stage Tcl scripts.
- Platform, design, and hook scripts can be selected in Tcl or Python mode
  with `--script-mode auto|tcl|python`.
- Yosys Python support is present but not complete enough to be enabled by
  default.  The Python workflow therefore defaults to the legacy external
  Yosys Tcl subprocess path.
- Direct pyosys remains available for explicit experiments with
  `--yosys-mode pyosys`, but users should not treat it as the default-ready
  synthesis path yet.

Known limitations:

- Direct pyosys has known default-readiness blockers on complex synthesis
  scenarios.  Use it only when explicitly testing or debugging that path.
- `ORFS_SDC_MODE=auto` keeps Tcl-compatible SDC reading.  The pure Python SDC
  reader is a restricted SDC parser, not a general Tcl interpreter.
- The Python config parser supports the ORFS `config.mk` subset used by the
  flow, but it is not a full GNU Make interpreter.
- Tcl hooks remain compatible.  Python hooks are supported with `*_PY`
  variables and must define a synchronous `run(ctx)` function.
- GUI command entry supports Tcl and Python when OpenROAD is built with
  Python and GUI support.

## Build From A Fresh Clone

Clone with submodules and install dependencies as usual:

```sh
git clone --recursive https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts
cd OpenROAD-flow-scripts
sudo ./setup.sh
```

Build local tools.  `BUILD_PYTHON` is normally enabled by default in OpenROAD,
but the explicit CMake flags below make the requirement clear:

```sh
./build_openroad.sh --local --openroad-args "-DBUILD_PYTHON=ON -DBUILD_GUI=ON"
```

After the build, verify that the OpenROAD binary reports Python support:

```sh
tools/install/OpenROAD/bin/openroad -exit
```

The banner should include `+Python`.  If GUI support was built, it should also
include `+GUI`.

## Run The Python Flow

The Python runner is launched from `flow/`:

```sh
cd flow
python3 python/orfs_flow.py finish \
  --design-config designs/nangate45/gcd/config.mk \
  --script-mode python \
  --set WORK_HOME=../orfs_python_gcd
```

This command:

- uses Python instead of Makefile orchestration;
- runs OpenROAD stages through `openroad -python`;
- selects Python platform/design companions where available;
- uses the default Yosys mode, `subprocess`, which runs the existing Yosys Tcl
  scripts through the external `YOSYS_EXE`.

The expected final artifacts are written under:

```text
orfs_python_gcd/results/nangate45/gcd/base/
```

Typical final files are:

```text
6_final.odb
6_final.def
6_final.v
6_final.sdc
6_final.spef
```

List available Python targets with:

```sh
python3 python/orfs_flow.py --list-stages
```

Common targets include `synth`, `floorplan`, `place`, `cts`, `route`,
`finish`, `abstract`, and `cdl`.

## Yosys Modes

The default is intentionally conservative:

```text
ORFS_YOSYS_MODE=subprocess
```

That means synthesis is still performed by the legacy Yosys Tcl scripts using
the external Yosys binary.  This is the recommended mode for users who want to
exercise the Python OpenROAD workflow without taking on direct-pyosys risk.

To explicitly test pyosys compatibility:

```sh
python3 python/orfs_flow.py synth \
  --design-config designs/nangate45/gcd/config.mk \
  --yosys-mode pyosys \
  --set WORK_HOME=../orfs_pyosys_gcd
```

To require the direct pyosys implementation and fail instead of falling back:

```sh
python3 python/orfs_flow.py synth \
  --design-config designs/nangate45/gcd/config.mk \
  --yosys-mode pyosys \
  --set ORFS_YOSYS_DIRECT_MODE=require \
  --set ORFS_YOSYS_ENABLE_EXPERIMENTAL_DIRECT_SYNTH=1 \
  --set WORK_HOME=../orfs_direct_pyosys_gcd
```

Use this direct mode only for development and A/B validation until the
remaining direct-pyosys blockers are resolved or explicitly waived.

## Tcl And Python Script Modes

`--script-mode` controls Tcl/Python companion selection for platform scripts,
design scripts, customization scripts, and hooks:

```text
auto    use a Python companion when one exists, otherwise keep Tcl compatibility
tcl     force Tcl companions
python  require Python companions and fail when one is missing
```

The core Python OpenROAD stages still run as Python modules even when
`--script-mode tcl` is selected.

## GUI Python Console

Build OpenROAD with both GUI and Python support, then open any generated ODB:

```sh
tools/install/OpenROAD/bin/openroad -gui -db orfs_python_gcd/results/nangate45/gcd/base/6_final.odb
```

The GUI command entry can be switched between Tcl and Python.  In Python mode,
commands execute directly as Python and the current OpenROAD objects are
available as:

```python
import openroad as ord
design
tech
tcl("report_design_area")
```

Useful examples:

```python
block = design.getBlock()
block.getName()
len(block.getInsts())
ord.fit(design)
ord.report_design_area(design)
```

## Validation Helpers

Lightweight checks that do not rerun a full design:

```sh
PYTHONPATH=flow/python python3 -m orfs.tools.smoke_test
PYTHONPATH=flow/python python3 -m orfs.tools.workflow_audit
PYTHONPATH=flow/python python3 -m orfs.tools.tcl_bridge_audit --strict
```

After local A/B runs, a stage-deliverable report can combine inventory,
Tcl/Python comparison summaries, and optional direct-pyosys readiness evidence:

```sh
PYTHONPATH=flow/python python3 -m orfs.tools.stage_deliverable_report \
  --curated-summary-list path/to/tcl_python_summary_list.txt \
  --direct-summary-json path/to/yosys_direct_regression.summary.json \
  --strict
```

The direct-pyosys readiness checker expects the complete curated scenario set
by default.  Use `--allow-partial-summary` on `yosys_direct_readiness.py`, or
`--allow-partial-direct-summary` on `stage_deliverable_report.py`, only for
local debug.  `--require-default-ready` is expected to fail while direct-pyosys
blockers are still open.
