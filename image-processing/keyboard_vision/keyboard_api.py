"""Start with: python -m keyboard_vision.keyboard_api --port 8001."""
import argparse
import json
import logging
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
from .pipeline import (
    ContourFrameLocalizer, ContourKeyDetector, KeyDetector, RectifiedKeyboard,
    RectifiedKeyboardLocalizer, cluster_rows, draw_grid_debug, geometry_defects, quality,
)
from .positions import (
    MODEL3_VERSION, OCR_MIN_CONFIDENCE, PROFILE, PROFILE_SLOTS, EasyOCRKeycapReader,
    KeycapReader, PositionCheck, checked_transform, inspect_positions, project_box,
    unread_crop_stages,
)
from .quad_localizer import project_defects_to_source
from .yolo_quad_localizer import YoloKeyboardQuadLocalizer, make_localizer, quad_localizer_state
from shared_vision.perspective import (
    PerspectiveCorrectionError, correct_perspective, draw_corners, order_corners,
)

ROOT = Path(os.environ.get('KEYBOARD_OUTPUT_DIR', Path(__file__).resolve().parents[1] / 'outputs' / 'keyboard-inspections'))
PUBLIC_ASSET_PREFIX = '/api/keyboard-inspections'
WORKER_ASSET_PREFIX = '/api/keyboard-assets'
CONTOUR_RETRY_MAX_SIDE = 850
LOW_CONTRAST_OCR_FLOOR = 0.85
logger = logging.getLogger(__name__)


def public_asset_url(inspection_id, filename):
    return f'{PUBLIC_ASSET_PREFIX}/{inspection_id}/assets/{filename}'


def model_state():
    weights = os.environ.get('KEYBOARD_DEFECT_WEIGHTS')
    return {
        'keyboardQuadLocalizer': quad_localizer_state(),
        'keyDetector': 'opencv_contour_baseline',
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


def _frame_corners(frame_shape, rectified_to_source, source_shape):
    """Project the four corners of a rectified frame back into source coordinates."""
    fh, fw = frame_shape[:2]
    sh, sw = source_shape[:2]
    pts = np.array([[[0.0, 0.0], [fw - 1.0, 0.0], [fw - 1.0, fh - 1.0], [0.0, fh - 1.0]]], dtype=np.float64)
    projected = cv2.perspectiveTransform(pts, np.asarray(rectified_to_source, dtype=np.float64))[0]
    projected[:, 0] = np.clip(projected[:, 0], 0.0, max(0.0, sw - 1.0))
    projected[:, 1] = np.clip(projected[:, 1], 0.0, max(0.0, sh - 1.0))
    try:
        return order_corners(projected.astype(np.float32))
    except (PerspectiveCorrectionError, ValueError):
        return projected.astype(np.float32)


def _frame_localization(corners, confidence, elapsed_ms, *, source='opencv', reasons=None):
    reasons = list(reasons or ())
    if corners is None:
        return {
            'status': 'insufficient_evidence',
            'corners': None,
            'coordinateSpace': 'source',
            'confidence': 0.0,
            'confidenceMeaning': 'not_available' if source == 'not_run' else 'opencv_geometric_heuristic',
            'rejectionReasons': reasons or ['Could not locate enough keyboard evidence.'],
            'source': source,
            'elapsedMs': round(float(elapsed_ms), 2),
        }
    meaning = 'yolo_seg_model_score' if source == 'yolo_seg' else 'opencv_geometric_heuristic'
    return {
        'status': 'detected',
        'corners': [
            {'label': label, 'x': float(point[0]), 'y': float(point[1])}
            for label, point in zip(('TL', 'TR', 'BR', 'BL'), corners)
        ],
        'coordinateSpace': 'source',
        'confidence': max(0.0, min(1.0, float(confidence))),
        'confidenceMeaning': meaning,
        'rejectionReasons': [],
        'source': source,
        'elapsedMs': round(float(elapsed_ms), 2),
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
           defects=None, assets=None, elapsed=0, localization=None, processing=None, *,
           position=None, position_ms=0, include_slots=False):
    h, w = image.shape[:2]
    reasons = list(reasons or ())
    localization = localization or {
        'status': 'insufficient_evidence', 'corners': None, 'coordinateSpace': 'source',
        'confidence': 0.0, 'confidenceMeaning': 'not_available',
        'rejectionReasons': list(reasons), 'source': 'not_run', 'elapsedMs': 0.0,
    }
    keyboard = keyboard or _keyboard_payload(localization, quality(image))
    defects = defects or []
    needs_review = status != 'completed'
    if position is not None:
        keyboard['positionCheck'] = position.metadata(include_slots=include_slots)
        if position.matched:
            keyboard['referenceMode'] = 'template'
        if position.status != 'completed':
            needs_review = True
            reasons.extend(reason for reason in position.reasons if reason not in reasons)
            if not defects:
                status = 'insufficient_evidence'
    base = f'{PUBLIC_ASSET_PREFIX}/{inspection_id}/assets'
    assets = assets or {
        'annotatedImage': f'{base}/annotated.png', 'rectifiedKeyboardImage': None,
        'localizationDebugImage': f'{base}/localization_debug.png', 'keyGridDebugImage': None,
    }
    timing = processing or {
        'preprocessingMs': 0.0, 'inferenceMs': round(float(position_ms), 2), 'postprocessingMs': 0.0,
    }
    return {
        'inspectionId': inspection_id, 'success': status != 'processing_error', 'status': status,
        'hasDefect': bool(defects) if status == 'completed' else False,
        'sourceImage': {'url': f'{base}/source.png', 'width': w, 'height': h, 'coordinateSpace': 'source'},
        'displayImage': {'url': f'{base}/annotated.png', 'width': w, 'height': h, 'coordinateSpace': 'source'},
        'localization': localization, 'keyboard': keyboard, 'defects': defects,
        'summary': {'defectCount': len(defects), 'needsReview': needs_review, 'reasons': reasons},
        'processing': {**timing, 'totalMs': round(elapsed, 2)},
        'assets': assets,
    }


def _write_asset(path, image):
    ok, payload = cv2.imencode('.png', image)
    if not ok:
        raise OSError(f'Could not write image asset: {path.name}')
    Path(path).write_bytes(payload.tobytes())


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


def annotate_defects(image, defects):
    annotated = image.copy()
    for defect in defects:
        b = defect['bbox']
        color = (0, 128, 255) if defect['type'] == 'wrong_keycap' else (0, 0, 255)
        cv2.rectangle(annotated, (b['x1'], b['y1']), (b['x2'] - 1, b['y2'] - 1), color, 2)
        if defect['type'] == 'wrong_keycap':
            label = f"{defect['keyLabel']}->{defect['observedKeyLabel']}"
            cv2.putText(annotated, label, (b['x1'], max(14, b['y1'] - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)
    return annotated


def annotate_key_positions(image, position):
    annotated = image.copy()
    colors = {'read': (139, 205, 94), 'unread': (66, 193, 255), 'wrong_keycap': (105, 103, 255)}
    stroke = max(2, round(max(image.shape[:2]) / 550))
    for check in position.checks:
        if check.box is None:
            continue
        x1, y1, x2, y2 = check.box
        color = colors[check.state]
        cv2.rectangle(annotated, (x1, y1), (x2 - 1, y2 - 1), (20, 23, 23), stroke + 2)
        cv2.rectangle(annotated, (x1, y1), (x2 - 1, y2 - 1), color, stroke)
    return annotated


def write_unread_key_crops(folder, inspection_id, position):
    keys = []
    for check in position.checks:
        if check.unread_crop is None:
            continue
        views = []
        for stage, image in unread_crop_stages(check.unread_crop, position.profile, check.slot):
            name = f'unread_r{check.slot.row}_c{check.slot.column}_{stage}.png'
            _write_asset(folder / name, image)
            views.append({'stage': stage, 'url': public_asset_url(inspection_id, name)})
        keys.append({'keyLabel': check.slot.label, 'views': views})
    return keys


def _resize_frame(frame: RectifiedKeyboard, max_side: int) -> RectifiedKeyboard:
    height, width = frame.image.shape[:2]
    scale = max_side / max(height, width)
    resized = cv2.resize(frame.image, (max(1, round(width * scale)), max(1, round(height * scale))),
                         interpolation=cv2.INTER_AREA)
    resized_height, resized_width = resized.shape[:2]
    resized_to_frame = np.diag((width / resized_width, height / resized_height, 1.0))
    return RectifiedKeyboard(resized, frame.confidence, frame.rectified_to_source @ resized_to_frame)


def standalone_grid_retries(image, frame, detector):
    """Yield the alternate detector crops used when the standalone grid cannot be matched."""
    if max(frame.image.shape[:2]) > CONTOUR_RETRY_MAX_SIDE:
        resized = _resize_frame(frame, CONTOUR_RETRY_MAX_SIDE)
        yield resized, detector.detect(resized.image), False, False
    original = RectifiedKeyboard(image, 0.0, np.eye(3))
    for limit, low_contrast in ((CONTOUR_RETRY_MAX_SIDE, False), (1280, True)):
        whole = _resize_frame(original, limit) if max(image.shape[:2]) > limit else original
        yield whole, detector.detect_key_faces(whole.image, low_contrast=low_contrast), True, low_contrast


class Model1RectifiedLocalizer:
    """Adapt Model 1 (KeyboardQuad + perspective warp) to Model 3's RectifiedKeyboardLocalizer."""

    def localize(self, image: np.ndarray) -> RectifiedKeyboard | None:
        quad = make_localizer().localize(image)
        if not quad.detected:
            return None
        if quad.rectified_image is not None and quad.transform_matrix is not None:
            rectified_image = quad.rectified_image
            transform_matrix = quad.transform_matrix
        else:
            try:
                rect = correct_perspective(image, quad.corners, landscape=True)
            except PerspectiveCorrectionError:
                return None
            rectified_image = rect.image
            transform_matrix = rect.transform_matrix
        try:
            rectified_to_source = checked_transform(np.linalg.inv(transform_matrix))
        except (ValueError, np.linalg.LinAlgError):
            return None
        return RectifiedKeyboard(rectified_image, float(quad.confidence), rectified_to_source)


def _parse_bool_env(value):
    if value is None:
        return None
    normalized = str(value).strip().casefold()
    if not normalized:
        return None
    if normalized in {'1', 'true', 'yes', 'on', 'enabled'}:
        return True
    if normalized in {'0', 'false', 'no', 'off', 'disabled'}:
        return False
    return None


class KeyboardWorker:
    def __init__(self, *, output_dir: Path | None = None,
                 localizer: RectifiedKeyboardLocalizer | None = None, detector: KeyDetector | None = None,
                 profile: str = '', reader: KeycapReader | None = None,
                 minimum: float = OCR_MIN_CONFIDENCE, model3_only: bool = False,
                 use_model1: bool | None = None):
        if profile and profile not in PROFILE_SLOTS:
            raise ValueError(f'Unsupported keyboard layout profile: {profile}')
        self._output_dir = output_dir
        self._localizer = localizer
        self._detector = detector
        self.profile = profile
        self.reader = reader
        if model3_only and not profile:
            raise ValueError('--model3-only requires KEYBOARD_LAYOUT_PROFILE=ansi_qwerty')
        self.model3_only = model3_only
        self.use_model1 = use_model1
        self.try_source_grid = model3_only and localizer is None
        self.try_scaled_grid = self.try_source_grid and detector is None
        if not 0 <= minimum <= 1:
            raise ValueError('OCR confidence must be between 0 and 1.')
        self.minimum = minimum

    @property
    def output_dir(self) -> Path:
        return self._output_dir if self._output_dir is not None else ROOT

    def _should_use_model1(self) -> bool:
        if self._localizer is not None:
            return False
        if not self.model3_only:
            return True
        if self.use_model1 is not None:
            return bool(self.use_model1)
        return isinstance(make_localizer(), YoloKeyboardQuadLocalizer)

    @classmethod
    def from_env(cls, *, model3_only=False, use_model1=None):
        profile = os.environ.get('KEYBOARD_LAYOUT_PROFILE', '').strip()
        if use_model1 is None:
            use_model1 = _parse_bool_env(os.environ.get('KEYBOARD_USE_MODEL1'))
        reader = None
        if profile in PROFILE_SLOTS:
            try:
                from scipy.optimize import linear_sum_assignment  # noqa: F401

                reader = EasyOCRKeycapReader(os.environ.get('KEYBOARD_OCR_MODEL_DIR') or None)
            except Exception:
                logger.exception('Model 3 dependencies or local OCR weights are unavailable')
        return cls(profile=profile, reader=reader, model3_only=model3_only, use_model1=use_model1)

    def health(self):
        models = model_state()
        if self.profile:
            if self.model3_only:
                models['specificDefectLabels'] = 'wrong_keycap' if self.reader is not None else 'unavailable'
            elif self.reader is not None:
                models['specificDefectLabels'] = 'geometry_heuristics_and_wrong_keycap'
            models['keyPosition'] = {
                'profile': self.profile, 'ocr': 'ready' if self.reader is not None else 'unavailable',
                'version': MODEL3_VERSION, 'minimumConfidence': self.minimum,
                'standalone': self.model3_only,
            }
        return {'status': 'ready', 'configVersion': CONFIG['version'], 'models': models}

    def analyze(self, body):
        return self.inspect(body)[0]

    def inspect(self, body) -> tuple[dict, PositionCheck | None]:
        """Return the wire response and per-slot evidence for the offline evaluator."""
        started = time.perf_counter()
        timings = {'preprocessingMs': 0.0, 'inferenceMs': 0.0, 'postprocessingMs': 0.0}

        stage_started = time.perf_counter()
        image = decode_keyboard_image(body)
        inspection_id = str(uuid.uuid4())
        folder = self.output_dir / inspection_id
        folder.mkdir(parents=True, exist_ok=False)
        _write_asset(folder / 'source.png', image)
        image_quality = quality(image, brightness_advisory=True) if self.model3_only else quality(image)
        timings['preprocessingMs'] = (time.perf_counter() - stage_started) * 1000

        if image_quality['status'] != 'acceptable':
            stage_started = time.perf_counter()
            _write_asset(folder / 'annotated.png', image)
            _write_asset(folder / 'localization_debug.png', image)
            timings['postprocessingMs'] = (time.perf_counter() - stage_started) * 1000
            return self._insufficient(
                inspection_id, image, image_quality, image_quality['reasons'], started, timings,
            )

        localization = None
        quad_corners = None
        source_to_rectified = None
        frame = None
        source_grid = False

        # Path 1: Model 1 quad localizer (default unified pipeline)
        if self._should_use_model1():
            stage_started = time.perf_counter()
            quad = make_localizer().localize(image)
            loc_elapsed = (time.perf_counter() - stage_started) * 1000
            timings['inferenceMs'] += loc_elapsed
            localization = localization_payload(quad)
            localization['elapsedMs'] = round(loc_elapsed, 2)

            stage_started = time.perf_counter()
            debug = draw_corners(image, quad.corners) if quad.detected else image
            _write_asset(folder / 'localization_debug.png', debug)

            if not quad.detected:
                if not self.try_source_grid or 'multiple_keyboard_candidates' in quad.reasons:
                    _write_asset(folder / 'annotated.png', image)
                    reasons = quad.reasons or ['Could not locate enough keyboard evidence.']
                    timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
                    return self._insufficient(
                        inspection_id, image, image_quality, reasons, started, timings,
                        localization=localization,
                    )
                # Standalone Model 3 mode falls back to ContourFrameLocalizer / source grid below.
                timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
            else:
                if quad.rectified_image is not None and quad.transform_matrix is not None:
                    rectified_image = quad.rectified_image
                    source_to_rectified = quad.transform_matrix
                else:
                    try:
                        rect = correct_perspective(image, quad.corners, landscape=True)
                        rectified_image = rect.image
                        source_to_rectified = rect.transform_matrix
                    except PerspectiveCorrectionError as exc:
                        _write_asset(folder / 'annotated.png', image)
                        reasons = [f'Could not rectify the detected quadrilateral: {exc}']
                        timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
                        return self._insufficient(
                            inspection_id, image, image_quality, reasons, started, timings,
                            localization=localization,
                        )
                try:
                    rectified_to_source = checked_transform(np.linalg.inv(source_to_rectified))
                except (ValueError, np.linalg.LinAlgError):
                    _write_asset(folder / 'annotated.png', image)
                    reasons = ['Không quy đổi được vùng lỗi về ảnh gốc.']
                    timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
                    return self._insufficient(
                        inspection_id, image, image_quality, reasons, started, timings,
                        localization=localization,
                    )
                quad_corners = quad.corners
                frame = RectifiedKeyboard(rectified_image, float(quad.confidence), rectified_to_source)
                timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000

        # Path 2: Custom RectifiedKeyboardLocalizer or standalone ContourFrameLocalizer
        if frame is None:
            stage_started = time.perf_counter()
            frame_localizer = self._localizer if self._localizer is not None else ContourFrameLocalizer()
            frame = frame_localizer.localize(image)
            loc_elapsed = (time.perf_counter() - stage_started) * 1000
            timings['inferenceMs'] += loc_elapsed
            source_grid = frame is None
            if source_grid and not self.try_source_grid:
                stage_started = time.perf_counter()
                _write_asset(folder / 'localization_debug.png', image)
                _write_asset(folder / 'annotated.png', image)
                reasons = ['Không tìm đủ vùng bàn phím để kết luận.']
                localization = _frame_localization(None, 0.0, loc_elapsed, source='opencv', reasons=reasons)
                timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
                return self._insufficient(
                    inspection_id, image, image_quality, reasons, started, timings,
                    localization=localization,
                )
            if frame is None:
                # A tightly cropped, front-facing photo may show the grid without the outer frame.
                frame = RectifiedKeyboard(image, 0.0, np.eye(3))
                localization = _frame_localization(
                    None, 0.0, loc_elapsed, source='opencv',
                    reasons=['Không tìm đủ vùng bàn phím để kết luận.'],
                )
                stage_started = time.perf_counter()
                _write_asset(folder / 'localization_debug.png', image)
                timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
            else:
                stage_started = time.perf_counter()
                corners = _frame_corners(frame.image.shape, frame.rectified_to_source, image.shape)
                localization = _frame_localization(corners, frame.confidence, loc_elapsed, source='opencv')
                _write_asset(folder / 'localization_debug.png', draw_corners(image, corners))
                timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000

        try:
            matrix = checked_transform(frame.rectified_to_source)
        except (ValueError, np.linalg.LinAlgError):
            stage_started = time.perf_counter()
            _write_asset(folder / 'annotated.png', image)
            timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
            return self._insufficient(
                inspection_id, image, image_quality, ['Không quy đổi được vùng lỗi về ảnh gốc.'],
                started, timings, localization=localization,
            )

        roi = frame.image
        rectified_url = None
        rectified_assets = {
            'annotatedImage': public_asset_url(inspection_id, 'annotated.png'),
            'rectifiedKeyboardImage': None,
            'localizationDebugImage': public_asset_url(inspection_id, 'localization_debug.png'),
            'keyGridDebugImage': None,
        }
        if not source_grid:
            stage_started = time.perf_counter()
            rectified_url = public_asset_url(inspection_id, 'rectified.png')
            _write_asset(folder / 'rectified.png', roi)
            rectified_assets['rectifiedKeyboardImage'] = rectified_url
            timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000

        # Key detection (Model 2 or ContourKeyDetector baseline)
        stage_started = time.perf_counter()
        detector = self._detector if self._detector is not None else ContourKeyDetector()
        keys = detector.detect(roi)
        present = [key for key in keys if getattr(key, 'status', 'ok') not in ('missing', 'key_missing')]
        rows = cluster_rows(present)
        timings['inferenceMs'] += (time.perf_counter() - stage_started) * 1000

        # Model 3 position & wrong-keycap inspection
        position = None
        if self.profile:
            position_started = time.perf_counter()

            def alternate_grids():
                if self.profile != PROFILE and self.try_scaled_grid:
                    return standalone_grid_retries(image, frame, detector)
                return ()

            position = inspect_positions(
                frame.image, matrix, image.shape, keys, self.reader,
                minimum=self.minimum, source_image=image, profile=self.profile,
                alternate_grids=alternate_grids(), include_unread_crops=self.model3_only,
            )
            if not position.matched and self.try_scaled_grid:
                for retry_frame, retry_keys, whole_image, low_contrast in standalone_grid_retries(
                        image, frame, detector):
                    minimum = max(self.minimum, LOW_CONTRAST_OCR_FLOOR) if low_contrast else self.minimum
                    retry = inspect_positions(
                        retry_frame.image, retry_frame.rectified_to_source, image.shape,
                        retry_keys, self.reader, minimum=minimum, source_image=image,
                        profile=self.profile, alternate_grids=alternate_grids(),
                        include_unread_crops=self.model3_only,
                    )
                    if retry.matched:
                        frame, roi, keys, position = retry_frame, retry_frame.image, retry_keys, retry
                        matrix = frame.rectified_to_source
                        present = [key for key in keys if getattr(key, 'status', 'ok') not in ('missing', 'key_missing')]
                        rows = cluster_rows(present)
                        source_grid = source_grid or whole_image
                        if source_grid:
                            rectified_url = None
                            rectified_assets['rectifiedKeyboardImage'] = None
                        break
            timings['inferenceMs'] += (time.perf_counter() - position_started) * 1000

        if source_grid and position is not None and position.matched:
            # Update localization to reflect the validated ANSI grid in source coordinates.
            grid_corners = _frame_corners(frame.image.shape, matrix, image.shape)
            localization = _frame_localization(
                grid_corners, frame.confidence, localization['elapsedMs'] if localization else 0.0,
                source='opencv',
            )

        if len(present) < 8 or len(rows) < 2:
            stage_started = time.perf_counter()
            _write_asset(folder / 'annotated.png', image)
            keyboard = _keyboard_payload(localization, image_quality, rows=len(rows), keys=len(present))
            reasons = ['Not enough reliable key-grid evidence was found.']
            timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
            return result(
                inspection_id, image, reasons=reasons, keyboard=keyboard,
                elapsed=(time.perf_counter() - started) * 1000,
                localization=localization, processing=timings, assets=rectified_assets,
                position=position, include_slots=self.model3_only,
            ), position

        stage_started = time.perf_counter()
        defects = []
        if not self.model3_only:
            raw_defects = geometry_defects(rows)
            if source_to_rectified is not None:
                defects.extend(project_defects_to_source(raw_defects, source_to_rectified))
            else:
                for defect in raw_defects:
                    bbox = defect['bbox']
                    source_box = project_box(tuple(bbox[key] for key in ('x1', 'y1', 'x2', 'y2')), matrix, image.shape)
                    if source_box is not None:
                        bbox.update(dict(zip(('x1', 'y1', 'x2', 'y2'), source_box)))
                        defects.append(defect)

        if position is not None:
            if source_grid and not position.matched:
                _write_asset(folder / 'annotated.png', image)
                keyboard = _keyboard_payload(localization, image_quality, rows=len(rows), keys=len(present))
                timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
                return result(
                    inspection_id, image, reasons=position.reasons, keyboard=keyboard,
                    elapsed=(time.perf_counter() - started) * 1000,
                    localization=localization, processing=timings, assets=rectified_assets,
                    position=position, include_slots=self.model3_only,
                ), position
            defects.extend(position.defects())

        base_annotated = draw_corners(image, quad_corners) if quad_corners is not None else image
        annotated = annotate_defects(base_annotated, defects)
        _write_asset(folder / 'annotated.png', annotated)
        _write_asset(folder / 'key_grid_debug.png', draw_grid_debug(roi, rows))
        keyboard = _keyboard_payload(localization, image_quality, rows=len(rows), keys=len(present), layout='custom')
        assets = {
            'annotatedImage': public_asset_url(inspection_id, 'annotated.png'),
            'rectifiedKeyboardImage': None if source_grid else rectified_url,
            'localizationDebugImage': public_asset_url(inspection_id, 'localization_debug.png'),
            'keyGridDebugImage': public_asset_url(inspection_id, 'key_grid_debug.png'),
        }
        if self.model3_only and position is not None and position.matched:
            _write_asset(folder / 'key_positions.png', annotate_key_positions(image, position))
            assets['keyPositionDebugImage'] = public_asset_url(inspection_id, 'key_positions.png')
            assets['unreadKeyCrops'] = write_unread_key_crops(folder, inspection_id, position)
        timings['postprocessingMs'] += (time.perf_counter() - stage_started) * 1000
        response = result(
            inspection_id, image, 'completed', keyboard=keyboard, defects=defects,
            assets=assets, elapsed=(time.perf_counter() - started) * 1000,
            localization=localization, processing=timings,
            position=position, include_slots=self.model3_only,
        )
        return response, position

    def _insufficient(self, inspection_id, image, image_quality, reasons, started, timings,
                      localization=None, assets=None):
        position = PositionCheck('insufficient_evidence', profile=self.profile) if self.profile else None
        keyboard = _keyboard_payload(localization, image_quality) if localization is not None else None
        response = result(
            inspection_id, image, reasons=reasons, keyboard=keyboard, assets=assets,
            elapsed=(time.perf_counter() - started) * 1000,
            localization=localization, processing=timings,
            position=position, include_slots=self.model3_only,
        )
        return response, position


def analyze(body):
    """Keep the baseline callable used by existing direct callers."""
    return KeyboardWorker().analyze(body)


def handler(worker=None):
    worker = worker if worker is not None else KeyboardWorker.from_env()

    class H(BaseHTTPRequestHandler):
        def json(self, code, value):
            data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def analysis_worker(self):
            return worker

        def do_GET(self):
            path = urlparse(self.path).path
            if path == '/health':
                return self.json(200, worker.health())
            match = (
                re.fullmatch(re.escape(WORKER_ASSET_PREFIX) + r'/([0-9a-f-]{36})/([a-z0-9_]+\.png)', path)
                or re.fullmatch(re.escape(PUBLIC_ASSET_PREFIX) + r'/([0-9a-f-]{36})/assets/([a-z0-9_]+\.png)', path)
            )
            if match and (file := worker.output_dir / match[1] / match[2]).is_file():
                data = file.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'image/png')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
            self.json(404, error_response('RESOURCE_NOT_FOUND', 'Asset or endpoint not found.'))

        def do_POST(self):
            if urlparse(self.path).path != '/analyze':
                return self.json(404, error_response('RESOURCE_NOT_FOUND', 'Endpoint not found.'))
            try:
                length = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                return self.json(400, error_response('BAD_REQUEST', 'Content-Length must be an integer.'))
            if length <= 0:
                return self.json(400, error_response('BAD_REQUEST', 'Request body must not be empty.'))
            if length > CONFIG['max_upload_bytes']:
                return self.json(413, error_response('PAYLOAD_TOO_LARGE', 'Uploaded image exceeds the configured size limit.'))
            try:
                self.json(200, self.analysis_worker().analyze(self.rfile.read(length)))
            except InvalidImageError as exc:
                self.json(422, error_response('INVALID_IMAGE', str(exc)))
            except ValueError as exc:
                self.json(422, error_response('INVALID_IMAGE', str(exc)))
            except Exception:
                logger.exception('Keyboard worker processing failed')
                self.json(500, error_response('PROCESSING_ERROR', 'Keyboard worker processing failed.'))

    return H


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8001)
    parser.add_argument('--model3-only', action='store_true', help='Report keycap placement only.')
    parser.add_argument('--use-model1', action='store_true', help='Use Model 1 quad localizer before Model 3.')
    args = parser.parse_args()
    use_model1 = True if args.use_model1 else None
    worker = KeyboardWorker.from_env(model3_only=args.model3_only, use_model1=use_model1)
    Server((args.host, args.port), handler(worker)).serve_forever()


if __name__ == '__main__':
    main()
