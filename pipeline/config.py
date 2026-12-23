"""Read the settings file (config/pipeline.yaml) and turn the paths into full paths."""
import os
import tempfile
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent     # the main project folder
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "pipeline.yaml"

# Temporary files stay inside the project too. Without this, Python, Spark and Ollama put them on the C drive.
TEMP_DIR = PROJECT_ROOT / "data" / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)
for name in ["TMP", "TEMP", "TMPDIR"]:
    os.environ[name] = str(TEMP_DIR)
tempfile.tempdir = str(TEMP_DIR)


def load_config(path=DEFAULT_CONFIG):
    with open(path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    full_paths = {}
    for name in config["paths"]:
        full_paths[name] = PROJECT_ROOT / config["paths"][name]
    config["paths"] = full_paths
    return config
