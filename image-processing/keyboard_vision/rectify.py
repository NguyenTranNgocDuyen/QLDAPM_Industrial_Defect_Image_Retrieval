"""Classical OpenCV keyboard-quad proposal and perspective warp helpers.

This is an experiment baseline. A returned quad is a candidate and must be
reviewed; the largest contour can belong to the desk, screen, or image border.
"""
from __future__ import annotations

import cv2
import numpy as np
from numpy.typing import NDArray

from shared_vision.perspective import (
    PerspectiveCorrectionError,
    correct_perspective,
    order_corners,
)


PointArray = NDArray[np.float32]


def order_points(points) -> PointArray:
    """Order four points as TL, TR, BR, BL in image coordinates."""
    return order_corners(np.asarray(points, dtype=np.float32).reshape(4, 2))


def find_corners(
    image: NDArray[np.uint8],
    *,
    max_side: int = 800,
    min_area_ratio: float = 0.2,
) -> tuple[PointArray | None, str]:
    """Propose keyboard corners and report ``approx4``, ``minarearect`` or ``fail``.

    Coordinates are returned in the original image. ``minarearect`` is an
    oriented-rectangle fallback, not a perspective-accurate keyboard boundary.
    """
    if not isinstance(image, np.ndarray) or image.size == 0 or image.ndim != 3:
        return None, "fail"
    if image.shape[2] != 3 or max_side < 1 or not 0 <= min_area_ratio <= 1:
        return None, "fail"

    height, width = image.shape[:2]
    scale = min(1.0, max_side / max(height, width))
    small = cv2.resize(image, None, fx=scale, fy=scale) if scale < 1 else image

    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(gray, 50, 150)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    edges = cv2.dilate(edges, kernel, iterations=2)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)

    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None, "fail"

    contour = max(contours, key=cv2.contourArea)
    small_height, small_width = small.shape[:2]
    if cv2.contourArea(contour) < min_area_ratio * small_height * small_width:
        return None, "fail"

    hull = cv2.convexHull(contour)
    perimeter = cv2.arcLength(hull, True)
    for epsilon_ratio in (0.01, 0.02, 0.03, 0.04, 0.05, 0.07):
        approx = cv2.approxPolyDP(hull, epsilon_ratio * perimeter, True)
        if len(approx) == 4:
            try:
                return order_points(approx.reshape(4, 2)) / scale, "approx4"
            except PerspectiveCorrectionError:
                continue

    rectangle = cv2.boxPoints(cv2.minAreaRect(hull))
    try:
        return order_points(rectangle) / scale, "minarearect"
    except PerspectiveCorrectionError:
        return None, "fail"


def warp(image: NDArray[np.uint8], corners) -> NDArray[np.uint8]:
    """Warp the selected quadrilateral to a front-facing rectangle."""
    return correct_perspective(image, order_points(corners), landscape=True).image


def make_compare(
    image: NDArray[np.uint8], corners, warped: NDArray[np.uint8], *, height: int = 480
) -> NDArray[np.uint8]:
    """Return a side-by-side preview of the candidate quad and its warp."""
    ordered = order_points(corners)
    marked = image.copy()
    polygon = np.round(ordered).astype(np.int32).reshape(-1, 1, 2)
    cv2.polylines(marked, [polygon], True, (0, 255, 0), 3, cv2.LINE_AA)
    for label, point in zip(("TL", "TR", "BR", "BL"), ordered):
        x, y = np.round(point).astype(int)
        cv2.circle(marked, (x, y), 7, (0, 0, 255), -1, cv2.LINE_AA)
        cv2.putText(marked, label, (x + 8, max(y - 8, 18)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.65, (255, 0, 0), 2, cv2.LINE_AA)

    def fit(image_to_fit):
        scale = height / image_to_fit.shape[0]
        width = max(1, int(round(image_to_fit.shape[1] * scale)))
        return cv2.resize(image_to_fit, (width, height))

    return np.hstack((fit(marked), fit(warped)))
