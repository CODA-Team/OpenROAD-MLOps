from pathlib import Path

DESIGN_RAMS = {
    "swerv": ["2048x39", "256x34", "64x21"],
    "bp_be_top": ["64x96", "512x64", "64x15"],
    "tinyRocket": ["64x32", "1024x32"],
    "black_parrot": ["64x7", "64x96", "512x64", "256x95", "64x15"],
    "bp_multi_top": ["64x7", "32x64", "64x96", "512x64", "256x96", "64x15"],
    "bp_fe_top": ["64x7", "64x96", "512x64"],
}

RESULTS_DIR = Path("~/import/fakeram/results").expanduser()
FLOW_DIR = Path("~/import/flow/flow/platforms/nangate45").expanduser()


def run(ctx):
    ctx.design_rams = DESIGN_RAMS
    ctx.make_fakeram_links = make_fakeram_links
    ctx.copy_fakeram_results = copy_fakeram_results


def make_fakeram_links(flow_dir: Path = FLOW_DIR) -> None:
    for design, sizes in DESIGN_RAMS.items():
        design_dir = flow_dir / design
        for size in sizes:
            for suffix, source_dir in [(".lib", "lib"), (".lef", "lef")]:
                link = design_dir / f"fakeram45_{size}{suffix}"
                if link.exists() or link.is_symlink():
                    link.unlink()
                link.symlink_to(Path("../../../platforms/nangate45") / source_dir / f"fakeram45_{size}{suffix}")


def copy_fakeram_results(results_dir: Path = RESULTS_DIR, flow_dir: Path = FLOW_DIR) -> None:
    for sizes in DESIGN_RAMS.values():
        for size in sizes:
            stem = f"fakeram45_{size}"
            (flow_dir / "lib" / f"{stem}.lib").write_bytes((results_dir / stem / f"{stem}.lib").read_bytes())
            (flow_dir / "lef" / f"{stem}.lef").write_bytes((results_dir / stem / f"{stem}.lef").read_bytes())
