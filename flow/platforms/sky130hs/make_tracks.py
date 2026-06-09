from orfs.platform_helpers import make_tracks


def run(ctx):
    make_tracks(
        ctx,
        [
            ("li1", 0.24, 0.48, 0.185, 0.37),
            ("met1", 0.185, 0.37, 0.185, 0.37),
            ("met2", 0.24, 0.48, 0.24, 0.48),
            ("met3", 0.37, 0.74, 0.37, 0.74),
            ("met4", 0.48, 0.96, 0.48, 0.96),
            ("met5", 1.85, 3.33, 1.85, 3.33),
        ],
    )
