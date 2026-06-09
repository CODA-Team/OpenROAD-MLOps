from orfs.platform_helpers import make_tracks


def run(ctx):
    make_tracks(
        ctx,
        [
            ("Metal1", 0.0, 0.48, 0.0, 0.42),
            ("Metal2", 0.0, 0.48, 0.0, 0.42),
            ("Metal3", 0.0, 0.48, 0.0, 0.42),
            ("Metal4", 0.0, 0.48, 0.0, 0.42),
            ("Metal5", 0.0, 0.48, 0.0, 0.42),
            ("TopMetal1", 1.64, 3.28, 1.64, 3.28),
            ("TopMetal2", 2.0, 4.0, 2.0, 4.0),
        ],
    )
