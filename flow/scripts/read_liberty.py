# SPDX-License-Identifier: BSD-3-Clause
from orfs import openroad_helpers as oh


def run(ctx):
    return oh.read_liberties(ctx)
