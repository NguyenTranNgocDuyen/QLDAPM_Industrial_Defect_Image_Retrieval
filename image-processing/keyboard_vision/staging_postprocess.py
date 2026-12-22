"""Promoted Model 1 A+B+Batch C run_800 post-processing profile.

The profile was promoted as the runtime default on 2026-12-06. It remains
fail-closed and does not use the OpenCV fallback.
"""
from __future__ import annotations

import cv2
import numpy as np

from shared_vision.perspective import PerspectiveCorrectionError, correct_perspective, order_corners


PROFILE_NAME = "ab_run800_staging"
PREDICT_CONF = 0.25
PRIMARY_CONF = 0.70
SECONDARY_CONF = 0.50
SECONDARY_BBOX_IOU_MAX = 0.20
MIN_INTERIOR_BLUR = 45.0
MIN_MASK_QUAD_IOU = 0.85
MIN_AREA_FRAC = 0.03
MIN_AREA_RATIO = 0.50
MAX_AREA_RATIO = 1.10
MIN_ANGLE = 35.0
MAX_ANGLE = 145.0
MIN_ASPECT = 1.0
MAX_ASPECT = 6.0


def _intersect_lines(l1, l2):
    p1, d1 = l1
    p2, d2 = l2
    det = float(d1[0] * d2[1] - d1[1] * d2[0])
    if abs(det) < 1e-6:
        return None
    diff = p2 - p1
    t = float(diff[0] * d2[1] - diff[1] * d2[0]) / det
    point = p1 + t * d1
    return point if np.isfinite(point).all() else None


def _greedy_hull_quad(points, shape):
    """Initial four hull corners using greedy least-area-loss vertex removal."""
    pts = np.asarray(points, np.float32).reshape(-1, 2)
    if len(pts) < 4:
        return None
    hull = cv2.convexHull(pts).reshape(-1, 2).astype(np.float64)
    n = len(hull)
    if n < 4:
        return None
    prev = [(i - 1) % n for i in range(n)]
    nxt = [(i + 1) % n for i in range(n)]
    alive = [True] * n
    versions = [0] * n
    heap = []

    def push(i):
        if alive[i]:
            a, b = prev[i], nxt[i]
            v1, v2 = hull[i] - hull[a], hull[b] - hull[a]
            loss = abs(float(v1[0] * v2[1] - v1[1] * v2[0])) / 2.0
            import heapq
            heapq.heappush(heap, (loss, versions[i], i))

    import heapq
    for i in range(n):
        push(i)
    count = n
    while count > 4:
        _, version, i = heapq.heappop(heap)
        if not alive[i] or version != versions[i]:
            continue
        a, b = prev[i], nxt[i]
        alive[i] = False
        nxt[a], prev[b] = b, a
        count -= 1
        versions[a] += 1
        versions[b] += 1
        push(a)
        push(b)
    q = hull[[i for i in range(n) if alive[i]]].astype(np.float32)
    h, w = shape[:2]
    q[:, 0] = np.clip(q[:, 0], 0, w - 1)
    q[:, 1] = np.clip(q[:, 1], 0, h - 1)
    try:
        return order_corners(q)
    except (PerspectiveCorrectionError, ValueError):
        return None


def method_c_line_fit(points, shape):
    """Huber-fit the middle 12–88% of each hull edge and intersect lines."""
    pts = np.asarray(points, np.float32).reshape(-1, 2)
    if len(pts) < 4:
        return None, {"quad_source": "line_fit_too_few_points", "used_fallback": False}
    init = _greedy_hull_quad(pts, shape)
    if init is None:
        try:
            init = order_corners(cv2.boxPoints(cv2.minAreaRect(pts)).astype(np.float32))
        except Exception:
            return None, {"quad_source": "line_fit_no_init", "used_fallback": False}

    dense = []
    for i in range(len(pts)):
        a, b = pts[i].astype(np.float64), pts[(i + 1) % len(pts)].astype(np.float64)
        steps = max(1, int(np.ceil(np.linalg.norm(b - a) / 4.0)))
        dense.extend(a + (b - a) * (s / steps) for s in range(steps))
    edges, buckets = [], [[] for _ in range(4)]
    for i in range(4):
        a = init[i].astype(np.float64)
        delta = init[(i + 1) % 4].astype(np.float64) - a
        length = float(np.linalg.norm(delta))
        if length < 2:
            return init, {"quad_source": "line_fit_degenerate_edge_fallback", "used_fallback": True}
        edges.append((a, delta / length, length))
    for p in dense:
        choices = []
        for i, (a, unit, length) in enumerate(edges):
            rel = p - a
            projection = float(np.dot(rel, unit))
            if projection < .12 * length or projection > .88 * length:
                continue
            dist = abs(float(rel[0] * unit[1] - rel[1] * unit[0]))
            if dist <= max(6.0, .08 * length):
                choices.append((dist, i))
        if choices:
            buckets[min(choices)[1]].append(p)

    lines, fitted = [], 0
    for i, (a, unit, _length) in enumerate(edges):
        if len(buckets[i]) >= 4:
            arr = np.asarray(buckets[i], np.float32).reshape(-1, 1, 2)
            vx, vy, x0, y0 = cv2.fitLine(arr, cv2.DIST_HUBER, 0, .01, .01).reshape(4)
            lines.append((np.array([x0, y0], np.float64), np.array([vx, vy], np.float64)))
            fitted += 1
        else:
            lines.append((a, unit))
    corners = []
    for i in range(4):
        point = _intersect_lines(lines[(i - 1) % 4], lines[i])
        if point is None:
            return init, {"quad_source": "line_fit_parallel_fallback", "used_fallback": True,
                          "fitted_edges": fitted}
        corners.append(point)
    h, w = shape[:2]
    q = np.asarray(corners, np.float32)
    if (q[:, 0].min() < -.5*w or q[:, 0].max() > 1.5*w or
            q[:, 1].min() < -.5*h or q[:, 1].max() > 1.5*h):
        return init, {"quad_source": "line_fit_overshoot_fallback", "used_fallback": True,
                      "fitted_edges": fitted}
    try:
        return order_corners(q), {"quad_source": "line_fit_huber", "used_fallback": False,
                                  "fitted_edges": fitted}
    except (PerspectiveCorrectionError, ValueError):
        return init, {"quad_source": "line_fit_nonconvex_fallback", "used_fallback": True,
                      "fitted_edges": fitted}


def _angles(q):
    values = []
    for i in range(4):
        a, b = q[i - 1] - q[i], q[(i + 1) % 4] - q[i]
        cosv = float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
        values.append(float(np.degrees(np.arccos(np.clip(cosv, -1, 1)))))
    return values


def _poly_mask(poly, shape):
    h, w = shape[:2]
    mask = np.zeros((h, w), np.uint8)
    pts = np.asarray(poly, np.float32).reshape(-1, 2).copy()
    pts[:, 0] = np.clip(pts[:, 0], 0, w - 1)
    pts[:, 1] = np.clip(pts[:, 1], 0, h - 1)
    if len(pts) >= 3:
        cv2.fillPoly(mask, [np.round(pts).astype(np.int32)], 1)
    return mask


def mask_quad_iou(mask_polygon, quad, shape):
    a, b = _poly_mask(mask_polygon, shape), _poly_mask(quad, shape)
    union = int(np.logical_or(a, b).sum())
    return int(np.logical_and(a, b).sum()) / max(1, union)


def interior_blur(image, quad):
    h, w = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    mask = _poly_mask(quad, image.shape)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))
    active = cv2.erode(mask, kernel) > 0
    if int(active.sum()) < 64:
        active = mask > 0
    if not active.any():
        return 0.0
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    return float(np.var(lap[active]))


def min_area_rect_ratio(quad, mask_polygon):
    pts = np.asarray(mask_polygon, np.float32).reshape(-1, 2)
    if len(pts) < 3:
        return None
    rect_area = float(cv2.contourArea(cv2.boxPoints(cv2.minAreaRect(pts)).astype(np.float32)))
    if rect_area <= 1:
        return None
    return float(cv2.contourArea(np.asarray(quad, np.float32))) / rect_area


def bbox_iou(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0., x2-x1) * max(0., y2-y1)
    aa = max(0., a[2]-a[0]) * max(0., a[3]-a[1])
    bb = max(0., b[2]-b[0]) * max(0., b[3]-b[1])
    return inter / max(1e-9, aa + bb - inter)


def build_staging_quad(image, polygon, bbox, confidence):
    """Return (KeyboardQuad, warped image) using the diagnostic A+B profile."""
    # Import locally so the legacy/default profile does not depend on this module.
    from .quad_localizer import KeyboardQuad
    h, w = image.shape[:2]
    q, meta = method_c_line_fit(polygon, image.shape)
    if q is None:
        return KeyboardQuad("insufficient_evidence", None, confidence,
                            ["invalid_mask_quad"], {"source": "yolo_seg", **meta}), None
    q = np.asarray(q, np.float32).reshape(4, 2).copy()
    q[:, 0] = np.clip(q[:, 0], 0, w - 1)
    q[:, 1] = np.clip(q[:, 1], 0, h - 1)
    try:
        q = order_corners(q)
    except (PerspectiveCorrectionError, ValueError):
        return KeyboardQuad("insufficient_evidence", None, confidence,
                            ["quad_not_convex"], {"source": "yolo_seg", **meta}), None
    area = float(cv2.contourArea(q))
    angles = _angles(q)
    ratio = min_area_rect_ratio(q, polygon)
    blur = interior_blur(image, q)
    mq = mask_quad_iou(polygon, q, image.shape)
    edges = np.linalg.norm(np.roll(q, -1, axis=0) - q, axis=1)
    wd = (edges[0] + edges[2]) / 2
    ht = (edges[1] + edges[3]) / 2
    aspect = max(wd, ht) / max(min(wd, ht), 1e-6)
    scores = {"source": "yolo_seg", "quad_source": meta.get("quad_source"),
              "method_c_fitted_edges": meta.get("fitted_edges"), "bbox_xyxy": [float(x) for x in bbox],
              "model_conf": float(confidence), "interior_blur": blur,
              "mask_quad_iou": mq, "min_area_rect_ratio": ratio,
              "quad_area_frac": area / max(1, w*h), "angles_deg": angles,
              "aspect_ratio": float(aspect), "profile": PROFILE_NAME}
    reason = None
    if not np.isfinite(q).all() or not cv2.isContourConvex(q.reshape(-1, 1, 2)) or area <= 1:
        reason = "quad_not_convex"
    elif min(angles) < MIN_ANGLE or max(angles) > MAX_ANGLE:
        reason = "implausible_quad_angles"
    elif area < MIN_AREA_FRAC * w * h:
        reason = "quad_area_below_3_percent"
    elif blur < MIN_INTERIOR_BLUR:
        reason = "interior_blur_below_45"
    elif ratio is None or not MIN_AREA_RATIO <= ratio <= MAX_AREA_RATIO:
        reason = "quad_area_inconsistent_with_min_area_rect"
    elif not MIN_ASPECT <= aspect <= MAX_ASPECT:
        reason = "implausible_rectified_aspect_ratio"
    elif mq < MIN_MASK_QUAD_IOU:
        reason = "mask_quad_iou_below_0.85"
    if reason:
        scores["reject_rule"] = reason
        scores["rejected_corners_tl_tr_br_bl"] = q.tolist()
        return KeyboardQuad("insufficient_evidence", None, confidence, [reason], scores), None
    try:
        persp = correct_perspective(image, q, landscape=True)
    except Exception as exc:
        reason = f"perspective_warp_failed:{type(exc).__name__}"
        scores["reject_rule"] = reason
        return KeyboardQuad("insufficient_evidence", None, confidence, [reason], scores), None
    result = KeyboardQuad("detected", q, round(float(confidence), 3), [], scores,
                          rectified_image=persp.image, transform_matrix=persp.transform_matrix)
    return result, persp.image
