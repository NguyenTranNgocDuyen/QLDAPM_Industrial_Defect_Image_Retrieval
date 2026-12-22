"""Shared Model 1 inference defaults used by the CLI and API."""
from pathlib import Path

DEFAULT_WEIGHTS = Path(__file__).resolve().parent / "weights" / "model1_keyboard_rectification.pt"
DEFAULT_PROFILE = "ab_run800_staging"
CONFIDENCE = 0.70
IMGSZ = 640
RETINA_MASKS = True
OPENCV_FALLBACK_ENV = "KEYBOARD_QUAD_OPENCV_FALLBACK"
OPENCV_FALLBACK_DEFAULT = True
