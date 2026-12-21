from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import cv2
import numpy as np

from .config import CONFIG


@dataclass
class KeyCandidate:
    x: int; y: int; w: int; h: int; angle: float; confidence: float
    row: int | None = None; column: int | None = None

    @property
    def center(self): return (self.x + self.w / 2, self.y + self.h / 2)


class KeyboardLocalizer(Protocol):
    def localize(self, image: np.ndarray) -> tuple[np.ndarray | None, float, tuple[int, int]]: ...


class KeyDetector(Protocol):
    def detect(self, image: np.ndarray) -> list[KeyCandidate]: ...


class ContourKeyboardLocalizer:
    """Conservative localizer; replaceable without changing the keyboard contract."""
    def localize(self, image):
        h, w = image.shape[:2]
        edges = cv2.Canny(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 60, 160)
        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in contours:
            x, y, cw, ch = cv2.boundingRect(contour)
            ratio = (cw * ch) / float(w * h)
            if ratio > .18 and cw / max(ch, 1) > 1.3: candidates.append((ratio, (x, y, cw, ch)))
        if not candidates: return None, 0.0, (0, 0)
        ratio, (x, y, cw, ch) = max(candidates)
        return image[y:y + ch, x:x + cw].copy(), min(.9, .35 + ratio), (x, y)


class ContourKeyDetector:
    def detect(self, image):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        adaptive = cv2.adaptiveThreshold(cv2.GaussianBlur(gray, (5, 5), 0), 255,
                                         cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 4)
        _, bright = cv2.threshold(gray, CONFIG['grid']['bright_key_threshold'], 255, cv2.THRESH_BINARY)
        h, w = gray.shape

        def candidates(binary, mode):
            contours, _ = cv2.findContours(binary, mode, cv2.CHAIN_APPROX_SIMPLE)
            result = []
            for contour in contours:
                x, y, cw, ch = cv2.boundingRect(contour); area = cw * ch
                if area < CONFIG['keys']['min_area'] or area > h * w * CONFIG['keys']['max_area_fraction']: continue
                if not .45 <= cw / max(ch, 1) <= 4.5 or cw < 12 or ch < 12: continue
                rect = cv2.minAreaRect(contour); angle = rect[-1] + (90 if rect[1][0] < rect[1][1] else 0)
                result.append(KeyCandidate(x, y, cw, ch, angle, .6))
            return result

        # Bright keycaps create clean exterior contours in common laptop and
        # white-keyboard photos.  Keep the adaptive path for dark keycaps and
        # low-contrast keyboards, but give the cleaner exterior boxes priority.
        bright_candidates = candidates(bright, cv2.RETR_EXTERNAL)
        adaptive_candidates = candidates(adaptive, cv2.RETR_LIST)
        # When enough bright exterior contours exist, nested adaptive contours
        # only duplicate or fragment them. Otherwise retain adaptive detection
        # for dark/low-contrast keycaps.
        found = (bright_candidates if len(bright_candidates) >= CONFIG['grid']['min_keys']
                 else bright_candidates + adaptive_candidates)
        found.sort(key=lambda key: key.w * key.h, reverse=True); kept = []
        for key in found:
            if not any(_iou(key, old) > .65 for old in kept): kept.append(key)
        if len(kept) < 4:
            return kept
        widths = np.array([key.w for key in kept], dtype=float)
        heights = np.array([key.h for key in kept], dtype=float)
        areas = widths * heights
        median_width, median_height, median_area = np.median(widths), np.median(heights), np.median(areas)
        limits = CONFIG['keys']
        # A keyboard can contain wide modifiers, but background texture commonly
        # produces boxes far outside the dominant key-size distribution.
        return [key for key in kept if
                limits['min_width_factor'] * median_width <= key.w <= limits['max_width_factor'] * median_width and
                limits['min_height_factor'] * median_height <= key.h <= limits['max_height_factor'] * median_height and
                limits['min_area_factor'] * median_area <= key.w * key.h <= limits['max_area_factor'] * median_area]


def _iou(a, b):
    x1, y1, x2, y2 = max(a.x, b.x), max(a.y, b.y), min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    return inter / max(1, a.w * a.h + b.w * b.h - inter)


def cluster_rows(keys):
    if not keys: return []
    tolerance = max(8, float(np.median([key.h for key in keys])) * CONFIG['keys']['row_tolerance_factor']); rows = []
    for key in sorted(keys, key=lambda value: value.center[1]):
        row = next((row for row in rows if abs(np.median([item.center[1] for item in row]) - key.center[1]) <= tolerance), None)
        (row if row is not None else rows.append([]) or rows[-1]).append(key)
    for row_index, row in enumerate(rows):
        row.sort(key=lambda value: value.center[0])
        for column_index, key in enumerate(row): key.row, key.column = row_index, column_index
    return rows


def validate_grid(rows):
    """Return whether contour candidates form a credible keyboard grid.

    This is deliberately conservative: the baseline must request human review
    instead of converting arbitrary rectangular background texture into defects.
    """
    config = CONFIG['grid']
    keys = [key for row in rows for key in row]
    reasons = []
    if len(keys) < config['min_keys']:
        reasons.append('Không phát hiện đủ phím ứng viên để xác nhận lưới bàn phím.')
    if not config['min_rows'] <= len(rows) <= config['max_rows']:
        reasons.append('Số hàng ứng viên không phù hợp với cấu trúc bàn phím.')
    supported = [row for row in rows if len(row) >= config['min_keys_per_supported_row']]
    if len(supported) < config['min_supported_rows']:
        reasons.append('Không có đủ hàng phím liên tiếp với số lượng phím ổn định.')
    if keys:
        dimensions = np.array([[key.w, key.h] for key in keys], dtype=float)
        median = np.median(dimensions, axis=0)
        # Validate consistency from ordinary keycaps, not wide modifiers such
        # as Shift/Enter/Space. Modifiers remain useful for row evidence.
        standard = dimensions[(dimensions[:, 0] >= .65 * median[0]) & (dimensions[:, 0] <= 1.65 * median[0]) &
                              (dimensions[:, 1] >= .65 * median[1]) & (dimensions[:, 1] <= 1.65 * median[1])]
        measured = standard if len(standard) >= config['min_keys_per_supported_row'] else dimensions
        cv = np.std(measured, axis=0) / np.maximum(np.median(measured, axis=0), 1.0)
        if float(max(cv)) > config['max_dimension_cv']:
            reasons.append('Kích thước vùng ứng viên không đồng đều như các phím trong một lưới.')
    valid_supported_rows = 0
    for row in supported:
        dimensions = np.array([[key.w, key.h] for key in row], dtype=float)
        median_dimensions = np.median(dimensions, axis=0)
        row_cv = np.std(dimensions, axis=0) / np.maximum(median_dimensions, 1.0)
        if float(max(row_cv)) > config['max_row_dimension_cv']:
            continue
        gaps = np.diff([key.center[0] for key in row])
        median_gap = float(np.median(gaps)) if len(gaps) else 0.0
        if median_gap <= 0 or (np.min(gaps) < max(3.0, median_gap * config['min_gap_factor']) or
                               np.max(gaps) > median_gap * config['max_gap_factor']):
            continue
        # minAreaRect orientation over threshold contours is only useful when
        # it agrees locally.  A broad spread indicates merged/nested contours.
        angles = np.array([key.angle for key in row], dtype=float)
        if float(np.ptp(angles)) > config['max_angle_spread_degrees']:
            continue
        valid_supported_rows += 1
    if valid_supported_rows < config['min_supported_rows']:
        reasons.append('Không có đủ hàng phím ổn định sau khi loại các hàng có box chồng lấp, khoảng cách hoặc góc bất thường.')
    score = 0.0
    if not reasons:
        score = min(1.0, len(keys) / 40.0) + min(1.0, len(supported) / 4.0)
    return not reasons, reasons, score


def infer_geometry_defects(rows, origin=(0, 0)):
    """Gate geometry inference behind grid validation."""
    valid, reasons, _ = validate_grid(rows)
    return ([] if not valid else geometry_defects(rows, origin)), reasons

def key_states(rows, origin=(0, 0)):
    """Create states for detected keycaps only when the grid is credible.

    This baseline emits key_ok from observed keycaps. key_missing is inferred
    separately from geometry_defects; key_damaged requires a configured model.
    """
    valid, _, _ = validate_grid(rows)
    if not valid:
        return []

    states = []
    for row in rows:
        for key in row:
            states.append(_key_state("key_ok", key, origin))
    return states

def geometry_defects(rows, origin=(0, 0)):
    defects = []
    for row in rows:
        if len(row) < 4:
            continue
        centers = np.array([key.center[0] for key in row]); gaps = np.diff(centers)
        median_gap = float(np.median(gaps))
        if median_gap <= 0:
            continue
        # This contour baseline has no reliable orientation measurement for
        # individual caps and cannot distinguish modifiers from ordinary keys.
        # It therefore only reports a missing standard slot with strong,
        # internal two-slot evidence; shifted/tilted require a future template
        # or learned key detector.
        for index, gap in enumerate(gaps):
            ratio = gap / median_gap
            if 1.70 <= ratio <= 2.30:
                left, right = row[index], row[index + 1]
                similar_size = max(left.w, right.w) / max(1, min(left.w, right.w)) <= 1.25 and max(left.h, right.h) / max(1, min(left.h, right.h)) <= 1.25
                if similar_size:
                    # A two-step centre gap represents one absent regular key.
                    # Its centre is halfway between the neighbouring key centres;
                    # using a fraction of the gap here shifts the box onto the
                    # left key rather than the empty slot.
                    width = round((left.w + right.w) / 2)
                    height = round((left.h + right.h) / 2)
                    center_x = (left.center[0] + right.center[0]) / 2
                    center_y = (left.center[1] + right.center[1]) / 2
                    pseudo = KeyCandidate(round(center_x - width / 2), round(center_y - height / 2),
                                          width, height, 0, .65, left.row, index + 1)
                    defects.append(_defect('missing_key', pseudo, 'Khoảng trống tương đương một slot chuẩn trong hàng phím ổn định.', origin))
    return defects


def draw_grid_debug(image, rows):
    """Render the accepted contour grid in ROI coordinates for human review."""
    debug = image.copy()
    for row in rows:
        for key in row:
            cv2.rectangle(debug, (key.x, key.y), (key.x + key.w, key.y + key.h), (0, 255, 0), 1)
            cv2.putText(debug, f"{key.row}:{key.column}", (key.x, max(12, key.y - 3)), cv2.FONT_HERSHEY_SIMPLEX, .35, (0, 180, 255), 1)
    return debug

def _key_state(state, key, origin):
    return {
        "state": state,
        "confidence": round(key.confidence, 2),
        "row": key.row,
        "column": key.column,
        "keyLabel": None,
        "bbox": {
            "x1": key.x + origin[0],
            "y1": key.y + origin[1],
            "x2": key.x + key.w + origin[0],
            "y2": key.y + key.h + origin[1],
            "coordinateSpace": "source"
        }
    }

def _defect(kind, key, reason, origin):
    return {'id': f'{kind}-{key.row}-{key.column}', 'type': kind, 'severity': 'moderate' if kind == 'missing_key' else 'minor',
            'confidence': round(key.confidence, 2), 'keyLabel': None, 'row': key.row, 'column': key.column,
            'bbox': {'x1': key.x + origin[0], 'y1': key.y + origin[1], 'x2': key.x + key.w + origin[0],
                     'y2': key.y + key.h + origin[1], 'coordinateSpace': 'source'}, 'reason': reason}


def quality(image):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY); blur = float(cv2.Laplacian(gray, cv2.CV_64F).var()); brightness = float(gray.mean())
    clip = float(((gray < 5) | (gray > 250)).mean()); reasons = []
    if blur < CONFIG['quality']['min_blur']: reasons.append('Ảnh bị mờ, không đủ bằng chứng để kết luận.')
    if not CONFIG['quality']['min_brightness'] <= brightness <= CONFIG['quality']['max_brightness'] or clip > CONFIG['quality']['max_clipping_ratio']:
        reasons.append('Ảnh quá tối/sáng hoặc bị cháy sáng.')
    return {'status': 'acceptable' if not reasons else 'needs_review', 'blurScore': round(blur, 2),
            'brightnessScore': round(brightness, 2), 'perspectiveScore': 0.0, 'reasons': reasons}
