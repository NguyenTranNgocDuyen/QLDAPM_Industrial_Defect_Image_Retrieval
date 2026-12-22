"""Start with: python -m keyboard_vision.keyboard_api --port 8001."""
import argparse
import base64
import binascii
import json
import os
import re
import socket
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

import cv2
import numpy as np
from PIL import Image, ImageOps

from .config import CONFIG
from . import gemini
from .key_detector import detect_keys, stage1_weights
from .pipeline import cluster_rows, draw_grid_debug, geometry_defects, quality, validate_grid
from .quad_localizer import project_defects_to_source
from .yolo_quad_localizer import make_localizer, quad_localizer_state
from shared_vision.perspective import PerspectiveCorrectionError, correct_perspective, draw_corners

ROOT = Path(os.environ.get('KEYBOARD_OUTPUT_DIR', Path(__file__).resolve().parents[1] / 'outputs' / 'keyboard-inspections'))
PUBLIC_ASSET_PREFIX = '/api/keyboard-inspections'
WORKER_ASSET_PREFIX = '/api/keyboard-assets'


def public_asset_url(inspection_id, filename):
    return f'{PUBLIC_ASSET_PREFIX}/{inspection_id}/assets/{filename}'


def model_state():
    if gemini.api_key():
        return {'keyboardDefectDetector': 'gemini', 'model': gemini.model_name()}
    weights = os.environ.get('KEYBOARD_DEFECT_WEIGHTS')
    return {
        'keyboardQuadLocalizer': quad_localizer_state(),
        'keyDetector': 'yolo_stage1_weights_present' if stage1_weights().is_file() else 'yolo_stage1_weights_missing',
        'keyboardDefectDetector': 'not_configured' if not weights else ('weights_present_not_loaded' if Path(weights).is_file() else 'weights_missing'),
        'specificDefectLabels': 'geometry_heuristic_only',
    }


class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != 'nt'

    def server_bind(self):
        if os.name == 'nt':
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def localization_payload(quad):
    source = quad.scores.get('source', 'opencv')
    if source == 'yolo_seg':
        meaning = 'yolo_seg_model_score'
    elif source == 'opencv_fallback':
        meaning = 'opencv_geometric_heuristic'
    else:
        source, meaning = 'opencv', 'opencv_geometric_heuristic'
    corners = None if not quad.detected else [
        {'label': label, 'x': float(point[0]), 'y': float(point[1])}
        for label, point in zip(('TL', 'TR', 'BR', 'BL'), quad.corners)
    ]
    return {
        'status': quad.status,
        'corners': corners,
        'coordinateSpace': 'source',
        'confidence': float(quad.confidence),
        'confidenceMeaning': meaning,
        'rejectionReasons': list(quad.reasons),
        'source': source,
        'elapsedMs': round(float(quad.elapsed_ms), 2),
    }


def _keyboard_payload(localization, image_quality, rows=0, keys=0, layout='unknown'):
    detected = localization['status'] == 'detected'
    return {
        'detected': detected,
        'confidence': localization['confidence'],
        'layoutType': layout,
        'rowsDetected': rows,
        'keysExpected': None,
        'keysDetected': keys,
        'referenceMode': 'none',
        'quality': image_quality,
    }


def result(inspection_id, image, status='insufficient_evidence', reasons=None, keyboard=None,
           defects=None, assets=None, elapsed=0, localization=None, processing=None, key_states=None,
           analysis=None):
    h, w = image.shape[:2]
    reasons = reasons or []
    localization = localization or {
        'status': 'insufficient_evidence', 'corners': None, 'coordinateSpace': 'source',
        'confidence': 0.0, 'confidenceMeaning': 'not_available',
        'rejectionReasons': reasons or ['Four-corner localization was not run.'],
        'source': 'not_run', 'elapsedMs': 0.0,
    }
    keyboard = keyboard or _keyboard_payload(localization, quality(image))
    defects = defects or []
    base = f'{PUBLIC_ASSET_PREFIX}/{inspection_id}/assets'
    assets = assets or {
        'annotatedImage': f'{base}/annotated.png', 'rectifiedKeyboardImage': None,
        'localizationDebugImage': f'{base}/localization_debug.png', 'keyGridDebugImage': None,
    }
    timing = processing or {
        'preprocessingMs': 0.0, 'inferenceMs': 0.0, 'postprocessingMs': 0.0,
    }
    return {
        'inspectionId': inspection_id, 'success': status != 'processing_error', 'status': status,
        'hasDefect': bool(defects) if status == 'completed' else False,
        'sourceImage': {'url': f'{base}/source.png', 'width': w, 'height': h, 'coordinateSpace': 'source'},
        'displayImage': {'url': f'{base}/annotated.png', 'width': w, 'height': h, 'coordinateSpace': 'source'},
        'localization': localization, 'keyboard': keyboard, 'defects': defects,
        'keyStates': key_states or [],
        'summary': {'defectCount': len(defects), 'needsReview': status != 'completed', 'reasons': reasons},
        'processing': {**timing, 'totalMs': round(elapsed, 2)},
        'assets': assets,
        **({'analysis': analysis} if analysis else {}),
    }


def _write_asset(path, image):
    if not cv2.imwrite(str(path), image):
        raise OSError(f'Could not write image asset: {path.name}')


class InvalidImageError(ValueError):
    pass


def error_response(code, message):
    return {'success': False, 'error': code, 'message': message, 'timestamp': int(time.time() * 1000)}


def decode_keyboard_image(body):
    """Decode an upload and apply EXIF orientation before establishing source coordinates."""
    try:
        with Image.open(BytesIO(body)) as opened:
            if opened.format not in {'JPEG', 'PNG', 'WEBP'}:
                raise InvalidImageError('Only JPEG, PNG, and WebP images are supported.')
            rgb = np.asarray(ImageOps.exif_transpose(opened).convert('RGB'))
            if rgb.size == 0 or rgb.shape[0] <= 0 or rgb.shape[1] <= 0:
                raise InvalidImageError('The uploaded image is empty.')
    except InvalidImageError:
        raise
    except (OSError, ValueError) as exc:
        raise InvalidImageError('The uploaded file is not a valid JPEG, PNG, or WebP image.') from exc
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _analyze_with_gemini(inspection_id, image, reference, folder, image_quality, timings, started):
    assets = {
        'annotatedImage': public_asset_url(inspection_id, 'annotated.png'),
        'referenceImage': None, 'rectifiedKeyboardImage': None,
        'localizationDebugImage': None, 'keyGridDebugImage': None,
    }
    if reference is not None:
        _write_asset(folder / 'reference.png', reference)
        assets['referenceImage'] = public_asset_url(inspection_id, 'reference.png')
    status, defects, reasons = 'insufficient_evidence', [], image_quality['reasons']
    if image_quality['status'] == 'acceptable':
        stage_started = time.perf_counter()
        try:
            status, defects, reasons = gemini.inspect(image, reference)
        except gemini.GeminiError as exc:
            status = 'processing_error'
            reasons = ['503'] if exc.http_status == 503 else []
        timings['inferenceMs'] = (time.perf_counter() - stage_started) * 1000
    stage_started = time.perf_counter()
    annotated = image.copy()
    colors = {'missing_key': (0, 80, 255), 'wrong_keycap': (210, 60, 150), 'damaged_keycap': (0, 0, 230)}
    for defect in defects:
        box = defect['bbox']
        cv2.rectangle(annotated, (box['x1'], box['y1']), (box['x2'], box['y2']),
                      colors[defect['type']], max(2, round(max(image.shape[:2]) / 450)))
    _write_asset(folder / 'annotated.png', annotated)
    timings['postprocessingMs'] = (time.perf_counter() - stage_started) * 1000
    response = result(
        inspection_id, image, status, reasons, defects=defects, assets=assets, processing=timings,
        elapsed=(time.perf_counter() - started) * 1000,
        analysis={'provider': 'gemini', 'model': gemini.model_name()},
    )
    if reference is not None:
        response['keyboard']['referenceMode'] = 'photo'
    return response


def analyze(body, reference_body=None):
    started = time.perf_counter()
    timings = {'preprocessingMs': 0.0, 'inferenceMs': 0.0, 'postprocessingMs': 0.0}
    stage_started = time.perf_counter()
    image = decode_keyboard_image(body)
    use_gemini = bool(gemini.api_key())
    reference = decode_keyboard_image(reference_body) if reference_body is not None else None
    inspection_id = str(uuid.uuid4())
    folder = ROOT / inspection_id
    folder.mkdir(parents=True, exist_ok=False)
    _write_asset(folder / 'source.png', image)
    image_quality = quality(image)
    timings['preprocessingMs'] = (time.perf_counter() - stage_started) * 1000

    if use_gemini:
        return _analyze_with_gemini(inspection_id, image, reference, folder, image_quality, timings, started)

    if image_quality['status'] != 'acceptable':
        stage_started = time.perf_counter()
        _write_asset(folder / 'annotated.png', image)
        _write_asset(folder / 'localization_debug.png', image)
        timings['postprocessingMs'] = (time.perf_counter() - stage_started) * 1000
        return result(inspection_id, image, reasons=image_quality['reasons'],
                      elapsed=(time.perf_counter() - started) * 1000, processing=timings)

    stage_started = time.perf_counter()
    quad = make_localizer().localize(image)
    timings['inferenceMs'] += (time.perf_counter() - stage_started) * 1000
    localization = localization_payload(quad)
    localization['elapsedMs'] = round((time.perf_counter() - stage_started) * 1000, 2)
    stage_started = time.perf_counter()
    debug = draw_corners(image, quad.corners) if quad.detected else image
    _write_asset(folder / 'localization_debug.png', debug)
    if not quad.detected:
        _write_asset(folder / 'annotated.png', image)
        reasons = quad.reasons or ['Could not locate enough keyboard evidence.']
        timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
        return result(inspection_id, image, reasons=reasons,
                      elapsed=(time.perf_counter() - started) * 1000,
                      localization=localization, processing=timings)

    if quad.rectified_image is not None and quad.transform_matrix is not None:
        rectified_image = quad.rectified_image
        transform_matrix = quad.transform_matrix
    else:
        try:
            rect = correct_perspective(image, quad.corners, landscape=True)
            rectified_image = rect.image
            transform_matrix = rect.transform_matrix
        except PerspectiveCorrectionError as exc:
            _write_asset(folder / 'annotated.png', image)
            reasons = [f'Could not rectify the detected quadrilateral: {exc}']
            timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
            return result(inspection_id, image, reasons=reasons,
                          elapsed=(time.perf_counter() - started) * 1000,
                          localization=localization, processing=timings)

    timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
    roi = rectified_image
    rectified_url = public_asset_url(inspection_id, 'rectified.png')
    _write_asset(folder / 'rectified.png', roi)
    rectified_assets = {
        'annotatedImage': public_asset_url(inspection_id, 'annotated.png'),
        'rectifiedKeyboardImage': rectified_url,
        'localizationDebugImage': public_asset_url(inspection_id, 'localization_debug.png'),
        'keyGridDebugImage': None,
    }
    stage_started_inference = time.perf_counter()
    try:
        keys = detect_keys(roi)
    except FileNotFoundError:
        timings['inferenceMs'] += (time.perf_counter() - stage_started_inference) * 1000
        _write_asset(folder / 'annotated.png', debug)
        return result(inspection_id, image, reasons=['Stage 1 key detector weights are missing.'],
                      keyboard=_keyboard_payload(localization, image_quality), localization=localization,
                      assets=rectified_assets, processing=timings, elapsed=(time.perf_counter() - started) * 1000)

    rows = cluster_rows(keys)
    timings['inferenceMs'] += (time.perf_counter() - stage_started_inference) * 1000
    stage_started = time.perf_counter()
    valid, reasons, _ = validate_grid(rows)
    observed = [
        {'state': 'key_detected', 'row': key.row if valid else None, 'column': key.column if valid else None,
         'confidence': key.confidence, 'bbox': {'x1': key.x, 'y1': key.y, 'x2': key.x + key.w, 'y2': key.y + key.h}}
        for row in rows for key in row
    ]
    key_states = project_defects_to_source(observed, transform_matrix)
    annotated = debug.copy()
    for key in key_states:
        box = key['bbox']
        cv2.rectangle(annotated, (box['x1'], box['y1']), (box['x2'], box['y2']), (0, 200, 0), 1)
    if keys:
        _write_asset(folder / 'key_grid_debug.png', draw_grid_debug(roi, rows))
        rectified_assets['keyGridDebugImage'] = public_asset_url(inspection_id, 'key_grid_debug.png')
    defects = project_defects_to_source(geometry_defects(rows), transform_matrix) if valid else []
    for defect in defects:
        box = defect['bbox']
        cv2.rectangle(annotated, (box['x1'], box['y1']), (box['x2'], box['y2']), (0, 0, 255), 2)
    _write_asset(folder / 'annotated.png', annotated)
    keyboard = _keyboard_payload(localization, image_quality, rows=len(rows), keys=len(keys),
                                 layout='custom' if valid else 'unknown')
    timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
    return result(inspection_id, image, 'completed' if valid else 'insufficient_evidence',
                  reasons=reasons, keyboard=keyboard, defects=defects, key_states=key_states,
                  assets=rectified_assets, elapsed=(time.perf_counter() - started) * 1000,
                  localization=localization, processing=timings)


def handler():
    class H(BaseHTTPRequestHandler):
        def json(self, code, value):
            data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            key = os.environ.get('DEFECT_WORKER_KEY')
            if key and self.headers.get('X-Worker-Key') != key and self.path != '/health':
                return self.send_error(403)
            path = urlparse(self.path).path
            if path == '/health':
                return self.json(200, {'status': 'ready', 'configVersion': CONFIG['version'], 'models': model_state()})
            match = re.fullmatch(
                re.escape(WORKER_ASSET_PREFIX) + r'/([0-9a-f-]{36})/([a-z_]+\.png)', path
            )
            if match and (file := ROOT / match[1] / match[2]).is_file():
                data = file.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'image/png')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
            self.json(404, error_response('RESOURCE_NOT_FOUND', 'Asset or endpoint not found.'))

        def do_POST(self):
            key = os.environ.get('DEFECT_WORKER_KEY')
            if key and self.headers.get('X-Worker-Key') != key and self.path != '/health':
                return self.send_error(403)
            if urlparse(self.path).path != '/analyze':
                return self.json(404, error_response('RESOURCE_NOT_FOUND', 'Endpoint not found.'))
            try:
                length = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                return self.json(400, error_response('BAD_REQUEST', 'Content-Length must be an integer.'))
            if length <= 0:
                return self.json(400, error_response('BAD_REQUEST', 'Request body must not be empty.'))
            has_reference = self.headers.get_content_type() == 'application/json'
            max_upload = CONFIG['max_upload_bytes']
            max_request = (4 * ((max_upload + 2) // 3) * 2 + 128) if has_reference else max_upload
            if length > max_request:
                return self.json(413, error_response('PAYLOAD_TOO_LARGE', 'Uploaded image exceeds the configured size limit.'))
            try:
                body = self.rfile.read(length)
                if not has_reference:
                    return self.json(200, analyze(body))
                if not gemini.api_key():
                    return self.json(503, error_response('PROCESSING_ERROR', '503'))
                try:
                    upload = json.loads(body)
                    target = base64.b64decode(upload['image'], validate=True)
                    reference = base64.b64decode(upload['reference'], validate=True)
                except (binascii.Error, ValueError, KeyError, TypeError):
                    return self.json(400, error_response('BAD_REQUEST', 'Invalid image pair.'))
                if max(len(target), len(reference)) > max_upload:
                    return self.json(413, error_response('PAYLOAD_TOO_LARGE', 'Uploaded image exceeds the configured size limit.'))
                self.json(200, analyze(target, reference))
            except InvalidImageError as exc:
                self.json(422, error_response('INVALID_IMAGE', str(exc)))
            except Exception:
                self.json(500, error_response('PROCESSING_ERROR', 'Keyboard worker processing failed.'))

    return H


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8001)
    args = parser.parse_args()
    Server((args.host, args.port), handler()).serve_forever()


if __name__ == '__main__':
    main()
