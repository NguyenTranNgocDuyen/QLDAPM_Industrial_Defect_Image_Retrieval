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
    width = (lengths[0] + lengths[2]) / 2
    height = (lengths[1] + lengths[3]) / 2
    ratio = width / max(height, 1)
    if not 1.15 <= ratio <= 8.0:
        raise KeyboardPerspectiveError("Tứ giác tìm được không có tỷ lệ hợp lý của bàn phím.")
    return float(min(1.0, 0.45 + area_ratio * 1.8 + min(lengths) / max(w, h) * .2))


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


def detect_and_rectify(image: np.ndarray) -> PerspectiveResult:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 45, 150)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8), iterations=2)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        perimeter = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, .02 * perimeter, True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            try:
                result = rectify_from_corners(image, approx.reshape(4, 2))
                candidates.append(result)
            except KeyboardPerspectiveError:
                pass
    if not candidates:
        raise KeyboardPerspectiveError("Không xác định được bốn góc bàn phím đáng tin cậy.")
    return max(candidates, key=lambda item: item.score)


def rectified_bbox_to_source(bbox: dict, inverse: np.ndarray) -> dict:
    points = np.array([[[bbox['x1'], bbox['y1']], [bbox['x2'], bbox['y1']],
                        [bbox['x2'], bbox['y2']], [bbox['x1'], bbox['y2']]]], dtype=np.float32)
    mapped = cv2.perspectiveTransform(points, inverse)[0]
    return {'x1': int(np.floor(mapped[:, 0].min())), 'y1': int(np.floor(mapped[:, 1].min())),
            'x2': int(np.ceil(mapped[:, 0].max())), 'y2': int(np.ceil(mapped[:, 1].max())),
            'coordinateSpace': 'source'}
