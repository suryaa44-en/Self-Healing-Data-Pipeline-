"""Loads the YAML config and resolves paths against the project root."""
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "pipeline.yaml"


def load_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    with open(path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    config["paths"] = {k: PROJECT_ROOT / v for k, v in config["paths"].items()}
    return config
