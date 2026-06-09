# Auto-generated Python ORFS config entry.
from pathlib import Path

from orfs.config_proxy import load_config

CONFIG_MK = Path(__file__).with_name("config.mk")


def load(overrides=None):
    return load_config(CONFIG_MK, overrides=overrides)
