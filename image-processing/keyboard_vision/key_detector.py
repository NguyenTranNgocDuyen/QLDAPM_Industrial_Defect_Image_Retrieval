"""Stage 1 keycap detection on a rectified BGR keyboard image."""
import os
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np

from .pipeline import KeyCandidate

_DEFAULT_WEIGHTS = Path(__file__).resolve().parents[1] / "models" / "keyboard_yolo11n_keys_v1.pt"
_predict_lock = Lock()


def stage1_weights():
    return Path(os.environ.get("KEYBOARD_KEY_WEIGHTS") or _DEFAULT_WEIGHTS).expanduser()


@lru_cache(maxsize=1)
def _load_detector(weights):
    from ultralytics import YOLO

    model = YOLO(str(weights))
    if model.task != "detect" or len(model.names) != 1 or model.names[0] != "key":
        raise ValueError("Stage 1 requires a single-class 'key' detection checkpoint.")
    return model


def detect_keys(image):
    weights = stage1_weights()
    if not weights.is_file():
        raise FileNotFoundError(weights)
    with _predict_lock:
        model = _load_detector(weights)
        result = model.predict(source=image, imgsz=800, conf=0.30, iou=0.40, verbose=False)[0]
        boxes = result.boxes.cpu().numpy()

    height, width = image.shape[:2]
    keys = []
    for coords, confidence in zip(boxes.xyxy, boxes.conf):
        x1, y1 = np.floor(np.clip(coords[:2], 0, (width, height))).astype(int)
        x2, y2 = np.ceil(np.clip(coords[2:], 0, (width, height))).astype(int)
        if x2 > x1 and y2 > y1:
            keys.append(KeyCandidate(int(x1), int(y1), int(x2-x1), int(y2-y1), 0.0, float(confidence)))
    return keys
