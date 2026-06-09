from orfs.platform_helpers import make_tracks


def run(ctx):
    make_tracks(
        ctx,
        [
            ("li1", 0.23, 0.46, 0.17, 0.34),
            ("met1", 0.17, 0.34, 0.17, 0.34),
            ("met2", 0.23, 0.46, 0.23, 0.46),
            ("met3", 0.34, 0.68, 0.34, 0.68),
            ("met4", 0.46, 0.92, 0.46, 0.92),
            ("met5", 1.70, 3.40, 1.70, 3.40),
        ],
    )
