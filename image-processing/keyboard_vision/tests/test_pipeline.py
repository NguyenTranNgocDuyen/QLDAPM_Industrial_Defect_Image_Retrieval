import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import numpy as np
from keyboard_vision.pipeline import KeyCandidate, cluster_rows, key_states, draw_grid_debug, geometry_defects, infer_geometry_defects, quality, validate_grid
from keyboard_vision.keyboard_api import _source_states, result
from keyboard_vision.perspective import KeyboardPerspectiveError, detect_and_rectify, key_cluster_quadrilateral_proposals, order_corners, rectify_from_corners, rectify_from_key_clusters, rectified_bbox_to_source

def test_perspective_orders_and_rectifies_a_quad():
    image=np.zeros((180,300,3), dtype=np.uint8)
    corners=np.array([[35,25],[260,40],[245,145],[45,135]], dtype=np.float32)
    result=rectify_from_corners(image, corners[[2,0,3,1]])
    assert result.image.shape[1] > result.image.shape[0]
    assert np.allclose(result.corners[0], [35,25])

def test_perspective_rejects_degenerate_quad():
    with __import__('pytest').raises(KeyboardPerspectiveError):
        rectify_from_corners(np.zeros((100,100,3),dtype=np.uint8), np.array([[0,0],[3,0],[6,0],[9,0]],dtype=np.float32))

def test_perspective_rejects_the_camera_frame_as_keyboard():
    image=np.zeros((180,300,3), dtype=np.uint8)
    __import__('cv2').rectangle(image, (0,0), (299,179), (255,255,255), 3)
    with __import__('pytest').raises(KeyboardPerspectiveError):
        detect_and_rectify(image)

def test_blank_image_has_no_keyboard_perspective_candidate():
    # No contour, key cluster, or image-frame fallback may manufacture a ROI.
    image=np.full((180,300,3), 180, dtype=np.uint8)
    with __import__('pytest').raises(KeyboardPerspectiveError):
        detect_and_rectify(image)

def test_key_cluster_fallback_rectifies_synthetic_keyboard_without_outer_frame():
    image=np.full((260,420,3), 235, dtype=np.uint8)
    source_points=[]
    for row in range(4):
        for column in range(8):
            x, y=70 + column * 34 + row * 4, 65 + row * 34
            __import__('cv2').rectangle(image, (x,y), (x+24,y+24), (20,20,20), -1)
            source_points.append((x+12,y+12))
    source=np.asarray(source_points, dtype=np.float32)
    matrix=__import__('cv2').getPerspectiveTransform(np.float32([[0,0],[419,0],[419,259],[0,259]]), np.float32([[15,20],[400,5],[385,245],[35,255]]))
    warped=__import__('cv2').warpPerspective(image, matrix, (420,260))
    points=__import__('cv2').perspectiveTransform(source.reshape(-1,1,2), matrix).reshape(-1,2)
    keys=[KeyCandidate(int(x)-10, int(y)-10, 20, 20, 0, .8) for x,y in points]
    proposals=key_cluster_quadrilateral_proposals(warped, keys, min_cluster_keys=10, dilation_px=50)
    result=rectify_from_key_clusters(warped, keys, min_cluster_keys=10, dilation_px=50)
    assert proposals and result.image.shape[1] > result.image.shape[0]

def test_rectified_box_maps_back_to_source():
    image=np.zeros((180,300,3), dtype=np.uint8)
    result=rectify_from_corners(image, np.array([[35,25],[260,40],[245,145],[45,135]],dtype=np.float32))
    box=rectified_bbox_to_source({'x1':10,'y1':10,'x2':30,'y2':30}, result.inverse_matrix)
    assert box['coordinateSpace']=='source' and box['x2'] > box['x1']

def test_quality_rejects_uniform_blurry_image():
    assert quality(np.zeros((200,200,3), dtype=np.uint8))['status'] == 'needs_review'

def test_clusters_rows_and_detects_missing_gap():
    keys=[KeyCandidate(x, 10, 30, 30, 0, .8) for x in (0,40,120,160)]
    keys += [KeyCandidate(x, 60, 30, 30, 0, .8) for x in (0,40,80,120)]
    rows=cluster_rows(keys); found=geometry_defects(rows)
    assert len(rows)==2
    assert any(d['type']=='missing_key' for d in found)

def test_defect_bounding_box_uses_source_coordinates():
    keys=[KeyCandidate(x, 10, 30, 30, 0, .8) for x in (0,40,120,160)]
    defect=next(item for item in geometry_defects(cluster_rows(keys), origin=(100, 50)) if item['type']=='missing_key')
    assert defect['bbox']['coordinateSpace'] == 'source'
    assert defect['bbox']['x1'] >= 100
    assert defect['bbox']['y1'] >= 50

def test_grid_debug_has_the_roi_shape():
    image=np.zeros((120,160,3), dtype=np.uint8)
    rows=cluster_rows([KeyCandidate(x, 10, 30, 30, 0, .8) for x in (0,40,80)])
    assert draw_grid_debug(image, rows).shape == image.shape

def test_invalid_noisy_grid_cannot_emit_geometry_defects():
    # Simulates unrelated rectangular texture spread over many false rows.
    keys=[]
    for row in range(9):
        keys.extend(KeyCandidate(column * 35, row * 35, 20 + (row % 3) * 30, 18, 0, .6)
                    for column in range(4))
    rows=cluster_rows(keys)
    valid, reasons, _=validate_grid(rows)
    defects, gate_reasons=infer_geometry_defects(rows)
    assert not valid and reasons and gate_reasons and defects == []

def test_regular_grid_is_valid_before_geometry_inference():
    keys=[]
    for y in (10, 50, 90):
        keys.extend(KeyCandidate(x, y, 30, 30, 0, .8) for x in (0,40,80,120,160))
    rows=cluster_rows(keys)
    valid, _, _=validate_grid(rows)
    defects, reasons=infer_geometry_defects(rows)
    assert valid and not reasons and defects == []

def test_unstable_gaps_angles_and_merged_boxes_fail_grid_validation():
    row_a=[KeyCandidate(x, 10, 30, 30, 0, .8) for x in (0,40,80,120)]
    # A one-pixel gap, merged region and incompatible contour angle are not a key grid.
    row_b=[KeyCandidate(0, 55, 30, 30, 0, .8), KeyCandidate(31, 55, 120, 90, 70, .8),
           KeyCandidate(190, 55, 30, 30, 0, .8), KeyCandidate(230, 55, 30, 30, 0, .8)]
    rows=cluster_rows(row_a + row_b)
    valid, reasons, _=validate_grid(rows)
    defects, gate_reasons=infer_geometry_defects(rows)
    assert not valid and reasons and gate_reasons and defects == []

def test_modifier_width_does_not_create_missing_key():
    keys=[KeyCandidate(x, 10, 30, 30, 0, .8) for x in (0,40,80,120)]
    keys.append(KeyCandidate(160, 10, 90, 30, 0, .8))  # wide modifier after a regular run
    keys += [KeyCandidate(x, 60, 30, 30, 0, .8) for x in (0,40,80,120,160)]
    found=geometry_defects(cluster_rows(keys))
    assert not any(defect['type']=='missing_key' for defect in found)

def test_single_regular_slot_gap_is_reported_as_missing_key():
    # One internal two-step gap between otherwise same-sized keycaps is the
    # limited, evidence-gated geometry case that this baseline supports.
    row_a=[KeyCandidate(x, 10, 30, 30, 0, .8) for x in (0,40,80,160,200)]
    row_b=[KeyCandidate(x, 60, 30, 30, 0, .8) for x in (0,40,80,120,160)]
    rows=cluster_rows(row_a + row_b)
    valid, reasons, _=validate_grid(rows)
    found, gate_reasons=infer_geometry_defects(rows)
    assert valid and not reasons and not gate_reasons
    assert [defect['type'] for defect in found] == ['missing_key']
    # The missing bbox must occupy the empty slot, not overlap its left neighbour.
    assert found[0]['bbox']['x1'] == 120
    assert found[0]['bbox']['x2'] == 150

def test_regular_grid_creates_key_ok_states():
    keys = []
    for y in (10, 50, 90):
        keys.extend(
            KeyCandidate(x, y, 30, 30, 0, .8)
            for x in (0, 40, 80, 120, 160)
        )

    states = key_states(cluster_rows(keys))

    assert len(states) == 15
    assert all(state["state"] == "key_ok" for state in states)
    assert all(state["bbox"]["coordinateSpace"] == "source" for state in states)
    assert states[0]["row"] == 0
    assert states[0]["column"] == 0
    assert states[0]["confidence"] == .8

def test_source_states_include_missing_slot_and_source_coordinates():
    row_a = [KeyCandidate(x, 10, 30, 30, 0, .8) for x in (0, 40, 80, 160, 200)]
    row_b = [KeyCandidate(x, 60, 30, 30, 0, .8) for x in (0, 40, 80, 120, 160)]
    rows = cluster_rows(row_a + row_b)
    defects, _ = infer_geometry_defects(rows)
    identity = np.eye(3, dtype=np.float32)
    for defect in defects:
        defect['bbox'] = rectified_bbox_to_source(defect['bbox'], identity)

    states = _source_states(rows, defects, identity)

    missing = [state for state in states if state['state'] == 'key_missing']
    assert len(missing) == 1
    assert missing[0]['bbox']['x1'] == 120
    assert all(state['bbox']['coordinateSpace'] == 'source' for state in states)

def test_every_worker_result_contains_key_states():
    image = np.full((40, 60, 3), 128, dtype=np.uint8)
    payload = result('00000000-0000-0000-0000-000000000000', image)
    assert payload['keyStates'] == []
