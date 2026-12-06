"""Detect one keyboard, estimate its four outer corners, and rectify it.

Usage from image-processing/:
  python -m keyboard_vision.rectify_keyboard --input photo.jpg --output outputs/rectified
  python -m keyboard_vision.rectify_keyboard --input photos/ --output outputs/rectified

Each input gets a JSON sidecar with status ``ok`` or ``reject``. A rejected image
never gets a warped output. The detector is segmentation trained for the outer
keyboard assembly (function row and numpad included; screen/palm rest/touchpad excluded).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from shared_vision.perspective import correct_perspective, order_corners
from keyboard_vision.yolo_quad_localizer import (
    YoloKeyboardQuadLocalizer, make_localizer, opencv_fallback_enabled,
    post_warp_checks, quad_from_polygon,
)
from keyboard_vision.quad_localizer import KeyboardQuadLocalizer
from keyboard_vision.runtime_config import CONFIDENCE, DEFAULT_WEIGHTS, IMGSZ
from keyboard_vision.config import CONFIG


EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
def read_image(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        rgb = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def convex_quad(points: np.ndarray) -> bool:
    q = np.asarray(points, dtype=np.float32).reshape(4, 2)
    return bool(np.isfinite(q).all() and cv2.isContourConvex(q.reshape(-1, 1, 2))
                and cv2.contourArea(q) > 1.0)


def reject_result(reason: str, confidence: float | None = None, box=None, corners=None,
                  multi: bool = False) -> dict:
    return {"status": "reject", "reason": reason, "bbox_xyxy": box,
            "confidence": confidence, "corners_tl_tr_br_bl": corners, "multi": multi}


def _post_warp_checks(mask_polygon: np.ndarray, source_shape: tuple[int, ...],
                      corners: np.ndarray, warped_shape: tuple[int, ...],
                      transform: np.ndarray) -> tuple[bool, dict]:
    """Backward-compatible alias for the shared post-warp guard."""
    return post_warp_checks(mask_polygon, source_shape, corners, warped_shape, transform)


def _quad_result(quad) -> dict:
    details = dict(quad.scores)
    bbox = details.get("bbox_xyxy")
    multi = bool(details.get("multi", False))
    if quad.detected:
        return {"status": "ok", "reason": None, "bbox_xyxy": bbox,
                "confidence": float(quad.confidence),
                "corners_tl_tr_br_bl": np.round(quad.corners, 2).tolist(),
                "multi": multi, "quad_source": details.get("quad_source"),
                "post_warp_checks": details.get("post_warp_checks"),
                "localizer_source": details.get("source")}
    result = reject_result(details.get("reject_rule") or
                           (quad.reasons[0] if quad.reasons else "insufficient_evidence"),
                           quad.confidence, bbox,
                           details.get("rejected_corners_tl_tr_br_bl"), multi)
    result["localizer_source"] = details.get("source")
    for key in ("candidate_count", "scope_guard", "corner_blur", "quad_area",
                "bbox_area", "quad_area_bbox_ratio", "post_warp_checks", "detail",
                "yolo_reason"):
        if key in details:
            result[key] = details[key]
    return result


def localize(model, image: np.ndarray,
             confidence: float = CONFIDENCE, prediction=None) -> tuple[dict, np.ndarray | None]:
    """Run the common localizer and guards; retain the CLI's historical return contract."""
    if model is None and prediction is not None:
        model = object()  # prediction-only path used by frozen inference and synthetic fixtures
    fallback = KeyboardQuadLocalizer() if opencv_fallback_enabled() else None
    localizer = YoloKeyboardQuadLocalizer(model=model, conf=confidence, imgsz=IMGSZ,
                                          device="cpu", fallback=fallback)
    quad, warped = localizer.localize_with_warp(image, prediction=prediction)
    return _quad_result(quad), warped


def process(path: Path, output: Path, model) -> dict:
    try:
        image = read_image(path)
        if hasattr(model, "localize_with_warp"):
            quad, warped = model.localize_with_warp(image)
            result = _quad_result(quad)
        else:
            result, warped = localize(model, image)
    except Exception as exc:
        result, warped = reject_result(f"inference_failed:{type(exc).__name__}"), None
    result["input"] = str(path)
    result["image_size_wh"] = None if "image" not in locals() else [int(image.shape[1]), int(image.shape[0])]
    output.mkdir(parents=True, exist_ok=True)
    stem = path.stem
    if warped is not None:
        target = output / f"{stem}_rectified.png"
        if not cv2.imwrite(str(target), warped):
            result = reject_result("could_not_write_rectified_image", result.get("confidence"),
                                   result.get("bbox_xyxy"), result.get("corners_tl_tr_br_bl"),
                                   result.get("multi", False))
        else:
            result["rectified_image"] = str(target)
    sidecar = output / f"{stem}.json"
    sidecar.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Image file or directory (recursive).")
    parser.add_argument("--output", required=True, type=Path, help="Output directory for JSON and accepted warps.")
    parser.add_argument("--weights", type=Path, default=None,
                        help="Checkpoint path; otherwise use KEYBOARD_QUAD_WEIGHTS or shared default.")
    args = parser.parse_args()
    if args.input.is_file():
        files = [args.input]
    elif args.input.is_dir():
        files = sorted(p for p in args.input.rglob("*") if p.is_file() and p.suffix.lower() in EXTENSIONS)
    else:
        parser.error(f"Input does not exist: {args.input}")
    if not files:
        parser.error("No supported images found")
    model = make_localizer(weights=args.weights)
    counts = {"ok": 0, "reject": 0}
    for path in files:
        row = process(path, args.output, model)
        counts[row["status"]] += 1
        print(f"{row['status']}: {path} ({row.get('reason') or 'rectified'})")
    print(json.dumps({"images": len(files), **counts, "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
