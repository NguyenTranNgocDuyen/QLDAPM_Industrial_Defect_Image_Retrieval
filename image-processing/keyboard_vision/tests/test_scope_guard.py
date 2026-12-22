import sys
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from keyboard_vision import keyboard_api
from keyboard_vision.quad_localizer import KeyboardQuad
from keyboard_vision.rectify_keyboard import localize as rectify_localize
from keyboard_vision.scope_guard import MULTIPLE_KEYBOARD_CANDIDATES, scope_rejection
from keyboard_vision.yolo_quad_localizer import YoloKeyboardQuadLocalizer


class Tensor:
    def __init__(self, value):
        self.value = np.asarray(value)

    def detach(self):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return self.value


class Boxes:
    def __init__(self, conf, xyxy=None):
        self.conf = Tensor(conf)
        self.xyxy = Tensor(xyxy) if xyxy is not None else None

    def __len__(self):
        return len(self.conf.value)


def test_candidate_count_guard_fails_closed_only_for_multiplicity():
    assert scope_rejection(0) is None
    assert scope_rejection(1) is None
    assert scope_rejection(2) == MULTIPLE_KEYBOARD_CANDIDATES


def test_yolo_localizer_rejects_multiple_candidates_without_fallback():
    polygon = np.asarray([[10, 10], [80, 10], [80, 50], [10, 50]], np.float32)
    prediction = NS(
        boxes=Boxes([0.9, 0.8]),
        masks=NS(xy=[polygon, polygon]),
    )

    class Model:
        def predict(self, *args, **kwargs):
            return [prediction]

    class Fallback:
        called = False

        def localize(self, image):
            self.called = True
            raise AssertionError("ambiguous candidates must not reach fallback")

    fallback = Fallback()
    result = YoloKeyboardQuadLocalizer(model=Model(), fallback=fallback).localize(
        np.zeros((100, 120, 3), np.uint8)
    )

    assert result.status == "insufficient_evidence"
    assert result.corners is None
    assert result.reasons == [MULTIPLE_KEYBOARD_CANDIDATES]
    assert result.scores["candidate_count"] == 2
    assert fallback.called is False


def test_cli_localizer_rejects_multiple_candidates_before_warp():
    prediction = NS(
        boxes=Boxes([0.9, 0.8], [[0, 0, 50, 30], [60, 0, 110, 30]]),
        masks=None,
    )

    class Model:
        def predict(self, *args, **kwargs):
            return [prediction]

    result, warped = rectify_localize(
        Model(), np.zeros((100, 120, 3), np.uint8), confidence=0.25, prediction=prediction
    )

    assert result["status"] == "reject"
    assert result["reason"] == MULTIPLE_KEYBOARD_CANDIDATES
    assert result["multi"] is True
    assert warped is None


def test_api_returns_insufficient_evidence_without_rectified_asset(monkeypatch):
    image = np.zeros((80, 100, 3), np.uint8)
    quad = KeyboardQuad(
        "insufficient_evidence", None, 0.0, [MULTIPLE_KEYBOARD_CANDIDATES],
        {"source": "yolo_seg", "scope_guard": "ambiguous_candidate_count", "candidate_count": 2},
    )

    class Localizer:
        def localize(self, _image):
            return quad

    monkeypatch.setattr(keyboard_api, "ROOT", Path("synthetic-scope-guard-fixture"))
    monkeypatch.setattr(Path, "mkdir", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(keyboard_api, "_write_asset", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(keyboard_api, "decode_keyboard_image", lambda _body: image)
    monkeypatch.setattr(keyboard_api, "quality", lambda _image: {"status": "acceptable", "reasons": []})
    monkeypatch.setattr(keyboard_api, "make_localizer", lambda: Localizer())
    monkeypatch.setattr(
        keyboard_api, "correct_perspective",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not warp")),
    )

    response = keyboard_api.analyze(b"synthetic fixture only")

    assert response["status"] == "insufficient_evidence"
    assert response["localization"]["status"] == "insufficient_evidence"
    assert response["localization"]["rejectionReasons"] == [MULTIPLE_KEYBOARD_CANDIDATES]
    assert response["summary"]["reasons"] == [MULTIPLE_KEYBOARD_CANDIDATES]
    assert response["assets"]["rectifiedKeyboardImage"] is None
