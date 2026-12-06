import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import cv2
import numpy as np
from keyboard_vision.quad_localizer import KeyboardQuadLocalizer, project_defects_to_source
from shared_vision.perspective import correct_perspective


def _keyboard_texture(w=500, h=200):
    img = np.full((h, w, 3), 40, np.uint8)
    for r in range(4):
        for c in range(12):
            x, y = 12 + c * 40, 12 + r * 45
            cv2.rectangle(img, (x, y), (x + 32, y + 36), (170, 170, 170), -1)
    return img


def _scene(gt, size=(480, 640)):
    kb = _keyboard_texture()
    h, w = kb.shape[:2]
    src = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float32)
    M = cv2.getPerspectiveTransform(src, np.array(gt, np.float32))
    bg = np.full((*size, 3), 150, np.uint8)
    warped = cv2.warpPerspective(kb, M, (size[1], size[0]))
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), M, (size[1], size[0]))
    return np.where(mask[..., None] > 0, warped, bg)


def test_detects_tilted_keyboard_in_tl_tr_br_bl_order():
    gt = np.array([[120, 90], [520, 120], [480, 390], [90, 340]], np.float32)
    result = KeyboardQuadLocalizer().localize(_scene(gt))
    assert result.detected and result.corners.shape == (4, 2)
    assert np.linalg.norm(result.corners - gt, axis=1).max() < 15
    assert result.corners[0].sum() < result.corners[2].sum()        # TL before BR
    assert result.corners[1][0] > result.corners[0][0]               # TR right of TL


def test_plain_background_is_rejected_not_guessed():
    result = KeyboardQuadLocalizer().localize(np.full((300, 400, 3), 120, np.uint8))
    assert result.status == "insufficient_evidence" and result.corners is None and result.reasons


def test_corners_are_in_source_resolution_for_large_images():
    gt = np.array([[120, 90], [520, 120], [480, 390], [90, 340]], np.float32)
    big = cv2.resize(_scene(gt), None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    result = KeyboardQuadLocalizer().localize(big)
    assert result.detected
    assert np.linalg.norm(result.corners - gt * 3, axis=1).max() < 45


def test_project_defects_back_to_source():
    gt = np.array([[120, 90], [520, 120], [480, 390], [90, 340]], np.float32)
    scene = _scene(gt)
    rect = correct_perspective(scene, gt)
    defect = {"id": "x", "bbox": {"x1": 0, "y1": 0, "x2": 50, "y2": 40, "coordinateSpace": "source"}}
    out = project_defects_to_source([defect], rect.transform_matrix)[0]["bbox"]
    assert 100 <= out["x1"] <= 121 and 80 <= out["y1"] <= 91          # box must contain source TL (120, 90)
    assert out["coordinateSpace"] == "source"
