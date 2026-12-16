"""Locations of raw firmware and generated references for the build stages."""

import os
from pathlib import Path


REFERENCE_DIR = Path(os.environ.get("XT30_REFERENCE_DIR", Path(__file__).resolve().parent))
OFFICIAL_DIR = Path(os.environ.get("XT30_OFFICIAL_DIR", "H:/Download"))
