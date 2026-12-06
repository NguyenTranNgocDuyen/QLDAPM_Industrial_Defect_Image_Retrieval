import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import numpy as np
from types import SimpleNamespace as NS
from keyboard_vision.yolo_quad_localizer import YoloKeyboardQuadLocalizer, quad_from_polygon, make_localizer, quad_localizer_state
from keyboard_vision.quad_localizer import KeyboardQuadLocalizer


def _poly(corners, n=40):
    """Dense, slightly noisy polygon along the quad edges, like a real mask outline."""
    pts = []
    for i in range(4):
        a, b = np.array(corners[i], float), np.array(corners[(i + 1) % 4], float)
        for t in np.linspace(0, 1, n, endpoint=False):
            pts.append(a + (b - a) * t + np.random.default_rng(i).normal(0, 0.6, 2))
    return np.array(pts, np.float32)


GT = [[120, 90], [520, 120], [480, 390], [90, 340]]


class FakeModel:
    def __init__(self, polys, confs):
        self.polys, self.confs = polys, confs
        self.predict_kwargs = None
    def predict(self, *a, **k):
        self.predict_kwargs = k
        masks = NS(xy=self.polys) if self.polys else None
        boxes = []
        for poly in self.polys:
            pts = np.asarray(poly, np.float32).reshape(-1, 2)
            boxes.append([pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()])
        return [NS(masks=masks, boxes=NS(conf=np.array(self.confs), xyxy=np.asarray(boxes).reshape(-1, 4)))]


def test_polygon_to_four_ordered_corners():
    q = quad_from_polygon(_poly(GT), (480, 640, 3))
    assert q is not None and np.linalg.norm(q - np.array(GT), axis=1).max() < 6


def test_triangle_like_mask_is_rejected():
    assert quad_from_polygon([[10, 10], [300, 20], [150, 300]], (480, 640, 3)) is None


def test_localizer_rejects_multiple_eligible_candidates():
    small = _poly([[10, 10], [60, 10], [60, 50], [10, 50]])
    r = YoloKeyboardQuadLocalizer(model=FakeModel([small, _poly(GT)], [0.4, 0.9]), conf=0.35).localize(
        np.zeros((480, 640, 3), np.uint8))
    assert r.status == "insufficient_evidence"
    assert r.reasons == ["multiple_keyboard_candidates"]
    assert r.scores["candidate_count"] == 2


def test_multiple_candidates_reject_before_malformed_masks_can_fallback():
    from keyboard_vision.quad_localizer import KeyboardQuad

    polygon = _poly(GT)
    prediction = NS(masks=NS(xy=[polygon]),
                    boxes=NS(conf=np.asarray([0.9, 0.8]),
                             xyxy=np.asarray([[90, 90, 520, 390], [100, 100, 500, 380]])))

    class Model:
        def predict(self, *args, **kwargs):
            return [prediction]

    class Fallback:
        called = False
        def localize(self, image):
            self.called = True
            return KeyboardQuad("insufficient_evidence", None, 0.0, ["baseline"])

    fallback = Fallback()
    result = YoloKeyboardQuadLocalizer(model=Model(), fallback=fallback).localize(
        np.zeros((480, 640, 3), np.uint8))
    assert result.reasons == ["multiple_keyboard_candidates"]
    assert fallback.called is False


def test_localizer_does_not_try_another_mask_when_top_candidate_is_invalid():
    invalid_top = [[10, 10], [300, 20], [150, 300]]
    model = FakeModel([invalid_top, _poly(GT)], [0.95, 0.8])
    r = YoloKeyboardQuadLocalizer(model=model).localize(np.zeros((480, 640, 3), np.uint8))
    assert r.status == "insufficient_evidence"
    assert r.reasons == ["multiple_keyboard_candidates"]
    assert r.scores["candidate_count"] == 2


def test_single_candidate_uses_shared_inference_defaults_and_warps():
    model = FakeModel([_poly(GT)], [0.91])
    image = np.random.default_rng(42).integers(0, 256, (480, 640, 3), dtype=np.uint8)
    localizer = YoloKeyboardQuadLocalizer(model=model)
    quad = localizer.localize(image)
    assert quad.detected, quad.reasons
    assert quad.rectified_image is not None and quad.transform_matrix is not None
    assert model.predict_kwargs["conf"] == 0.70
    assert model.predict_kwargs["imgsz"] == 640
    assert model.predict_kwargs["retina_masks"] is True
    assert model.predict_kwargs["device"] == "cpu"


def test_cli_and_api_import_the_same_production_defaults():
    from keyboard_vision import keyboard_api, rectify_keyboard
    from keyboard_vision.runtime_config import CONFIDENCE, DEFAULT_PROFILE, DEFAULT_WEIGHTS, IMGSZ, RETINA_MASKS
    from keyboard_vision.yolo_quad_localizer import make_localizer as shared_make_localizer

    assert rectify_keyboard.DEFAULT_WEIGHTS == DEFAULT_WEIGHTS
    assert rectify_keyboard.CONFIDENCE == CONFIDENCE == 0.70
    assert rectify_keyboard.IMGSZ == IMGSZ == 640
    assert DEFAULT_PROFILE == "ab_run800_staging"
    assert DEFAULT_WEIGHTS.name == "model1_keyboard_rectification.pt"
    assert RETINA_MASKS is True
    assert keyboard_api.make_localizer is shared_make_localizer


def test_default_factory_loads_promoted_staging_profile_without_explicit_weights(monkeypatch, tmp_path):
    from keyboard_vision import yolo_quad_localizer as module
    from keyboard_vision.staging_postprocess import PROFILE_NAME
    from keyboard_vision.runtime_config import DEFAULT_PROFILE, IMGSZ

    checkpoint = tmp_path / "promoted.pt"
    checkpoint.write_bytes(b"test checkpoint placeholder")
    monkeypatch.setattr(module, "DEFAULT_WEIGHTS", checkpoint)
    monkeypatch.delenv("KEYBOARD_QUAD_PROFILE", raising=False)
    monkeypatch.delenv("KEYBOARD_QUAD_WEIGHTS", raising=False)
    monkeypatch.setenv("KEYBOARD_QUAD_OPENCV_FALLBACK", "1")

    class FakeLocalizer:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    monkeypatch.setattr(module, "YoloKeyboardQuadLocalizer", FakeLocalizer)
    module.make_localizer.cache_clear()
    try:
        localizer = module.make_localizer()
        assert DEFAULT_PROFILE == PROFILE_NAME
        assert localizer.kwargs["profile"] == PROFILE_NAME
        assert localizer.kwargs["weights"] == checkpoint
        assert localizer.kwargs["imgsz"] == IMGSZ == 640
        assert localizer.kwargs["predict_conf"] == 0.25
        assert localizer.kwargs["fallback"] is None
    finally:
        module.make_localizer.cache_clear()


def test_single_candidate_guard_rejection_never_uses_opencv_fallback():
    class Fallback:
        called = False
        def localize(self, image):
            self.called = True
            raise AssertionError("a single candidate rejected by quality guard must not fall back")

    fallback = Fallback()
    model = FakeModel([_poly(GT)], [0.91])
    quad = YoloKeyboardQuadLocalizer(model=model, fallback=fallback).localize(
        np.zeros((480, 640, 3), np.uint8))
    assert quad.status == "insufficient_evidence"
    assert quad.reasons == ["corner_blurry_or_occluded"]
    assert fallback.called is False


def test_zero_eligible_candidates_may_use_opencv_fallback():
    from keyboard_vision.quad_localizer import KeyboardQuad

    class Fallback:
        called = False
        def localize(self, image):
            self.called = True
            return KeyboardQuad("insufficient_evidence", None, 0.0, ["baseline_no_quad"],
                                {"source": "opencv"})

    fallback = Fallback()
    quad = YoloKeyboardQuadLocalizer(model=FakeModel([], []), fallback=fallback).localize(
        np.zeros((100, 120, 3), np.uint8))
    assert fallback.called is True
    assert quad.reasons == ["baseline_no_quad"]
    assert quad.scores["source"] == "opencv_fallback"
    assert quad.scores["yolo_reason"] == "no_keyboard_detection"


def test_inference_error_may_use_opencv_fallback():
    from keyboard_vision.quad_localizer import KeyboardQuad

    class BrokenModel:
        def predict(self, *args, **kwargs):
            raise RuntimeError("synthetic inference failure")

    class Fallback:
        called = False
        def localize(self, image):
            self.called = True
            return KeyboardQuad("insufficient_evidence", None, 0.0, ["baseline_no_quad"],
                                {"source": "opencv"})

    fallback = Fallback()
    quad = YoloKeyboardQuadLocalizer(model=BrokenModel(), fallback=fallback).localize(
        np.zeros((100, 120, 3), np.uint8))
    assert fallback.called is True
    assert quad.scores["source"] == "opencv_fallback"
    assert quad.scores["yolo_reason"] == "inference_failed:RuntimeError"


def test_no_mask_without_fallback_is_insufficient_evidence():
    r = YoloKeyboardQuadLocalizer(model=FakeModel([], [])).localize(np.zeros((480, 640, 3), np.uint8))
    assert r.status == "insufficient_evidence" and r.corners is None


def test_missing_weights_fallback_setting_controls_baseline_or_fail_closed(monkeypatch):
    from keyboard_vision.yolo_quad_localizer import OpenCVFallbackLocalizer, UnavailableLocalizer
    monkeypatch.setenv("KEYBOARD_QUAD_PROFILE", "runtime")
    monkeypatch.setenv("KEYBOARD_QUAD_WEIGHTS", "does/not/exist.pt")
    make_localizer.cache_clear()
    monkeypatch.setenv("KEYBOARD_QUAD_OPENCV_FALLBACK", "1")
    assert isinstance(make_localizer(), OpenCVFallbackLocalizer)
    assert quad_localizer_state() == "opencv_contour_baseline"
    make_localizer.cache_clear()
    monkeypatch.setenv("KEYBOARD_QUAD_OPENCV_FALLBACK", "0")
    assert isinstance(make_localizer(), UnavailableLocalizer)
    assert quad_localizer_state() == "yolo_seg_unavailable_without_opencv_fallback"
    make_localizer.cache_clear()


def test_unloadable_checkpoint_respects_fallback_setting(monkeypatch):
    import sys
    from keyboard_vision import yolo_quad_localizer as module
    from keyboard_vision.yolo_quad_localizer import OpenCVFallbackLocalizer, UnavailableLocalizer

    checkpoint = Path(__file__)
    monkeypatch.setenv("KEYBOARD_QUAD_PROFILE", "runtime")
    monkeypatch.setenv("KEYBOARD_QUAD_WEIGHTS", str(checkpoint))

    def broken_loader(_path):
        raise RuntimeError("invalid checkpoint")

    monkeypatch.setitem(sys.modules, "ultralytics", NS(YOLO=broken_loader))
    monkeypatch.setenv("KEYBOARD_QUAD_OPENCV_FALLBACK", "1")
    module.make_localizer.cache_clear()
    assert isinstance(module.make_localizer(), OpenCVFallbackLocalizer)
    assert module.quad_localizer_state() == "opencv_contour_baseline"
    module.make_localizer.cache_clear()
    monkeypatch.setenv("KEYBOARD_QUAD_OPENCV_FALLBACK", "0")
    assert isinstance(module.make_localizer(), UnavailableLocalizer)
    assert module.quad_localizer_state() == "yolo_seg_unavailable_without_opencv_fallback"
    module.make_localizer.cache_clear()


def test_ab_staging_profile_uses_line_fit_guards_and_prediction_floor():
    from keyboard_vision.staging_postprocess import PROFILE_NAME

    poly = _poly(GT)
    model = FakeModel([poly], [0.91])
    image = np.random.default_rng(42).integers(0, 256, (480, 640, 3), dtype=np.uint8)
    localizer = YoloKeyboardQuadLocalizer(
        model=model, conf=0.70, predict_conf=0.25, imgsz=640,
        fallback=None, profile=PROFILE_NAME)
    quad = localizer.localize(image)
    assert model.predict_kwargs["conf"] == 0.25
    assert model.predict_kwargs["imgsz"] == 640
    assert quad.detected, quad.reasons
    assert quad.scores["profile"] == PROFILE_NAME
    assert quad.scores["quad_source"] == "line_fit_huber"
    assert quad.scores["interior_blur"] >= 45
    assert quad.scores["mask_quad_iou"] >= 0.85
    assert quad.rectified_image is not None


def test_ab_staging_scope_rejects_disjoint_secondary_at_half_confidence():
    from keyboard_vision.staging_postprocess import PROFILE_NAME

    primary = _poly(GT)
    secondary = _poly([[5, 5], [55, 5], [55, 45], [5, 45]])
    model = FakeModel([primary, secondary], [0.91, 0.55])
    localizer = YoloKeyboardQuadLocalizer(
        model=model, conf=0.70, predict_conf=0.25, profile=PROFILE_NAME)
    quad = localizer.localize(np.random.default_rng(4).integers(0, 256, (480, 640, 3), dtype=np.uint8))
    assert quad.status == "insufficient_evidence"
    assert quad.reasons == ["multiple_keyboard_candidates"]
    assert quad.scores["secondary_confidences"] == [0.55]


def test_ab_staging_does_not_reject_overlapping_high_confidence_masks():
    from keyboard_vision.staging_postprocess import PROFILE_NAME

    primary = _poly(GT)
    shifted_gt = np.asarray(GT, np.float32) + np.asarray([5, 4], np.float32)
    overlapping = _poly(shifted_gt.tolist())
    model = FakeModel([primary, overlapping], [0.91, 0.82])
    localizer = YoloKeyboardQuadLocalizer(
        model=model, conf=0.70, predict_conf=0.25, profile=PROFILE_NAME)
    image = np.random.default_rng(42).integers(0, 256, (480, 640, 3), dtype=np.uint8)
    quad = localizer.localize(image)
    assert quad.detected, quad.reasons
    assert quad.scores["profile"] == PROFILE_NAME
    assert model.predict_kwargs["conf"] == 0.25


def test_ab_staging_interior_blur_guard_is_separate_from_global_quality():
    from keyboard_vision.staging_postprocess import PROFILE_NAME, build_staging_quad

    quad, warped = build_staging_quad(np.zeros((480, 640, 3), np.uint8), _poly(GT),
                                      [90, 90, 520, 390], 0.9)
    assert quad.status == "insufficient_evidence"
    assert quad.reasons == ["interior_blur_below_45"]
    assert quad.scores["profile"] == PROFILE_NAME
    assert warped is None


def test_ab_staging_mask_quad_guard_rejects_inconsistent_quad(monkeypatch):
    from keyboard_vision import staging_postprocess as sp

    polygon = _poly(GT)
    shifted = np.asarray(GT, np.float32) + np.asarray([[-45, 0], [-45, 0], [-45, 0], [-45, 0]], np.float32)
    monkeypatch.setattr(sp, "method_c_line_fit",
                        lambda points, shape: (shifted, {"quad_source": "line_fit_huber", "fitted_edges": 4}))
    image = np.random.default_rng(42).integers(0, 256, (480, 640, 3), dtype=np.uint8)
    quad, warped = sp.build_staging_quad(image, polygon, [45, 90, 480, 390], 0.9)
    assert quad.status == "insufficient_evidence"
    assert quad.reasons == ["mask_quad_iou_below_0.85"]
    assert quad.scores["mask_quad_iou"] < 0.85
    assert warped is None


def test_ab_staging_min_area_rect_guard_rejects_small_quad(monkeypatch):
    from keyboard_vision import staging_postprocess as sp

    polygon = _poly(GT)
    center = np.mean(np.asarray(GT, np.float32), axis=0)
    small = center + (np.asarray(GT, np.float32) - center) * 0.55
    monkeypatch.setattr(sp, "method_c_line_fit",
                        lambda points, shape: (small, {"quad_source": "line_fit_huber", "fitted_edges": 4}))
    image = np.random.default_rng(42).integers(0, 256, (480, 640, 3), dtype=np.uint8)
    quad, warped = sp.build_staging_quad(image, polygon, [90, 90, 520, 390], 0.9)
    assert quad.status == "insufficient_evidence"
    assert quad.reasons == ["quad_area_inconsistent_with_min_area_rect"]
    assert quad.scores["min_area_rect_ratio"] < 0.50
    assert warped is None


def test_ab_staging_accepts_moderately_oblique_quad_with_expanded_angle_profile(monkeypatch):
    from keyboard_vision import staging_postprocess as sp

    q = np.asarray([[100, 100], [500, 100], [380, 200], [100, 200]], np.float32)
    monkeypatch.setattr(sp, "method_c_line_fit",
                        lambda points, shape: (q, {"quad_source": "line_fit_huber", "fitted_edges": 4}))
    image = np.random.default_rng(31).integers(0, 256, (480, 640, 3), dtype=np.uint8)
    quad, warped = sp.build_staging_quad(image, q, [100, 100, 500, 200], 0.9)
    assert quad.detected, quad.reasons
    assert min(quad.scores["angles_deg"]) < 55.0
    assert max(quad.scores["angles_deg"]) > 125.0
    assert quad.scores["aspect_ratio"] <= 6.0
    assert warped is not None


def test_ab_staging_still_rejects_aspect_above_six(monkeypatch):
    from keyboard_vision import staging_postprocess as sp

    q = np.asarray([[100, 100], [1000, 100], [880, 200], [100, 200]], np.float32)
    monkeypatch.setattr(sp, "method_c_line_fit",
                        lambda points, shape: (q, {"quad_source": "line_fit_huber", "fitted_edges": 4}))
    image = np.random.default_rng(32).integers(0, 256, (600, 1200, 3), dtype=np.uint8)
    quad, warped = sp.build_staging_quad(image, q, [100, 100, 1000, 200], 0.9)
    assert quad.status == "insufficient_evidence"
    assert quad.reasons == ["implausible_rectified_aspect_ratio"]
    assert quad.scores["aspect_ratio"] > 6.0
    assert warped is None


def test_ab_staging_is_fail_closed_when_checkpoint_missing(monkeypatch):
    from keyboard_vision.yolo_quad_localizer import UnavailableLocalizer

    monkeypatch.setenv("KEYBOARD_QUAD_PROFILE", "ab_run800_staging")
    monkeypatch.setenv("KEYBOARD_QUAD_WEIGHTS", "does/not/exist.pt")
    monkeypatch.setenv("KEYBOARD_QUAD_OPENCV_FALLBACK", "1")
    make_localizer.cache_clear()
    localizer = make_localizer()
    assert isinstance(localizer, UnavailableLocalizer)
    assert "weights not found" in localizer.reason
    make_localizer.cache_clear()
