"""Paths and retrieval settings."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("STARDEW_DATA_DIR", str(ROOT / "data"))).resolve()
INDEX_DIR = Path(os.environ.get("STARDEW_INDEX_DIR", str(DATA_DIR / "index"))).resolve()
FRONTEND_DIR = ROOT / "frontend" / "dist"
ALLOW_WRITES = os.environ.get("STARDEW_ALLOW_WRITES", "true").lower() == "true"
CATEGORIES = ("all", "crops", "fishing", "bundles", "gifts")
BM25_K1 = 0.9
BM25_B = 0.4
ORIGINAL_WEIGHT = 1.0
EXPANSION_WEIGHT = 0.35
