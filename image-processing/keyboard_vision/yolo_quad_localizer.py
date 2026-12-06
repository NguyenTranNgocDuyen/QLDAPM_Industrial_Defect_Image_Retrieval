"""Shared YOLO-seg localization, quality guards, and perspective validation."""
from __future__ import annotations

import os
import warnings
from functools import lru_cache
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from shared_vision.perspective import PerspectiveCorrectionError, correct_perspective, order_corners

from .config import CONFIG
from .quad_localizer import KeyboardQuad, KeyboardQuadLocalizer
from .runtime_config import (
    CONFIDENCE, DEFAULT_PROFILE, DEFAULT_WEIGHTS, IMGSZ, OPENCV_FALLBACK_DEFAULT,
    OPENCV_FALLBACK_ENV, RETINA_MASKS,
)
from .scope_guard import scope_rejection
from .staging_postprocess import (
    PROFILE_NAME as AB_STAGING_PROFILE, PRIMARY_CONF as AB_PRIMARY_CONF,
    PREDICT_CONF as AB_PREDICT_CONF, SECONDARY_CONF as AB_SECONDARY_CONF,
    SECONDARY_BBOX_IOU_MAX as AB_SECONDARY_BBOX_IOU_MAX,
    bbox_iou as staging_bbox_iou, build_staging_quad,
)


def opencv_fallback_enabled(value: str | bool | None = None) -> bool:
    """Resolve the shared fallback setting; an unset value uses the documented default."""
    if value is None:
        value = os.environ.get(OPENCV_FALLBACK_ENV)
    if value is None:
        return OPENCV_FALLBACK_DEFAULT
    if isinstance(value, bool):
        return value
    return str(value).strip().casefold() not in {"0", "false", "no", "off", "disabled"}


def _interior_angles(q: np.ndarray) -> list[float]:
    angles = []
    for i in range(4):
        a, b = q[i - 1] - q[i], q[(i + 1) % 4] - q[i]
        cosv = float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
        angles.append(float(np.degrees(np.arccos(np.clip(cosv, -1.0, 1.0)))))
    return angles


def quad_from_polygon(poly, shape, params: dict | None = None):
    """Convert a mask outline to an ordered quadrilateral, or return None."""
    p = {**CONFIG["quad"], **(params or {})}
    h, w = shape[:2]
    pts = np.asarray(poly, np.float32).reshape(-1, 2)
    if len(pts) < 4:
        return None
    hull = cv2.convexHull(pts)
    peri = cv2.arcLength(hull, True)
    quad = None
    for eps in (0.01, 0.02, 0.03, 0.045, 0.06, 0.08):
        approx = cv2.approxPolyDP(hull, eps * peri, True)
        if len(approx) == 4:
            quad = approx.reshape(-1, 2).astype(np.float32)
            break
    if quad is None:
        return None
    quad[:, 0] = np.clip(quad[:, 0], 0, w - 1)
    quad[:, 1] = np.clip(quad[:, 1], 0, h - 1)
    try:
        q = order_corners(quad)
    except (PerspectiveCorrectionError, ValueError):
        return None
    area_fraction = float(cv2.contourArea(q)) / max(1, w * h)
    angles = _interior_angles(q)
    if not p["min_area_frac"] <= area_fraction <= p["max_area_frac"]:
        return None
    if min(angles) < p["min_angle"] or max(angles) > p["max_angle"]:
        return None
    return q


def _as_numpy(value):
    if value is None:
        return None
    if hasattr(value, "detach"):
        value = value.detach()
    if hasattr(value, "cpu"):
        value = value.cpu()
    if hasattr(value, "numpy"):
        value = value.numpy()
    return np.asarray(value)


def _reject(reason: str, *, source="yolo_seg", confidence=0.0, scores=None,
            elapsed_ms=0.0, corners=None, multi=False) -> KeyboardQuad:
    details = {"source": source, "reject_rule": reason, "multi": multi}
    if scores:
        details.update(scores)
    if corners is not None:
        details["rejected_corners_tl_tr_br_bl"] = np.asarray(corners).reshape(4, 2).tolist()
    if reason == "multiple_keyboard_candidates":
        details["scope_guard"] = "ambiguous_candidate_count"
    return KeyboardQuad("insufficient_evidence", None, float(confidence), [reason], details, elapsed_ms)


def post_warp_checks(mask_polygon: np.ndarray, source_shape: tuple[int, ...],
                     corners: np.ndarray, warped_shape: tuple[int, ...],
                     transform: np.ndarray) -> tuple[bool, dict]:
    """Run the common mask-fill and rectified-angle checks used by CLI and API."""
    height, width = warped_shape[:2]
    src_mask = np.zeros(source_shape[:2], dtype=np.uint8)
    cv2.fillPoly(src_mask, [np.round(mask_polygon).astype(np.int32)], 255)
    warped_mask = cv2.warpPerspective(src_mask, transform, (width, height), flags=cv2.INTER_NEAREST)
    ys, xs = np.where(warped_mask > 0)
    mask_fill = (float((xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1) /
                       (width * height)) if len(xs) else 0.0)
    mapped = cv2.perspectiveTransform(corners.reshape(1, 4, 2).astype(np.float32), transform)[0]
    edge_lengths = np.linalg.norm(np.roll(mapped, -1, axis=0) - mapped, axis=1)
    angles = _interior_angles(mapped)
    bbox_fill = float((mapped[:, 0].max() - mapped[:, 0].min() + 1) *
                      (mapped[:, 1].max() - mapped[:, 1].min() + 1) / (width * height))
    diagnostics = {"warped_mask_bbox_frame_fraction": round(mask_fill, 4),
                   "warped_quad_bbox_frame_fraction": round(bbox_fill, 4),
                   "warped_quad_angles_deg": [round(v, 2) for v in angles],
                   "warped_edge_lengths_px": [round(float(v), 2) for v in edge_lengths]}
    valid = mask_fill >= 0.90 and bbox_fill >= 0.90 and all(80.0 <= a <= 100.0 for a in angles)
    return valid, diagnostics


def _finish_quad(image: np.ndarray, corners, *, confidence: float, source: str,
                 polygon=None, bbox=None, bbox_area=None, quad_source="opencv_quad"):
    h, w = image.shape[:2]
    base = {"source": source, "quad_source": quad_source, "bbox_xyxy": bbox,
            "model_conf": round(float(confidence), 4), "multi": False}
    try:
        q = order_corners(np.asarray(corners, np.float32).reshape(4, 2))
    except Exception as exc:
        return _reject("quad_not_convex", source=source, confidence=confidence,
                       scores={**base, "detail": type(exc).__name__}), None
    if not np.isfinite(q).all() or not cv2.isContourConvex(q.reshape(-1, 1, 2)) or cv2.contourArea(q) <= 1.0:
        return _reject("quad_not_convex", source=source, confidence=confidence, scores=base), None
    if (q[:, 0].min() < -2 or q[:, 1].min() < -2 or
            q[:, 0].max() > w + 1 or q[:, 1].max() > h + 1):
        return _reject("corner_outside_image", source=source, confidence=confidence,
                       scores=base, corners=q), None
    angles = _interior_angles(q)
    if min(angles) < CONFIG["quad"]["min_angle"] or max(angles) > CONFIG["quad"]["max_angle"]:
        return _reject("implausible_quad_angles", source=source, confidence=confidence,
                       scores={**base, "source_angles_deg": [round(x, 2) for x in angles]}, corners=q), None

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    corner_blur = []
    for x, y in q:
        cx, cy = int(round(float(x))), int(round(float(y)))
        patch = gray[max(0, cy - 10):min(h, cy + 11), max(0, cx - 10):min(w, cx + 11)]
        corner_blur.append(float(cv2.Laplacian(patch, cv2.CV_64F).var()) if patch.size else 0.0)
    base["corner_blur"] = [round(v, 4) for v in corner_blur]
    if min(corner_blur) < float(CONFIG["quality"]["min_blur"]):
        return _reject("corner_blurry_or_occluded", source=source, confidence=confidence,
                       scores=base, corners=q), None

    quad_area = float(cv2.contourArea(q))
    if quad_area < 0.03 * w * h:
        return _reject("quad_area_below_3_percent", source=source, confidence=confidence,
                       scores={**base, "quad_area": quad_area}, corners=q), None
    box_area = float(bbox_area) if bbox_area is not None else quad_area
    area_ratio = quad_area / max(1.0, box_area)
    base.update({"quad_area": quad_area, "bbox_area": box_area, "quad_area_bbox_ratio": area_ratio})
    if not 0.50 <= area_ratio <= 1.10:
        return _reject("quad_area_inconsistent_with_bbox", source=source, confidence=confidence,
                       scores=base, corners=q), None
    edges = np.linalg.norm(np.roll(q, -1, axis=0) - q, axis=1)
    long_side = max((edges[0] + edges[2]) / 2, (edges[1] + edges[3]) / 2)
    short_side = min((edges[0] + edges[2]) / 2, (edges[1] + edges[3]) / 2)
    if short_side <= 1 or not 1.0 <= long_side / short_side <= 4.5:
        return _reject("implausible_rectified_aspect_ratio", source=source, confidence=confidence,
                       scores=base, corners=q), None

    try:
        perspective = correct_perspective(image, q, landscape=True)
    except Exception as exc:
        return _reject(f"perspective_warp_failed:{type(exc).__name__}", source=source,
                       confidence=confidence, scores=base, corners=q), None
    mask_poly = np.asarray(polygon if polygon is not None else q, np.float32).reshape(-1, 2)
    checks_ok, checks = post_warp_checks(mask_poly, image.shape, q,
                                         perspective.image.shape, perspective.transform_matrix)
    base["post_warp_checks"] = checks
    if not checks_ok:
        return _reject("post_warp_geometry_check_failed", source=source, confidence=confidence,
                       scores=base, corners=q), None
    result = KeyboardQuad("detected", q, round(float(confidence), 3), [], base,
                          rectified_image=perspective.image,
                          transform_matrix=perspective.transform_matrix)
    return result, perspective.image


def _baseline_result(image: np.ndarray, fallback: KeyboardQuadLocalizer, reason: str | None = None):
    started = perf_counter()
    try:
        quad = fallback.localize(image)
    except Exception as exc:
        return _reject(f"opencv_fallback_failed:{type(exc).__name__}", source="opencv_fallback",
                       elapsed_ms=(perf_counter() - started) * 1000), None
    if not quad.detected:
        return KeyboardQuad("insufficient_evidence", None, quad.confidence,
                            quad.reasons or ["opencv_fallback_no_quad"],
                            {**quad.scores, "source": "opencv_fallback", "yolo_reason": reason},
                            (perf_counter() - started) * 1000), None
    area = float(cv2.contourArea(np.asarray(quad.corners, np.float32)))
    result, warped = _finish_quad(image, quad.corners, confidence=quad.confidence,
                                  source="opencv_fallback", polygon=quad.corners,
                                  bbox_area=area, quad_source="opencv_contour")
    result.scores["yolo_reason"] = reason
    result.elapsed_ms = (perf_counter() - started) * 1000
    return result, warped


class YoloKeyboardQuadLocalizer:
    """YOLO-seg detector with shared scope, geometry, quality, and warp checks."""

    def __init__(self, model=None, weights=None, conf: float = CONFIDENCE,
                 imgsz: int = IMGSZ, device="cpu",
                 fallback: KeyboardQuadLocalizer | None = None,
                 profile: str = "runtime", predict_conf: float | None = None):
        resolved = Path(weights) if weights is not None else DEFAULT_WEIGHTS
        if model is None:
            if not resolved.is_file():
                raise FileNotFoundError(f"YOLO-seg weights not found: {resolved}")
            from ultralytics import YOLO
            model = YOLO(str(resolved))
        self.model = model
        self.weights = resolved
        self.conf, self.imgsz, self.device = float(conf), int(imgsz), device
        self.fallback = fallback
        self.profile = profile
        self.predict_conf = float(predict_conf if predict_conf is not None else conf)

    def _localize_staging_prediction(self, image, prediction, confs, boxes_xyxy, masks, started):
        primary = np.flatnonzero(np.isfinite(confs) & (confs >= AB_PRIMARY_CONF) & (confs <= 1.0))
        if not len(primary):
            return _reject("no_keyboard_detection", source="yolo_seg", scores={
                "profile": AB_STAGING_PROFILE, "primary_threshold": AB_PRIMARY_CONF,
                "candidate_count": int(len(confs))}, elapsed_ms=(perf_counter() - started) * 1000), None
        # Ultralytics returns detections confidence-sorted, but choose explicitly.
        index = int(primary[np.argmax(confs[primary])])
        boxes = None if boxes_xyxy is None else boxes_xyxy.reshape(-1, 4)
        if boxes is None or index >= len(boxes):
            return _reject("missing_candidate_bbox", source="yolo_seg", confidence=confs[index],
                           scores={"profile": AB_STAGING_PROFILE},
                           elapsed_ms=(perf_counter() - started) * 1000), None
        secondary = []
        for j, score in enumerate(confs):
            if j == index or not np.isfinite(score) or score < AB_SECONDARY_CONF:
                continue
            if j < len(boxes) and staging_bbox_iou(boxes[index], boxes[j]) < AB_SECONDARY_BBOX_IOU_MAX:
                secondary.append(j)
        if secondary:
            return _reject("multiple_keyboard_candidates", source="yolo_seg", confidence=confs[index],
                           scores={"profile": AB_STAGING_PROFILE, "candidate_count": int(len(confs)),
                                   "primary_index": index, "primary_conf": float(confs[index]),
                                   "secondary_indices": secondary,
                                   "secondary_confidences": [float(confs[j]) for j in secondary],
                                   "secondary_rule": f"conf>={AB_SECONDARY_CONF}, bbox_iou<{AB_SECONDARY_BBOX_IOU_MAX}"},
                           elapsed_ms=(perf_counter() - started) * 1000, multi=True), None
        if masks is None or index >= len(masks) or len(masks[index]) < 3:
            return _reject("missing_segmentation_mask", source="yolo_seg", confidence=confs[index],
                           scores={"profile": AB_STAGING_PROFILE, "candidate_count": int(len(confs))},
                           elapsed_ms=(perf_counter() - started) * 1000), None
        quad, warped = build_staging_quad(image, masks[index], boxes[index], float(confs[index]))
        quad.elapsed_ms = (perf_counter() - started) * 1000
        return quad, warped

    def _fallback_or_reject(self, image, reason):
        if self.fallback is not None:
            return _baseline_result(image, self.fallback, reason)
        return _reject(reason, source="yolo_seg"), None

    def localize_with_warp(self, image: np.ndarray, prediction=None):
        started = perf_counter()
        if not isinstance(image, np.ndarray) or image.ndim != 3 or image.size == 0:
            return _reject("invalid_input_image"), None
        try:
            result = prediction if prediction is not None else self.model.predict(
                image, conf=self.predict_conf, imgsz=self.imgsz, device=self.device,
                verbose=False, retina_masks=RETINA_MASKS,
            )[0]
            boxes_obj = getattr(result, "boxes", None)
            raw_conf = _as_numpy(getattr(boxes_obj, "conf", None))
            confs = np.empty((0,), np.float32) if raw_conf is None else raw_conf.reshape(-1).astype(float)
            eligible = np.flatnonzero(np.isfinite(confs) & (confs >= self.conf) & (confs <= 1.0))
        except Exception as exc:
            return self._fallback_or_reject(image, f"inference_failed:{type(exc).__name__}")

        # Keep the legacy scope policy exactly as-is. The staging profile uses
        # its bbox-IoU-aware secondary rule below, so it must bypass this
        # confidence-count-only rejection.
        if self.profile != AB_STAGING_PROFILE:
            scope_reason = scope_rejection(len(eligible))
            if scope_reason:
                return _reject(scope_reason, scores={"candidate_count": int(len(eligible))},
                               elapsed_ms=(perf_counter() - started) * 1000, multi=True), None
            if len(eligible) == 0:
                return self._fallback_or_reject(image, "no_keyboard_detection")

        try:
            masks = getattr(getattr(result, "masks", None), "xy", None)
            if masks is not None and len(masks) != len(confs):
                raise ValueError("YOLO mask and confidence counts differ")
            raw_boxes = _as_numpy(getattr(boxes_obj, "xyxy", None))
            if raw_boxes is not None and len(raw_boxes.reshape(-1, 4)) != len(confs):
                raise ValueError("YOLO box and confidence counts differ")
        except Exception as exc:
            return self._fallback_or_reject(image, f"inference_failed:{type(exc).__name__}")

        if self.profile == AB_STAGING_PROFILE:
            return self._localize_staging_prediction(image, result, confs, raw_boxes, masks, started)

        if len(eligible) == 0:
            return self._fallback_or_reject(image, "no_keyboard_detection")

        index = int(eligible[0])
        if masks is None or index >= len(masks):
            return _reject("missing_segmentation_mask", confidence=confs[index],
                           scores={"candidate_count": 1},
                           elapsed_ms=(perf_counter() - started) * 1000), None
        boxes_xyxy = raw_boxes
        bbox = None
        bbox_area = None
        b = None
        if boxes_xyxy is not None and index < len(boxes_xyxy.reshape(-1, 4)):
            b = boxes_xyxy.reshape(-1, 4)[index].astype(float)
            bbox = [round(float(v), 2) for v in b]
            bbox_area = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
        polygon = np.asarray(masks[index], np.float32).reshape(-1, 2)
        try:
            corners = quad_from_polygon(polygon, image.shape)
            quad_source = "mask_approxPolyDP"
        except Exception:
            corners, quad_source = None, "mask_approxPolyDP"
        if corners is None and len(polygon) >= 3:
            try:
                corners = cv2.boxPoints(cv2.minAreaRect(polygon)).astype(np.float32)
                quad_source = "mask_minAreaRect"
            except Exception:
                corners = None
        if corners is None and b is not None:
            x1, y1, x2, y2 = b
            corners = np.asarray([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], np.float32)
            quad_source = "model_bbox_fallback"
        if corners is None:
            return _reject("invalid_mask_quad", confidence=confs[index],
                           scores={"candidate_count": 1, "bbox_xyxy": bbox},
                           elapsed_ms=(perf_counter() - started) * 1000), None
        quad, warped = _finish_quad(image, corners, confidence=confs[index], source="yolo_seg",
                                    polygon=polygon, bbox=bbox, bbox_area=bbox_area,
                                    quad_source=quad_source)
        quad.elapsed_ms = (perf_counter() - started) * 1000
        if not quad.detected:
            quad.scores["candidate_count"] = 1
        return quad, warped

    def localize(self, image: np.ndarray) -> KeyboardQuad:
        return self.localize_with_warp(image)[0]


class OpenCVFallbackLocalizer:
    """OpenCV-only mode when fallback is enabled but YOLO weights are unavailable."""
    def __init__(self, baseline=None):
        self.baseline = baseline or KeyboardQuadLocalizer()

    def localize_with_warp(self, image):
        return _baseline_result(image, self.baseline, "yolo_weights_unavailable")

    def localize(self, image):
        return self.localize_with_warp(image)[0]


class UnavailableLocalizer:
    """Fail-closed mode when YOLO is unavailable and OpenCV fallback is disabled."""
    def __init__(self, reason):
        self.reason = reason

    def localize_with_warp(self, image):
        return _reject("model_weights_unavailable", scores={"detail": self.reason}), None

    def localize(self, image):
        return self.localize_with_warp(image)[0]


@lru_cache(maxsize=8)
def make_localizer(weights: str | Path | None = None, fallback_setting: str | None = None,
                   profile: str | None = None, imgsz: int | None = None):
    """Resolve common defaults and make missing-weight/fallback behavior explicit."""
    env_weights = os.environ.get("KEYBOARD_QUAD_WEIGHTS")
    resolved = Path(weights or env_weights or DEFAULT_WEIGHTS).expanduser()
    profile = profile or os.environ.get("KEYBOARD_QUAD_PROFILE", DEFAULT_PROFILE)
    if profile not in {"runtime", AB_STAGING_PROFILE}:
        return UnavailableLocalizer(f"Unknown keyboard quad profile: {profile}")
    staging = profile == AB_STAGING_PROFILE
    env_imgsz = os.environ.get("KEYBOARD_QUAD_IMGSZ") if staging else None
    try:
        resolved_imgsz = int(imgsz if imgsz is not None else (env_imgsz or IMGSZ))
    except ValueError:
        return UnavailableLocalizer("KEYBOARD_QUAD_IMGSZ must be an integer (640 or 800).")
    if staging and resolved_imgsz not in {640, 800}:
        return UnavailableLocalizer("A+B staging profile supports KEYBOARD_QUAD_IMGSZ=640 or 800.")
    enabled = opencv_fallback_enabled(fallback_setting)
    if staging:
        # Staging is fail-closed: never silently substitute the OpenCV baseline.
        enabled = False
    baseline = KeyboardQuadLocalizer()
    if not resolved.is_file():
        message = f"YOLO-seg weights not found: {resolved}"
        warnings.warn(message + ("; using OpenCV fallback." if enabled else "; fail-closed."), RuntimeWarning)
        return OpenCVFallbackLocalizer(baseline) if enabled else UnavailableLocalizer(message)
    try:
        if staging:
            return YoloKeyboardQuadLocalizer(
                weights=resolved, conf=AB_PRIMARY_CONF, predict_conf=AB_PREDICT_CONF,
                imgsz=resolved_imgsz, fallback=None, profile=profile)
        return YoloKeyboardQuadLocalizer(weights=resolved, fallback=baseline if enabled else None,
                                         imgsz=resolved_imgsz)
    except Exception as exc:
        message = f"Could not load YOLO-seg checkpoint at {resolved}: {type(exc).__name__}"
        warnings.warn(message + ("; using OpenCV fallback." if enabled else "; fail-closed."), RuntimeWarning)
        return OpenCVFallbackLocalizer(baseline) if enabled else UnavailableLocalizer(message)


def quad_localizer_state() -> str:
    localizer = make_localizer()
    if isinstance(localizer, YoloKeyboardQuadLocalizer):
        if localizer.profile == AB_STAGING_PROFILE:
            return f"yolo_seg_{AB_STAGING_PROFILE}_imgsz{localizer.imgsz}_without_opencv_fallback"
        return "yolo_seg_with_opencv_fallback" if localizer.fallback is not None else "yolo_seg_without_opencv_fallback"
    if isinstance(localizer, OpenCVFallbackLocalizer):
        return "opencv_contour_baseline"
    return "yolo_seg_unavailable_without_opencv_fallback"
