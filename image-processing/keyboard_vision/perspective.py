"""Keyboard-only perspective detection and rectification.

This deliberately does not reuse the phone pipeline: a keyboard is treated as a
single planar quadrilateral and is rejected when that evidence is not present.
"""
from __future__ import annotations

from dataclasses import dataclass
import cv2
import numpy as np


class KeyboardPerspectiveError(ValueError):
    pass


@dataclass(frozen=True)
class PerspectiveResult:
    image: np.ndarray
    corners: np.ndarray  # TL, TR, BR, BL in source coordinates
    matrix: np.ndarray
    inverse_matrix: np.ndarray
    score: float


def order_corners(points: np.ndarray) -> np.ndarray:
    pts = np.asarray(points, dtype=np.float32).reshape(4, 2)
    # Sum/difference is stable for a convex, non-self-intersecting quadrilateral.
    ordered = np.empty((4, 2), dtype=np.float32)
    sums, diffs = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    ordered[0], ordered[2] = pts[np.argmin(sums)], pts[np.argmax(sums)]
    ordered[1], ordered[3] = pts[np.argmin(diffs)], pts[np.argmax(diffs)]
    contour = ordered.astype(np.int32).reshape(-1, 1, 2)
    if not cv2.isContourConvex(contour) or abs(cv2.contourArea(contour)) < 1:
        raise KeyboardPerspectiveError("Bốn góc bàn phím không tạo thành tứ giác lồi hợp lệ.")
    return ordered


def _validate(corners: np.ndarray, shape: tuple[int, int]) -> float:
    h, w = shape[:2]
    area = abs(cv2.contourArea(corners.astype(np.float32).reshape(-1, 1, 2)))
    area_ratio = area / float(w * h)
    lengths = np.linalg.norm(corners - np.roll(corners, -1, axis=0), axis=1)
    if area_ratio < 0.08 or min(lengths) < 24:
        raise KeyboardPerspectiveError("Không tìm thấy viền bàn phím đủ lớn và rõ để nắn phối cảnh.")
    # Image-frame contours are common after Canny/morphology.  They carry no
    # evidence that the full camera frame is a keyboard and must not win merely
    # because they have the largest area.
    margin = max(3.0, min(w, h) * 0.015)
    touches_all_edges = (np.any(corners[:, 0] <= margin) and np.any(corners[:, 0] >= w - 1 - margin)
                         and np.any(corners[:, 1] <= margin) and np.any(corners[:, 1] >= h - 1 - margin))
    if area_ratio > 0.90 and touches_all_edges:
        raise KeyboardPerspectiveError("Tứ giác gần như toàn bộ ảnh không đủ bằng chứng để xác định bàn phím.")
    width = (lengths[0] + lengths[2]) / 2
    height = (lengths[1] + lengths[3]) / 2
    ratio = width / max(height, 1)
    if not 1.15 <= ratio <= 8.0:
        raise KeyboardPerspectiveError("Tứ giác tìm được không có tỷ lệ hợp lý của bàn phím.")
    # Prefer a plausible keyboard-sized region rather than monotonically
    # rewarding the largest contour.
    area_score = max(0.0, 1.0 - abs(area_ratio - 0.45) / 0.45)
    ratio_score = max(0.0, 1.0 - abs(ratio - 3.0) / 3.0)
    return float(0.45 * area_score + 0.45 * ratio_score + 0.10 * min(1.0, min(lengths) / max(w, h)))


def rectify_from_corners(image: np.ndarray, corners: np.ndarray) -> PerspectiveResult:
    src = order_corners(corners)
    score = _validate(src, image.shape)
    widths = (np.linalg.norm(src[1] - src[0]), np.linalg.norm(src[2] - src[3]))
    heights = (np.linalg.norm(src[3] - src[0]), np.linalg.norm(src[2] - src[1]))
    out_w, out_h = max(32, round(sum(widths) / 2)), max(32, round(sum(heights) / 2))
    dst = np.array([[0, 0], [out_w - 1, 0], [out_w - 1, out_h - 1], [0, out_h - 1]], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(src, dst)
    inverse = cv2.getPerspectiveTransform(dst, src)
    return PerspectiveResult(cv2.warpPerspective(image, matrix, (out_w, out_h)), src, matrix, inverse, score)


def _select_rectified_candidate(image: np.ndarray, corner_sets, evidence=None) -> PerspectiveResult:
    """Rectify and rank independently proposed ROI quadrilaterals."""
    candidates = []
    for corners in corner_sets:
        try:
            result = rectify_from_corners(image, corners)
            evidence_score = 0.0
            if evidence is not None:
                evidence_score = evidence(result.image)
                if evidence_score is None:
                    continue
            candidates.append((result, result.score + float(evidence_score)))
        except KeyboardPerspectiveError:
            pass
    if not candidates:
        raise KeyboardPerspectiveError("Không xác định được vùng bàn phím và lưới phím đủ đáng tin cậy.")
    return max(candidates, key=lambda item: item[1])[0]


def _edge_quadrilateral_proposals(image: np.ndarray) -> list[np.ndarray]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 45, 150)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8), iterations=2)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    proposals = []
    for contour in contours:
        perimeter = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, .02 * perimeter, True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            proposals.append(approx.reshape(4, 2))
    return proposals


def detect_and_rectify(image: np.ndarray, evidence=None) -> PerspectiveResult:
    """Primary ROI path: a closed keyboard-edge quadrilateral."""
    return _select_rectified_candidate(image, _edge_quadrilateral_proposals(image), evidence)


def key_cluster_quadrilateral_proposals(image: np.ndarray, keys, *, min_cluster_keys: int,
                                        dilation_px: int) -> list[np.ndarray]:
    """Propose ROI only from a spatially connected cluster of key-like boxes.

    It intentionally receives already filtered key candidates.  This prevents a
    minAreaRect over arbitrary image edges or the whole camera frame.
    """
    h, w = image.shape[:2]
    if len(keys) < min_cluster_keys:
        return []
    mask = np.zeros((h, w), dtype=np.uint8)
    points = []
    for key in keys:
        x, y = map(int, key.center)
        if 0 <= x < w and 0 <= y < h:
            cv2.circle(mask, (x, y), 3, 255, -1)
            points.append((x, y))
    if len(points) < min_cluster_keys:
        return []
    kernel = np.ones((dilation_px, dilation_px), dtype=np.uint8)
    labels_count, labels, _, _ = cv2.connectedComponentsWithStats(cv2.dilate(mask, kernel), 8)
    points = np.asarray(points, dtype=np.float32)
    proposals = []
    for label in range(1, labels_count):
        membership = labels[points[:, 1].astype(int), points[:, 0].astype(int)] == label
        cluster = points[membership]
        if len(cluster) < min_cluster_keys:
            continue
        box = cv2.boxPoints(cv2.minAreaRect(cluster)).astype(np.float32)
        # A cluster generated from actual key centres should stay close to the
        # source image.  Strongly out-of-frame boxes are unstable extrapolations.
        if (box[:, 0].min() < -0.05 * w or box[:, 0].max() > 1.05 * w or
                box[:, 1].min() < -0.05 * h or box[:, 1].max() > 1.05 * h):
            continue
        proposals.append(box)
    return proposals


def rectify_from_key_clusters(image: np.ndarray, keys, evidence=None, *, min_cluster_keys: int,
                              dilation_px: int) -> PerspectiveResult:
    proposals = key_cluster_quadrilateral_proposals(
        image, keys, min_cluster_keys=min_cluster_keys, dilation_px=dilation_px)
    return _select_rectified_candidate(image, proposals, evidence)


def rectified_bbox_to_source(bbox: dict, inverse: np.ndarray) -> dict:
    points = np.array([[[bbox['x1'], bbox['y1']], [bbox['x2'], bbox['y1']],
                        [bbox['x2'], bbox['y2']], [bbox['x1'], bbox['y2']]]], dtype=np.float32)
    mapped = cv2.perspectiveTransform(points, inverse)[0]
    return {'x1': int(np.floor(mapped[:, 0].min())), 'y1': int(np.floor(mapped[:, 1].min())),
            'x2': int(np.ceil(mapped[:, 0].max())), 'y2': int(np.ceil(mapped[:, 1].max())),
            'coordinateSpace': 'source'}
