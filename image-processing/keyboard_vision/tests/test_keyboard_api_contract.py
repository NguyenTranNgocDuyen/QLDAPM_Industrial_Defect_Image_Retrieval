import json
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import cv2
import numpy as np
import pytest
from jsonschema import Draft202012Validator
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from keyboard_vision import keyboard_api
from keyboard_vision import gemini
from keyboard_vision.config import CONFIG
from keyboard_vision.pipeline import KeyCandidate
from keyboard_vision.quad_localizer import KeyboardQuad


def test_gemini_photo_pair_maps_all_three_defects_to_existing_contract(tmp_path, monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'test')
    monkeypatch.setattr(keyboard_api, 'ROOT', tmp_path)
    monkeypatch.setattr(keyboard_api, 'quality', lambda image: {
        'status': 'acceptable', 'blurScore': 1, 'brightnessScore': 100,
        'perspectiveScore': 0, 'reasons': [],
    })

    def inspect(image, reference):
        assert reference.shape == image.shape
        return gemini._validate({
            'status': 'completed', 'reason': None,
            'defects': [
                {'type': 'missing_key', 'expected': 'A', 'observed': None,
                 'evidence': 'Lộ switch', 'box': [200, 100, 400, 200]},
                {'type': 'wrong_keycap', 'expected': 'S', 'observed': 'D',
                 'evidence': 'Sai ký tự', 'box': [200, 200, 400, 300]},
                {'type': 'damaged_keycap', 'expected': 'F', 'observed': 'F',
                 'evidence': 'Mẻ góc', 'box': [200, 300, 400, 400]},
            ],
        }, image.shape[1], image.shape[0])

    monkeypatch.setattr(gemini, 'inspect', inspect)
    response = keyboard_api.analyze(_png_bytes(), _png_bytes())
    schema = json.loads((ROOT_DIR / 'contracts/keyboard-inspection-result.schema.json').read_text(encoding='utf-8'))
    Draft202012Validator(schema).validate(response)
    assert response['analysis']['provider'] == 'gemini'
    assert response['keyboard']['referenceMode'] == 'photo'
    assert response['hasDefect']
    assert [d['type'] for d in response['defects']] == list(gemini.DEFECT_TYPES)
    assert response['defects'][1]['observedLabel'] == 'D'
    assert (tmp_path / response['inspectionId'] / 'reference.png').is_file()
    assert (tmp_path / response['inspectionId'] / 'annotated.png').is_file()

ROOT_DIR = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize('code, reasons', [(429, []), (503, ['503'])])
def test_provider_unavailable_preserves_original_without_repeating_call(tmp_path, monkeypatch, code, reasons):
    monkeypatch.setenv('GEMINI_API_KEY', 'test')
    monkeypatch.setattr(keyboard_api, 'ROOT', tmp_path)
    monkeypatch.setattr(keyboard_api, 'quality', lambda image: {
        'status': 'acceptable', 'blurScore': 1, 'brightnessScore': 100,
        'perspectiveScore': 0, 'reasons': [],
    })
    calls = []
    weights = tmp_path / 'weights.pt'
    weights.touch()
    monkeypatch.setattr(gemini, 'stage1_weights', lambda: weights)
    monkeypatch.setattr(gemini, 'detect_keys', lambda image: [
        KeyCandidate(x, y, 16, 16, 0, 0.9)
        for y in (10, 35) for x in (20, 40, 60, 80)
    ])

    def unavailable(request, timeout):
        calls.append(json.loads(request.data)['contents'][0]['parts'])
        raise HTTPError(request.full_url, code, 'unavailable', {}, None)

    monkeypatch.setattr(gemini, 'urlopen', unavailable)
    response = keyboard_api.analyze(_png_bytes())
    assert len(calls) == 1
    parts = calls[0]
    assert sum('inline_data' in part for part in parts) == 2
    assert '1: [125, 167, 325, 300]' in parts[-2]['text']
    assert '8: [438, 667, 638, 800]' in parts[-2]['text']
    assert response['status'] == 'processing_error'
    assert response['summary']['reasons'] == reasons
    assert (tmp_path / response['inspectionId'] / 'source.png').is_file()


def test_result_uses_public_backend_asset_routes_and_localization_as_source_of_truth():
    image = np.zeros((80, 120, 3), np.uint8)
    localization = {
        'status': 'detected', 'corners': [
            {'label': label, 'x': float(x), 'y': float(y)}
            for label, x, y in [('TL', 10, 10), ('TR', 100, 10), ('BR', 100, 60), ('BL', 10, 60)]
        ], 'coordinateSpace': 'source', 'confidence': 0.8,
        'confidenceMeaning': 'opencv_geometric_heuristic', 'rejectionReasons': [],
        'source': 'opencv', 'elapsedMs': 2.0,
    }
    response = keyboard_api.result(
        '12345678-1234-5678-1234-567812345678', image, status='insufficient_evidence',
        reasons=['not enough grid evidence'], localization=localization,
    )
    base = '/api/keyboard-inspections/12345678-1234-5678-1234-567812345678/assets/'
    assert response['sourceImage']['url'] == base + 'source.png'
    assert response['displayImage']['url'] == base + 'annotated.png'
    assert response['assets']['localizationDebugImage'] == base + 'localization_debug.png'
    assert response['assets']['rectifiedKeyboardImage'] is None
    assert response['keyboard']['detected'] is True
    assert response['keyboard']['confidence'] == response['localization']['confidence']
    schema = json.loads((ROOT_DIR / 'contracts/keyboard-inspection-result.schema.json').read_text(encoding='utf-8'))
    Draft202012Validator(schema).validate(response)


def test_insufficient_localization_response_validates_against_result_schema():
    image = np.zeros((80, 120, 3), np.uint8)
    quad = KeyboardQuad('insufficient_evidence', None, 0.0, ['no valid quad'], {'source': 'opencv'}, 1.2)
    localization = keyboard_api.localization_payload(quad)
    response = keyboard_api.result(
        '12345678-1234-5678-1234-567812345678', image,
        reasons=localization['rejectionReasons'], localization=localization,
        processing={'preprocessingMs': 1.0, 'inferenceMs': 1.2, 'postprocessingMs': 0.5},
    )
    schema = json.loads((ROOT_DIR / 'contracts/keyboard-inspection-result.schema.json').read_text(encoding='utf-8'))
    Draft202012Validator(schema).validate(response)


def test_worker_error_envelope_validates_against_error_schema():
    schema = json.loads((ROOT_DIR / 'contracts/keyboard-inspection-error.schema.json').read_text(encoding='utf-8'))
    Draft202012Validator(schema).validate(keyboard_api.error_response('INVALID_IMAGE', 'bad image'))


def test_worker_asset_endpoint_serves_internal_asset_route(monkeypatch):
    inspection_id = '12345678-1234-5678-1234-567812345678'
    expected = np.full((8, 9, 3), 120, np.uint8)
    encoded = cv2.imencode('.png', expected)[1].tobytes()
    original_is_file = Path.is_file
    original_read_bytes = Path.read_bytes

    def is_file(path):
        if path.parent.name == inspection_id and path.name == 'source.png':
            return True
        return original_is_file(path)

    def read_bytes(path):
        if path.parent.name == inspection_id and path.name == 'source.png':
            return encoded
        return original_read_bytes(path)

    monkeypatch.setattr(keyboard_api, 'ROOT', Path(__file__).parent)
    monkeypatch.setattr(Path, 'is_file', is_file)
    monkeypatch.setattr(Path, 'read_bytes', read_bytes)
    server = ThreadingHTTPServer(('127.0.0.1', 0), keyboard_api.handler())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f'http://127.0.0.1:{server.server_port}/api/keyboard-assets/{inspection_id}/source.png'
        with urlopen(url, timeout=3) as response:
            assert response.status == 200
            decoded = cv2.imdecode(np.frombuffer(response.read(), dtype=np.uint8), cv2.IMREAD_COLOR)
            assert decoded.shape == expected.shape
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_invalid_image_returns_error_envelope_not_result_contract():
    server = ThreadingHTTPServer(('127.0.0.1', 0), keyboard_api.handler())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = Request(f'http://127.0.0.1:{server.server_port}/analyze', data=b'not an image', method='POST')
        try:
            urlopen(request, timeout=3)
            raise AssertionError('Expected invalid-image HTTP error')
        except HTTPError as response:
            body = json.loads(response.read())
            assert response.code == 422
            assert body['success'] is False
            assert body['error'] == 'INVALID_IMAGE'
            assert isinstance(body['message'], str)
            assert isinstance(body['timestamp'], int)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_oversize_upload_has_explicit_error_envelope(monkeypatch):
    monkeypatch.setitem(CONFIG, 'max_upload_bytes', 4)
    server = ThreadingHTTPServer(('127.0.0.1', 0), keyboard_api.handler())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = Request(f'http://127.0.0.1:{server.server_port}/analyze', data=b'12345', method='POST')
        try:
            urlopen(request, timeout=3)
            raise AssertionError('Expected payload-too-large HTTP error')
        except HTTPError as response:
            body = json.loads(response.read())
            assert response.code == 413
            assert body['success'] is False
            assert body['error'] == 'PAYLOAD_TOO_LARGE'
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
from io import BytesIO
from types import SimpleNamespace

from PIL import Image


def _png_bytes():
    stream = BytesIO()
    Image.new('RGB', (120, 80), color=(90, 100, 110)).save(stream, format='PNG')
    return stream.getvalue()


def _prepare_analyze(monkeypatch, keys, rectified_image=None, transform=None):
    corners = np.asarray([[10, 10], [100, 10], [100, 60], [10, 60]], np.float32)
    quad = KeyboardQuad('detected', corners, 0.8, [], {'source': 'opencv'}, 1.0,
                        rectified_image=rectified_image,
                        transform_matrix=(np.eye(3) if transform is None else transform) if rectified_image is not None else None)
    monkeypatch.setattr(keyboard_api, 'quality', lambda image: {
        'status': 'acceptable', 'blurScore': 20.0, 'brightnessScore': 100.0,
        'perspectiveScore': 0.0, 'reasons': [],
    })
    monkeypatch.setattr(keyboard_api, 'make_localizer', lambda: SimpleNamespace(localize=lambda image: quad))
    monkeypatch.setattr(keyboard_api.Path, 'mkdir', lambda self, **kwargs: None)
    monkeypatch.setattr(keyboard_api, '_write_asset', lambda path, image: None)
    monkeypatch.setattr(keyboard_api, 'draw_corners', lambda image, points: image)
    def detect(image):
        if rectified_image is not None:
            assert image is rectified_image
        return keys
    monkeypatch.setattr(keyboard_api, 'detect_keys', detect)
    monkeypatch.setattr(keyboard_api, 'draw_grid_debug', lambda image, rows: image)
    monkeypatch.setattr(keyboard_api, 'correct_perspective', lambda image, points, **_kwargs: SimpleNamespace(
        image=image, transform_matrix=np.eye(3),
    ))


def _validate_result(response):
    schema = json.loads((ROOT_DIR / 'contracts/keyboard-inspection-result.schema.json').read_text(encoding='utf-8'))
    Draft202012Validator(schema).validate(response)


def test_analyze_keeps_detected_state_when_warp_fails(monkeypatch):
    _prepare_analyze(monkeypatch, [])
    def fail_warp(image, points, **_kwargs):
        raise keyboard_api.PerspectiveCorrectionError('invalid homography')
    monkeypatch.setattr(keyboard_api, 'correct_perspective', fail_warp)
    response = keyboard_api.analyze(_png_bytes())
    assert response['status'] == 'insufficient_evidence'
    assert response['localization']['status'] == 'detected'
    assert response['keyboard']['detected'] is True
    assert response['assets']['rectifiedKeyboardImage'] is None
    assert response['processing']['postprocessingMs'] > 0
    _validate_result(response)


def test_analyze_keeps_rectified_image_when_grid_evidence_is_insufficient(monkeypatch):
    _prepare_analyze(monkeypatch, [])
    response = keyboard_api.analyze(_png_bytes())
    assert response['status'] == 'insufficient_evidence'
    assert response['localization']['status'] == 'detected'
    assert response['keyboard']['detected'] is True
    assert response['keyboard']['confidence'] == response['localization']['confidence']
    base = f"/api/keyboard-inspections/{response['inspectionId']}/assets/"
    assert response['assets']['rectifiedKeyboardImage'] == base + 'rectified.png'
    assert response['assets']['keyGridDebugImage'] is None
    _validate_result(response)


def test_analyze_reuses_shared_localizer_warp_without_changing_contract(monkeypatch):
    rectified = np.full((50, 90, 3), 180, np.uint8)
    _prepare_analyze(monkeypatch, [], rectified_image=rectified)
    monkeypatch.setattr(keyboard_api, 'correct_perspective',
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError('must reuse shared warp')))
    response = keyboard_api.analyze(_png_bytes())
    assert response['status'] == 'insufficient_evidence'
    assert response['assets']['rectifiedKeyboardImage'] is not None
    assert response['localization']['status'] == 'detected'
    _validate_result(response)


def test_analyze_completed_response_has_loadable_public_asset_routes_and_measured_timings(monkeypatch):
    _prepare_analyze(monkeypatch, [KeyCandidate(x, y, 8, 8, 0, .9) for y in (12, 32) for x in (5, 20, 35, 50, 65)])
    response = keyboard_api.analyze(_png_bytes())
    base = f"/api/keyboard-inspections/{response['inspectionId']}/assets/"
    assert response['status'] == 'completed'
    assert len(response['keyStates']) == response['keyboard']['keysDetected'] == 10
    assert response['keyStates'][0]['state'] == 'key_detected'
    assert response['keyStates'][0]['bbox'] == {'x1': 5, 'y1': 12, 'x2': 13, 'y2': 20, 'coordinateSpace': 'source'}
    _validate_result(response)
    assert response['localization']['status'] == 'detected'
    assert response['keyboard']['detected'] is True
    assert response['sourceImage']['url'] == base + 'source.png'
    assert response['assets']['rectifiedKeyboardImage'] == base + 'rectified.png'
    assert response['assets']['localizationDebugImage'] == base + 'localization_debug.png'
    assert response['assets']['keyGridDebugImage'] == base + 'key_grid_debug.png'
    assert all(response['processing'][field] > 0 for field in (
        'preprocessingMs', 'inferenceMs', 'postprocessingMs', 'totalMs'))
    _validate_result(response)


def test_sparse_stage1_detections_are_projected_even_when_grid_is_rejected(monkeypatch):
    rectified = np.zeros((40, 60, 3), np.uint8)
    key = KeyCandidate(2, 4, 8, 6, 0, .92)
    transform = np.diag([.5, .5, 1.])
    _prepare_analyze(monkeypatch, [key], rectified, transform)
    response = keyboard_api.analyze(_png_bytes())
    _validate_result(response)
    assert response['status'] == 'insufficient_evidence'
    assert response['defects'] == []
    assert response['keyStates'] == [{
        'state': 'key_detected', 'confidence': .92, 'row': None, 'column': None,
        'bbox': {'x1': 4, 'y1': 8, 'x2': 20, 'y2': 20, 'coordinateSpace': 'source'},
    }]


def test_missing_key_detector_preserves_rectification(monkeypatch, tmp_path):
    _prepare_analyze(monkeypatch, [])
    from keyboard_vision.key_detector import detect_keys
    monkeypatch.setattr(keyboard_api, 'detect_keys', detect_keys)
    monkeypatch.setenv('KEYBOARD_KEY_WEIGHTS', str(tmp_path / 'absent.pt'))
    response = keyboard_api.analyze(_png_bytes())
    _validate_result(response)
    assert response['status'] == 'insufficient_evidence'
    assert response['assets']['rectifiedKeyboardImage']
    assert response['keyStates'] == []
    assert 'weights' in response['summary']['reasons'][0]
