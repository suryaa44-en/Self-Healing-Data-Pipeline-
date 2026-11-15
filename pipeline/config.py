"""Read the settings file (config/pipeline.yaml) and turn the paths into full paths."""
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent     # the main project folder
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "pipeline.yaml"


def load_config(path=DEFAULT_CONFIG):
    with open(path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    full_paths = {}
    for name in config["paths"]:
        full_paths[name] = PROJECT_ROOT / config["paths"][name]
    config["paths"] = full_paths
    return config
