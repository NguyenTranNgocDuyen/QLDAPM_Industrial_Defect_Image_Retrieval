"""Keyboard outer-quadrilateral localizer (OpenCV contour baseline, "Model 1").

Input : BGR image.
Output: ``KeyboardQuad`` with four corners in SOURCE-image pixels, ordered
        TL -> TR -> BR -> BL, plus a confidence and human-readable reasons.
When evidence is weak the result has ``status == "insufficient_evidence"`` and
``corners is None`` -- callers must NOT warp in that case.

Only depends on cv2/numpy/shared_vision, never on defect_vision (phone code).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from time import perf_counter

import cv2
import numpy as np

from shared_vision.perspective import PerspectiveCorrectionError, order_corners

from .config import CONFIG

CORNER_LABELS = ("TL", "TR", "BR", "BL")


@dataclass
class KeyboardQuad:
    status: str                      # "detected" | "insufficient_evidence"
    corners: np.ndarray | None       # (4, 2) float32, TL/TR/BR/BL, source pixels
    confidence: float
    reasons: list[str] = field(default_factory=list)
    scores: dict = field(default_factory=dict)   # explainable score parts
    elapsed_ms: float = 0.0
    rectified_image: np.ndarray | None = field(default=None, repr=False)
    transform_matrix: np.ndarray | None = field(default=None, repr=False)

    @property
    def detected(self) -> bool:
        return self.status == "detected" and self.corners is not None


class KeyboardQuadLocalizer:
    """Find the outer keyboard quadrilateral with several mask strategies."""

    def __init__(self, params: dict | None = None):
        self.p = {**CONFIG["quad"], **(params or {})}

    # ------------------------------------------------------------------ public
    def localize(self, image: np.ndarray) -> KeyboardQuad:
        started = perf_counter()
        if not isinstance(image, np.ndarray) or image.ndim != 3 or image.size == 0:
            return self._fail("Ảnh đầu vào không hợp lệ.", started)

        h0, w0 = image.shape[:2]
        scale = min(1.0, self.p["work_max_side"] / max(h0, w0))
        small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else image
        gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        edges = cv2.Canny(gray, self.p["canny_low"], self.p["canny_high"])

        candidates = []
        for name, mask in self._masks(gray, edges):
            candidates += self._quads_from_mask(name, mask, gray.shape)

        scored = []
        for name, quad in candidates:
            s = self._score(quad, edges, gray.shape)
            if s is not None:
                scored.append((s["total"], name, quad, s))

        if not scored:
            return self._fail("Không tìm thấy tứ giác lồi hợp lệ nào giống bàn phím.", started)

        scored.sort(key=lambda t: t[0], reverse=True)
        total, name, quad, parts = scored[0]
        if total < self.p["min_confidence"]:
            return self._fail(
                f"Ứng viên tốt nhất chỉ đạt {total:.2f} < {self.p['min_confidence']:.2f}.", started,
                scores={**parts, "best_source": name})

        # back to source resolution (keep the scale factor!)
        corners = (quad / scale).astype(np.float32)
        corners[:, 0] = np.clip(corners[:, 0], 0, w0 - 1)
        corners[:, 1] = np.clip(corners[:, 1], 0, h0 - 1)
        try:
            corners = order_corners(corners)
        except PerspectiveCorrectionError as exc:
            return self._fail(f"Tứ giác không hợp lệ: {exc}", started)

        return KeyboardQuad("detected", corners, round(float(total), 3), [],
                            {**parts, "best_source": name},
                            (perf_counter() - started) * 1000)

    # ----------------------------------------------------------------- masks
    def _masks(self, gray, edges):
        k = self.p["close_kernel"]
        ker = cv2.getStructuringElement(cv2.MORPH_RECT, (k, k))
        # 1) dense-edge blob: keyboard = region with many key edges
        dense = cv2.dilate(edges, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
        dense = cv2.morphologyEx(dense, cv2.MORPH_CLOSE, ker, iterations=2)
        yield "edge_blob", dense
        # 2) Otsu, both polarities (keyboard darker or lighter than background)
        _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        for pol, m in (("otsu_light", otsu), ("otsu_dark", cv2.bitwise_not(otsu))):
            m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
            m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, ker, iterations=2)
            yield pol, m
        # 3) plain closed Canny outline
        yield "canny_close", cv2.morphologyEx(edges, cv2.MORPH_CLOSE, ker, iterations=2)

    # ----------------------------------------------------------- candidates
    def _quads_from_mask(self, name, mask, shape):
        h, w = shape
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        out = []
        for c in sorted(contours, key=cv2.contourArea, reverse=True)[:6]:
            if cv2.contourArea(c) < self.p["min_area_frac"] * w * h:
                break
            hull = cv2.convexHull(c)
            peri = cv2.arcLength(hull, True)
            for eps in (0.01, 0.02, 0.03, 0.045, 0.06):
                approx = cv2.approxPolyDP(hull, eps * peri, True)
                if len(approx) == 4:
                    out.append((name, approx.reshape(-1, 2).astype(np.float32)))
                    break
        return out

    # -------------------------------------------------------------- scoring
    def _score(self, quad, edges, shape):
        h, w = shape
        try:
            q = order_corners(quad)
        except PerspectiveCorrectionError:
            return None
        area = float(cv2.contourArea(q))
        frac = area / (w * h)
        if not self.p["min_area_frac"] <= frac <= self.p["max_area_frac"]:
            return None

        # touches all four image borders => probably the frame/background, not the keyboard
        m = self.p["border_margin"]
        touch = [q[:, 0].min() <= m, q[:, 0].max() >= w - 1 - m, q[:, 1].min() <= m, q[:, 1].max() >= h - 1 - m]
        if all(touch) and frac > self.p["frame_area_frac"]:
            return None

        # interior angles must be near rectangular even under perspective
        angles = []
        for i in range(4):
            a, b, c = q[i - 1] - q[i], q[(i + 1) % 4] - q[i], None
            cosv = np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)
            angles.append(np.degrees(np.arccos(np.clip(cosv, -1, 1))))
        if min(angles) < self.p["min_angle"] or max(angles) > self.p["max_angle"]:
            return None

        # aspect ratio of the rectified size
        wd = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2
        ht = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
        aspect = max(wd, ht) / max(min(wd, ht), 1e-6)
        if not self.p["min_aspect"] <= aspect <= self.p["max_aspect"]:
            return None

        # texture: keyboards are full of key edges inside, background is not
        poly = np.zeros((h, w), np.uint8)
        cv2.fillConvexPoly(poly, np.round(q).astype(np.int32), 255)
        inner = cv2.erode(poly, np.ones((9, 9), np.uint8))
        ring = cv2.subtract(cv2.dilate(poly, np.ones((31, 31), np.uint8)), poly)
        d_in = float((edges[inner > 0] > 0).mean()) if inner.any() else 0.0
        d_out = float((edges[ring > 0] > 0).mean()) if ring.any() else 0.0
        texture = float(np.clip((d_in - d_out) / max(d_in, 1e-6), 0, 1)) if d_in >= self.p["min_edge_density"] else 0.0
        if d_in < self.p["min_edge_density"]:
            return None

        angle_score = float(1 - np.clip(np.max(np.abs(np.array(angles) - 90)) / 35, 0, 1))
        area_score = float(np.clip(frac / 0.5, 0, 1))
        total = 0.45 * texture + 0.25 * angle_score + 0.30 * area_score
        return {"total": float(total), "texture": round(texture, 3), "angle": round(angle_score, 3),
                "area": round(area_score, 3), "area_frac": round(frac, 3), "aspect": round(float(aspect), 2)}

    def _fail(self, reason, started, scores=None):
        return KeyboardQuad("insufficient_evidence", None, 0.0, [reason], scores or {},
                            (perf_counter() - started) * 1000)


def project_defects_to_source(defects: list[dict], transform_matrix: np.ndarray) -> list[dict]:
    """Map defect bboxes found on the RECTIFIED image back to SOURCE pixels.

    ``transform_matrix`` is ``PerspectiveResult.transform_matrix`` (source -> rectified).
    A rectangle becomes a quadrilateral in the source image; we return its axis-aligned
    bounding box so the existing schema (x1,y1,x2,y2) stays valid.
    """
    inverse = np.linalg.inv(transform_matrix)
    projected = []
    for d in defects:
        b = d["bbox"]
        pts = np.array([[[b["x1"], b["y1"]], [b["x2"], b["y1"]], [b["x2"], b["y2"]], [b["x1"], b["y2"]]]],
                       dtype=np.float64)
        src = cv2.perspectiveTransform(pts, inverse)[0]
        nd = {**d, "bbox": {"x1": int(round(src[:, 0].min())), "y1": int(round(src[:, 1].min())),
                            "x2": int(round(src[:, 0].max())), "y2": int(round(src[:, 1].max())),
                            "coordinateSpace": "source"}}
        projected.append(nd)
    return projected
