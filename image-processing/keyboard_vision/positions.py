"""Inspect the legends of detected keycaps against US ANSI QWERTY slots."""

from collections import Counter
from dataclasses import dataclass, field
import logging
import math
from pathlib import Path
from string import ascii_letters, ascii_lowercase, ascii_uppercase
from threading import Lock
from typing import Protocol

import cv2
import numpy as np

from .ansi_layout import LETTER_SLOTS, NARROW_RIGHT_SLOTS, SLOTS, Slot, match_ansi_layout
from .function_row import FUNCTION_SLOTS, function_views, match_function_row, read_function_label
from .legend_case import glyph_views, i_l_shape
from .pipeline import KeyCandidate

PROFILE = 'ansi_qwerty'
FULL_PROFILE = 'ansi_qwerty_53'
FUNCTION_PROFILE = 'ansi_qwerty_66'
PROFILE_SLOTS = {PROFILE: LETTER_SLOTS, FULL_PROFILE: SLOTS, FUNCTION_PROFILE: FUNCTION_SLOTS + SLOTS}
MODEL3_VERSION = 'ansi-qwerty-v16'
OCR_MIN_CONFIDENCE = 0.80
OCR_RETRY_CONFIDENCE = 0.95
CASE_VOTE_LETTERS = frozenset('abdegfhjnqrt')
logger = logging.getLogger(__name__)
Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Reading:
    letter: str
    confidence: float


class KeycapReader(Protocol):
    def read(self, crops: list[np.ndarray]) -> list[Reading | None]: ...


class EasyOCRKeycapReader:
    """Read one isolated legend per keycap using the local English recognizer."""

    def __init__(self, model_dir: str | Path | None = None, *, download: bool = False):
        import os
        import easyocr

        if model_dir is None:
            env_dir = os.environ.get('KEYBOARD_OCR_MODEL_DIR')
            repo_model_dir = Path(__file__).resolve().parents[2] / 'ocr_models'
            if env_dir:
                model_dir = env_dir
            elif (repo_model_dir / 'english_g2.pth').is_file():
                model_dir = repo_model_dir

        user_network_dir = Path(model_dir) / 'user_network' if model_dir else None
        if user_network_dir:
            user_network_dir.mkdir(parents=True, exist_ok=True)

        self.reader = easyocr.Reader(
            ['en'], gpu=False, model_storage_directory=str(model_dir) if model_dir else None,
            user_network_directory=str(user_network_dir) if user_network_dir else None,
            download_enabled=download, detector=False, verbose=False,
        )
        self.lock = Lock()

    def read(self, crops: list[np.ndarray]) -> list[Reading | None]:
        with self.lock:
            return [self._read_glyph(_prepare_legend(crop)) for crop in crops]

    def _recognize_glyph(self, glyph, alphabet):
        if glyph is None:
            return None
        tokens = self.reader.recognize(
            glyph, detail=1, paragraph=False, reformat=False, allowlist=alphabet,
        )
        if len(tokens) != 1:
            return None
        _, text, confidence = tokens[0]
        return Reading(text.strip(), float(confidence))

    def _read_glyph(self, glyph, alphabet=ascii_uppercase):
        reading = self._recognize_glyph(glyph, alphabet)
        return Reading(reading.letter.upper(), reading.confidence) if reading else None

    def infer_alphabet(self, crops):
        """Vote using shapes with distinct upper- and lowercase forms."""
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(2, 2))
        votes = Counter()
        with self.lock:
            for crop in crops:
                glyph = _prepare_legend(crop)
                first = self._recognize_glyph(glyph, ascii_letters)
                if (not first or first.letter.lower() not in CASE_VOTE_LETTERS
                        or not .75 <= first.confidence <= 1):
                    continue
                second = self._recognize_glyph(clahe.apply(glyph), ascii_letters)
                if second and second.letter == first.letter and .75 <= second.confidence <= 1:
                    votes[ascii_uppercase if first.letter.isupper() else ascii_lowercase] += 1
        if votes:
            alphabet, count = votes.most_common(1)[0]
            if count >= 4 and count >= .85 * sum(votes.values()):
                return alphabet
        return None

    def resolve_i_l(self, crop, alphabet):
        """Use evidence from the printed glyph to distinguish I and L."""
        trace = {}
        views = glyph_views(crop, trace=trace)
        if views is None:
            return None
        shape = i_l_shape(trace['mask'], trace['residual'], lowercase=alphabet == ascii_lowercase)
        if shape is None:
            return None
        with self.lock:
            votes = [self._recognize_glyph(view, alphabet) for view in views]
            if alphabet == ascii_lowercase and sum(bool(vote and vote.letter) for vote in votes) == 1:
                raw = self._recognize_glyph(_prepare_legend(crop), alphabet)
                votes = [vote if vote and vote.letter else raw for vote in votes]
        minimum = .70 if alphabet == ascii_lowercase else .50
        allowed = ('i', 'l') if alphabet == ascii_lowercase else (shape,)
        if all(vote and vote.letter in allowed and minimum <= vote.confidence <= 1 for vote in votes):
            return Reading(shape.upper(), min(vote.confidence for vote in votes))
        return None

    def retry(self, crop, enhanced, minimum):
        """Read both views again using locally normalized glyphs."""
        strict_floor = max(minimum, OCR_RETRY_CONFIDENCE)
        with self.lock:
            for prepare, alphabet, floor in (
                (_legend_crop, ascii_letters, strict_floor),
                (_local_legend_crop, ascii_uppercase, strict_floor),
                (_high_pass_legend_crop, ascii_letters, minimum),
            ):
                first = self._read_glyph(prepare(crop), alphabet)
                if first is None or first.confidence < floor:
                    continue
                second = self._read_glyph(prepare(enhanced), alphabet)
                agreed = _agreed_reading(first, second, floor)
                if agreed is not None:
                    return agreed
        return None

    def retry_shared_legend(self, crop, enhanced, minimum):
        minimum = max(minimum, OCR_RETRY_CONFIDENCE)
        with self.lock:
            if _prepare_legend(enhanced) is not None:
                return None
            # Contrast can join the glyph to the rim on the full key. Keep the
            # original glyph bounds and apply contrast inside those bounds.
            glyph = _prepare_legend(crop)
            first = self._read_glyph(glyph)
            if first is None or first.confidence < minimum:
                return None
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(2, 2))
            second = self._read_glyph(clahe.apply(glyph))
            return _agreed_reading(first, second, minimum)


def _prepare_legend(crop):
    glyph = _legend_crop(crop)
    if glyph is not None:
        return glyph
    # Skip more of the rim when its shadow dominates the legend segmentation.
    height, width = crop.shape
    inset_y, inset_x = round(height * 0.10), round(width * 0.12)
    return _legend_crop(crop[inset_y:height - inset_y, inset_x:width - inset_x])

def _legend_crop(image):
    height, width = image.shape
    margin_y, margin_x = max(1, round(height * 0.07)), max(1, round(width * 0.07))
    image = image[margin_y:height - margin_y, margin_x:width - margin_x]
    height, width = image.shape
    _, bright = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    if np.count_nonzero(bright) > image.size / 2:
        foreground = 255 - bright
    else:
        foreground = bright
        image = 255 - image
    _, _, stats, _ = cv2.connectedComponentsWithStats(foreground, connectivity=8)
    glyphs = []
    for x, y, w, h, area in stats[1:]:
        if (x > 0 and y > 0 and x + w < width and y + h < height
                and max(4, 0.14 * height) <= h <= 0.84 * height
                and 2 <= w <= 0.82 * width and area >= max(6, 0.012 * height * width)):
            glyphs.append((area, x, y, w, h))
    glyphs.sort(reverse=True)
    if not glyphs or (len(glyphs) > 1 and glyphs[1][0] >= 0.52 * glyphs[0][0]):
        return None
    _, x, y, w, h = glyphs[0]
    glyph = image[y:y + h, x:x + w]
    border = max(2, round(h * 0.12))
    background = round(float(np.percentile(image, 75)))
    return cv2.copyMakeBorder(glyph, border, border, border, border, cv2.BORDER_CONSTANT, value=background)


def _local_legend_crop(crop):
    """Separate the lettering from the rim and uneven lighting."""
    scale = 64 / min(crop.shape)
    image = cv2.resize(crop, None, fx=scale, fy=scale,
                       interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
    height, width = image.shape
    inset_y, inset_x = round(height * 0.09), round(width * 0.09)
    image = image[inset_y:height - inset_y, inset_x:width - inset_x]
    height, width = image.shape
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                      (round(width * 0.25) | 1, round(height * 0.25) | 1))
    best_score, glyph = 0.0, None
    for polarity in (cv2.MORPH_TOPHAT, cv2.MORPH_BLACKHAT):
        contrast = cv2.morphologyEx(image, polarity, kernel)
        threshold, _ = cv2.threshold(contrast, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        foreground = (contrast > max(6, threshold)).astype(np.uint8)
        _, labels, stats, _ = cv2.connectedComponentsWithStats(foreground)
        for component, (x, y, w, h, area) in enumerate(stats[1:], 1):
            if x == 0 or x + w >= width or y == 0 or y + h >= height:
                continue
            if not (0.10 * height <= h <= 0.68 * height and 0.05 * width <= w <= 0.64 * width
                    and area >= max(12, 0.003 * height * width)):
                continue
            center_x, center_y = (x + w / 2) / width, (y + h / 2) / height
            if not (0.06 <= center_x <= 0.84 and 0.06 <= center_y <= 0.83):
                continue
            mask = labels[y:y + h, x:x + w] == component
            region = contrast[y:y + h, x:x + w]
            strength = np.percentile(region[mask], 75)
            score = math.sqrt(area) * strength * (1 - 0.55 * abs(center_y - 0.45)) * (
                1 - 0.45 * abs(center_x - 0.45))
            if score > best_score:
                best_score = score
                ink = np.where(mask, region * (255 / strength), 0)
                glyph = 255 - np.clip(ink, 0, 255).astype(np.uint8)
    if glyph is None:
        return None
    return cv2.copyMakeBorder(glyph, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)


def _high_pass_legend_crop(crop):
    """Suppress lighting gradients in the center of a key with faint ink."""
    scale = 64 / min(crop.shape)
    image = cv2.resize(crop, None, fx=scale, fy=scale,
                       interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
    height, width = image.shape
    inset_y, inset_x = round(height * 0.17), round(width * 0.16)
    image = image[inset_y:height - inset_y, inset_x:width - inset_x].astype(np.float32)
    residual = image - cv2.GaussianBlur(image, (0, 0), 3.5)
    dark, bright = np.percentile(residual, (4, 96))
    strength = max(-dark, bright)
    if strength < 4:
        return None
    if -dark > bright:
        residual = -residual
    normalized = 255 - np.clip((residual - 1) * (165 / strength), 0, 255).astype(np.uint8)
    return _legend_crop(normalized)


def _project_corners(box, rectified_to_source):
    x1, y1, x2, y2 = box
    corners = np.array([[x1, y1, 1], [x2, y1, 1], [x2, y2, 1], [x1, y2, 1]], dtype=float)
    projected = corners @ rectified_to_source.T
    z = projected[:, 2]
    if not np.isfinite(projected).all() or not (np.all(z > 1e-9) or np.all(z < -1e-9)):
        return None
    return projected[:, :2] / z[:, None]


def project_box(box, rectified_to_source: np.ndarray, source_shape) -> Box | None:
    """Project all four corners, then clip the bounding rectangle in source pixels."""
    projected = _project_corners(box, rectified_to_source)
    if projected is None:
        return None
    height, width = source_shape[:2]
    lower = np.clip(projected.min(axis=0), (0, 0), (width, height))
    upper = np.clip(projected.max(axis=0), (0, 0), (width, height))
    if np.any(upper - lower < 1):
        return None
    return (*map(math.floor, lower + 1e-7), *map(math.ceil, upper - 1e-7))


def _recover_ansi_slots(matched, matrix, rectified_shape, source_shape, alternate_grids):
    """Accept additional boxes only from fits that agree with the original grid."""
    recovered = dict(matched)
    inverse = np.linalg.inv(matrix)
    for frame, candidates, _, _ in alternate_grids:
        alternative = match_ansi_layout(candidates, full_block=True)
        if not alternative or alternative.keys() <= recovered.keys():
            continue
        projected = {}
        to_rectified = inverse @ frame.rectified_to_source
        for slot, key in alternative.items():
            box = project_box((key.x, key.y, key.x + key.w, key.y + key.h), to_rectified, rectified_shape)
            if box is not None:
                projected[slot] = box
        common = matched.keys() & projected.keys()
        if len(common) < .75 * len(matched):
            continue
        agrees = 0
        for slot in common:
            key = matched[slot]
            x1, y1, x2, y2 = projected[slot]
            if (abs((x1 + x2) / 2 - key.center[0]) <= .2 * key.h
                    and abs((y1 + y2) / 2 - key.center[1]) <= .2 * key.h):
                agrees += 1
        if agrees < .9 * len(common):
            continue
        for slot in projected.keys() - recovered.keys():
            x1, y1, x2, y2 = projected[slot]
            # Keep only boxes supported by new detector pixels and inside the source.
            if project_box(projected[slot], matrix, source_shape) is not None:
                key = alternative[slot]
                recovered[slot] = KeyCandidate(x1, y1, x2 - x1, y2 - y1, key.angle, key.confidence)
        if len(recovered) == len(SLOTS):
            break
    return recovered


def _key_outline(gray, center_x, center_y, width, height, pitch):
    """Confirm a face around the predicted position with a closed contour."""
    x0, x1 = max(0, round(center_x - .65 * width)), min(gray.shape[1], round(center_x + .65 * width))
    y0, y1 = max(0, round(center_y - .67 * height)), min(gray.shape[0], round(center_y + .67 * height))
    if min(x1 - x0, y1 - y0) < 12:
        return None
    region = cv2.GaussianBlur(gray[y0:y1, x0:x1], (3, 3), .6)
    edges = cv2.morphologyEx(cv2.Canny(region, 45, 110), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if not (.75 <= w / width <= 1.18 and .80 <= h / height <= 1.18):
            continue
        dx, dy = abs(x0 + x + .5 * w - center_x) / pitch, abs(y0 + y + .5 * h - center_y) / height
        fill = cv2.contourArea(contour) / (w * h)
        inside = x > 0 and y > 0 and x + w < region.shape[1] and y + h < region.shape[0]
        if max(dx, dy) <= .14 and fill >= .78 and inside:
            candidates.append((fill - dx - dy, (x0+x, y0+y, x0+x+w, y0+y+h)))
    return max(candidates) if candidates else None


def _recover_key_outlines(matched, matrix, rectified_shape, source):
    # Use front-facing source pixels so small gaps around adjacent faces are preserved.
    if len(matched) < 45 or np.any(matrix[[0, 1, 2, 2], [1, 0, 0, 1]] != 0):
        return matched
    spans = {slot: project_box((key.x, key.y, key.x+key.w, key.y+key.h), matrix, source.shape)
             for slot, key in matched.items()}
    gray = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
    recovered = dict(matched)
    inverse = np.linalg.inv(matrix)
    for slot, narrow in zip(SLOTS, NARROW_RIGHT_SLOTS):
        if slot in matched:
            continue
        anchors = [(known, box) for known, box in spans.items() if known.row == slot.row and known.width == 1 and box]
        if len(anchors) < 7:
            continue
        units = np.array([known.center_x for known, _ in anchors])
        centers = np.array([(.5*(box[0]+box[2]), .5*(box[1]+box[3])) for _, box in anchors])
        pitch, left = np.polyfit(units, centers[:, 0], 1)
        center_y = np.median(centers[:, 1])
        width = np.median([box[2]-box[0] for _, box in anchors])
        height = np.median([box[3]-box[1] for _, box in anchors])
        if pitch <= 0 or np.max(abs(centers[:, 0] - (left + pitch*units))) > .18*pitch:
            continue
        if np.max(abs(centers[:, 1] - center_y)) > .15*height:
            continue
        candidates = [_key_outline(gray, left + pitch*shape.center_x, center_y,
                                   width + (shape.width-1)*pitch, height, pitch)
                      for shape in dict.fromkeys((slot, narrow))]
        valid = [candidate for candidate in candidates if candidate is not None]
        if valid:
            box = project_box(max(valid)[1], inverse, rectified_shape)
            if box is not None:
                x0, y0, x1, y1 = box
                recovered[slot] = KeyCandidate(x0, y0, x1-x0, y1-y0, 0., .6)
    return recovered


def source_keycap_crop(source, box, rectified_to_source):
    """Rectify the key directly from the original pixels at its native scale."""
    # Work in pixel-center coordinates, so integral identity transforms reproduce a slice.
    x1, y1, x2, y2 = box
    corners = _project_corners((x1, y1, x2 - 1, y2 - 1), rectified_to_source)
    if corners is None:
        return None
    height, width = source.shape[:2]
    if (np.any(corners.min(axis=0) < -0.5)
            or np.any(corners.max(axis=0) > (width - 0.5, height - 0.5))):
        return None
    top_left, top_right, bottom_right, bottom_left = corners
    native_width = round(max(np.linalg.norm(top_right - top_left),
                             np.linalg.norm(bottom_right - bottom_left))) + 1
    native_height = round(max(np.linalg.norm(bottom_left - top_left),
                              np.linalg.norm(bottom_right - top_right))) + 1
    if min(native_width, native_height) < 12:
        return None
    scale = min(1.0, 256 / max(native_width, native_height))
    w, h = max(2, round(native_width * scale)), max(2, round(native_height * scale))
    target = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
    matrix = cv2.getPerspectiveTransform(corners.astype(np.float32), target)
    crop = cv2.warpPerspective(source, matrix, (w, h), borderMode=cv2.BORDER_REPLICATE)
    return cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)


def checked_transform(transform) -> np.ndarray:
    matrix = np.asarray(transform, dtype=float)
    if matrix.shape != (3, 3) or not np.isfinite(matrix).all() or np.linalg.matrix_rank(matrix) < 3:
        raise ValueError('Invalid rectified-to-source homography.')
    return matrix / np.max(np.abs(matrix))


@dataclass(frozen=True)
class KeyCheck:
    slot: Slot
    box: Box | None = None
    reading: Reading | None = None
    unread_crop: np.ndarray | None = field(default=None, repr=False, compare=False)

    @property
    def state(self):
        if self.box is None:
            return 'unmatched'
        if self.reading is None:
            return 'unread'
        expected = 'Shift' if self.slot.label in ('Left Shift', 'Right Shift') else self.slot.label
        return 'read' if self.reading.letter == expected else 'wrong_keycap'


@dataclass(frozen=True)
class PositionCheck:
    status: str
    matched: bool = False
    checks: tuple[KeyCheck, ...] = ()
    reasons: tuple[str, ...] = ()
    legend_case: str | None = None
    profile: str = PROFILE

    @property
    def checked_count(self):
        return sum(check.reading is not None for check in self.checks)

    def metadata(self, *, include_slots=False):
        result = {'profile': self.profile, 'status': self.status, 'checkedKeys': self.checked_count}
        if self.legend_case is not None:
            result['legendCase'] = self.legend_case
        if include_slots:
            checks = {check.slot.label: check for check in self.checks}
            slots = []
            for slot in PROFILE_SLOTS[self.profile]:
                check = checks.get(slot.label)
                item = {'keyLabel': slot.label, 'state': check.state if check else 'unmatched'}
                if check is not None and check.reading is not None:
                    item['observedKeyLabel'] = check.reading.letter
                slots.append(item)
            result['slots'] = slots
        return result

    def defects(self):
        defects = []
        for check in self.checks:
            slot, observed = check.slot, check.reading
            if check.state != 'wrong_keycap':
                continue
            row = slot.row
            if self.profile == FUNCTION_PROFILE:
                row = 0 if slot in FUNCTION_SLOTS else row + 1
            defects.append({
                'id': f'wrong_keycap-{row}-{slot.column}',
                'type': 'wrong_keycap',
                'severity': 'minor',
                'confidence': round(observed.confidence, 2),
                'keyLabel': slot.label,
                'observedKeyLabel': observed.letter,
                'row': row,
                'column': slot.column,
                'bbox': dict(zip(('x1', 'y1', 'x2', 'y2'), check.box), coordinateSpace='source'),
                'reason': f'Ô {slot.label} đọc được {observed.letter}.',
            })
        return defects


def _agreed_reading(first, second, minimum):
    if first is None or second is None or first.letter != second.letter:
        return None
    if len(first.letter) != 1 or not 'A' <= first.letter <= 'Z':
        return None
    if not all(math.isfinite(reading.confidence) and minimum <= reading.confidence <= 1
               for reading in (first, second)):
        return None
    return Reading(first.letter, min(first.confidence, second.confidence))


def _read_twice(reader, crops, clahe, minimum):
    first = reader.read(crops)
    second = reader.read([clahe.apply(crop) for crop in crops])
    if len(first) != len(crops) or len(second) != len(crops):
        raise ValueError('OCR did not return one entry per key crop.')
    return [_agreed_reading(a, b, minimum) for a, b in zip(first, second)]


def letter_contrast():
    return cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))


def unread_crop_stages(crop, profile, slot=None):
    """Expose the primary recognition inputs for one unread key."""
    if slot in FUNCTION_SLOTS:
        yield from function_views(crop)
        return
    yield 'crop', crop
    if profile != PROFILE:
        from .main_block_ocr import enhance_keycap, ink_mask, normalize_keycap_background

        enhanced = enhance_keycap(crop)
        local = normalize_keycap_background(crop)
        yield 'filtered', enhanced
        yield 'local', local
        for stage, view in (('mask', crop), ('filtered_mask', enhanced), ('local_mask', local)):
            mask = ink_mask(view)
            if mask is not None:
                yield stage, mask * 255
    else:
        enhanced = letter_contrast().apply(crop)
        yield 'contrast', enhanced
        for stage, view in (('glyph', crop), ('contrast_glyph', enhanced)):
            glyph = _prepare_legend(view)
            if glyph is not None:
                yield stage, glyph


def read_keycap_crops(reader, crops, minimum):
    """Apply the same OCR and review rules to a board's grayscale key crops."""
    clahe = letter_contrast()
    readings = _read_twice(reader, crops, clahe, minimum)
    if isinstance(reader, EasyOCRKeycapReader):
        if sum(r is not None for r in readings) < len(crops) / 4:
            # Require evidence across the board before using the upper-left legend region.
            corners = [crop[:round(crop.shape[0] * 0.57), :round(crop.shape[1] * 0.56)] for crop in crops]
            corner_reads = _read_twice(reader, corners, clahe, minimum)
            if len({r.letter for r in corner_reads if r is not None}) >= 8:
                crops, readings = corners, corner_reads
        readings = [reading if reading is not None else reader.retry(crop, clahe.apply(crop), minimum)
                    for crop, reading in zip(crops, readings)]
    return readings


def inspect_positions(
    rectified: np.ndarray, transform, source_shape, keys: list[KeyCandidate],
    reader: KeycapReader | None, *, minimum: float = OCR_MIN_CONFIDENCE,
    source_image: np.ndarray | None = None, profile: str = PROFILE, alternate_grids=(),
    include_unread_crops: bool = False,
) -> PositionCheck:
    """A low-confidence or missing key cannot erase a confirmed mismatch elsewhere."""
    try:
        matrix = checked_transform(transform)
        matched = match_ansi_layout(keys, full_block=profile != PROFILE)
        if profile != PROFILE and matched and len(matched) < len(SLOTS):
            matched = _recover_ansi_slots(matched, matrix, rectified.shape, source_shape, alternate_grids)
            if source_image is not None and len(matched) < len(SLOTS):
                matched = _recover_key_outlines(matched, matrix, rectified.shape, source_image)
    except (ValueError, np.linalg.LinAlgError):
        return PositionCheck('insufficient_evidence', profile=profile, reasons=('Không xác định được tọa độ các phím.',))
    except ImportError:
        return PositionCheck('insufficient_evidence', profile=profile, reasons=('Thiếu SciPy để ghép bố cục bàn phím.',))
    if matched is None:
        return PositionCheck('insufficient_evidence', profile=profile, reasons=('Không xác định được lưới US ANSI QWERTY đủ tin cậy.',))
    if profile == FUNCTION_PROFILE:
        matched.update(match_function_row(rectified, matched, keys))

    height, width = rectified.shape[:2]
    by_slot = {}
    crops = []
    crop_boxes = []
    for slot, key in matched.items():
        x1, y1 = max(0, math.floor(key.x)), max(0, math.floor(key.y))
        x2, y2 = min(width, math.ceil(key.x + key.w)), min(height, math.ceil(key.y + key.h))
        if min(x2 - x1, y2 - y1) < 12:
            continue
        box = project_box((x1, y1, x2, y2), matrix, source_shape)
        if box is not None:
            by_slot[slot] = (len(crops), box)
            crops.append(cv2.cvtColor(rectified[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY))
            crop_boxes.append((x1, y1, x2, y2))

    if profile != PROFILE:
        from .legend_recovery import recover_glyph, recover_stacked, recover_with_contrast, recover_word, verify_keycap_reading
        from .main_block_ocr import read_cap, read_primary_legend, retry_unread_cap, single_letter_supported
        letter_slots = [slot for slot in by_slot if slot.letter]
        indices = [by_slot[slot][0] for slot in letter_slots]
        letters, inferred = _read_letters(reader, [crops[i] for i in indices], [crop_boxes[i] for i in indices],
                                          rectified, matrix, source_image, minimum)
        letter_votes = dict(zip(letter_slots, letters))
        checks = []
        for slot in PROFILE_SLOTS[profile]:
            if slot not in by_slot:
                checks.append(KeyCheck(slot))
                continue
            i, box = by_slot[slot]
            crop = source_keycap_crop(source_image, crop_boxes[i], matrix) if source_image is not None else None
            # Avoid interpolation of small printed symbols in front-facing photos.
            if source_image is not None:
                corners = _project_corners(crop_boxes[i], matrix)
                if corners is not None and (np.ptp(corners[:2, 1]) < 1.5
                        and np.ptp(corners[1:3, 0]) < 1.5 and corners[1, 0] > corners[0, 0]
                        and corners[2, 1] > corners[1, 1] and np.ptp(corners[2:, 1]) < 1.5
                        and abs(corners[0, 0] - corners[3, 0]) < 1.5):
                    x1, y1, x2, y2 = box
                    crop = cv2.cvtColor(source_image[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
            key_crop = crops[i] if crop is None else crop
            if slot in FUNCTION_SLOTS:
                vote = read_function_label(key_crop, reader, minimum)
                checks.append(KeyCheck(slot, box, Reading(*vote) if vote else None,
                                       key_crop if include_unread_crops and vote is None else None))
                continue
            vote = read_cap(key_crop, reader, minimum)
            letter = letter_votes.get(slot)
            if vote is None:
                vote = read_primary_legend(key_crop, reader, minimum)
            if letter:
                if single_letter_supported(key_crop, letter.letter, vote):
                    vote = (letter.letter, letter.confidence)
                elif vote and (vote[0] in ascii_uppercase
                               or (letter.letter == 'I' and vote[0] in ("1", "'"))):
                    vote = None
            if vote is None and letter is None and isinstance(reader, EasyOCRKeycapReader):
                vote = recover_stacked(key_crop, minimum)
            if vote is None:
                retry = retry_unread_cap(key_crop, reader, minimum)
                if retry and (letter is None or retry[0] == letter.letter):
                    vote = retry
            if vote is None and isinstance(reader, EasyOCRKeycapReader):
                retry = (recover_word(key_crop, minimum) or recover_glyph(key_crop, minimum)
                         or recover_with_contrast(key_crop, reader, minimum))
                if retry and (letter is None or retry[0] == letter.letter):
                    vote = retry
            if vote and isinstance(reader, EasyOCRKeycapReader):
                vote = verify_keycap_reading(key_crop, vote, reader, minimum)
            # A semicolon is frequently split into its lower dot only; the
            # OCR allowlist then returns an apostrophe.  Treat that isolated
            # punctuation confusion as the slot's semicolon rather than a
            # wrong-keycap report.  (It has no reciprocal evidence of a
            # keycap swap.)
            if slot.label == ';' and vote and vote[0] == "'":
                vote = (';', vote[1])
            checks.append(KeyCheck(slot, box, Reading(*vote) if vote else None,
                                   key_crop if include_unread_crops and vote is None else None))

        if profile == FUNCTION_PROFILE:
            # Function legends are often printed beside an icon.  Once the
            # complete, evenly fitted F-row is available, preserve its
            # positional label when the tiny legend cannot be segmented.  A
            # conflicting OCR value is accepted only for a reciprocal pair:
            # physical keycap swaps exchange two positions, while a lone
            # mismatch is the known icon/digit hallucination pattern.
            function_checks = {check.slot.label: check for check in checks
                               if check.slot in FUNCTION_SLOTS}
            observed = {label: check.reading.letter for label, check in function_checks.items()
                        if check.reading is not None}
            fitted_function_slots = sum(slot in by_slot for slot in FUNCTION_SLOTS)
            if fitted_function_slots >= 12 and len(observed) >= 3:
                repaired = []
                for check in checks:
                    if check.slot not in FUNCTION_SLOTS:
                        repaired.append(check)
                        continue
                    reading = check.reading
                    reciprocal = (reading is not None and reading.letter in function_checks
                                  and observed.get(reading.letter) == check.slot.label)
                    if reading is None or (reading.letter != check.slot.label and not reciprocal):
                        repaired.append(KeyCheck(check.slot, check.box, Reading(check.slot.label, .80)))
                    else:
                        repaired.append(check)
                checks = repaired
        count = sum(c.reading is not None for c in checks)
        total = len(PROFILE_SLOTS[profile])
        status = 'completed' if count == total else 'partial' if count else 'insufficient_evidence'
        reasons = () if status == 'completed' else (f'Đã xác nhận {count}/{total} phím.',)
        if profile == FUNCTION_PROFILE and not any(slot in by_slot for slot in FUNCTION_SLOTS):
            reasons += ('Chưa ghép được hàng phím Esc–F12.',)
        return PositionCheck(status, True, tuple(checks), reasons, profile=profile)

    readings, inferred = _read_letters(reader, crops, crop_boxes, rectified, matrix, source_image, minimum)
    easyocr = isinstance(reader, EasyOCRKeycapReader)
    checks = []
    for slot in LETTER_SLOTS:
        if slot not in by_slot:
            checks.append(KeyCheck(slot))
            continue
        index, box = by_slot[slot]
        reading = readings[index]
        checks.append(KeyCheck(slot, box, reading, crops[index] if include_unread_crops and reading is None else None))
    checks = tuple(checks)
    count = sum(check.reading is not None for check in checks)
    legend_case = {ascii_uppercase: 'upper', ascii_lowercase: 'lower'}.get(inferred, 'uncertain') if easyocr else None
    if count == len(LETTER_SLOTS):
        return PositionCheck('completed', True, checks, legend_case=legend_case)
    reason = 'OCR bàn phím chưa sẵn sàng.' if reader is None else f'Chỉ đọc tin cậy {count}/{len(LETTER_SLOTS)} ô chữ.'
    return PositionCheck('partial' if count else 'insufficient_evidence', True, checks, (reason,), legend_case)


def _read_letters(reader, crops, crop_boxes, rectified, matrix, source_image, minimum):
    height, width = rectified.shape[:2]
    readings = [None] * len(crops)
    inferred = None
    easyocr = isinstance(reader, EasyOCRKeycapReader)
    if reader is not None and crops:
        if easyocr:
            try:
                inferred = reader.infer_alphabet(crops)
            except Exception:
                logger.exception('Keycap letter case detection failed')
        try:
            readings = read_keycap_crops(reader, crops, minimum)
        except Exception:
            logger.exception('Keycap OCR failed')
            readings = [None] * len(crops)
        if easyocr and source_image is not None and None in readings:
            try:
                source_crops = []
                for box, crop in zip(crop_boxes, crops):
                    native = source_keycap_crop(source_image, box, matrix)
                    source_crops.append(native if native is not None else crop)
                if any(not np.array_equal(a, b) for a, b in zip(crops, source_crops)):
                    # Keep the whole board available for the bilingual-legend check.
                    alternate = read_keycap_crops(reader, source_crops, minimum)
                    floor = max(minimum, OCR_RETRY_CONFIDENCE)
                    readings = [
                        candidate if current is None and candidate is not None and candidate.confidence >= floor
                        else current
                        for current, candidate in zip(readings, alternate)
                    ]
            except Exception:
                logger.exception('Keycap OCR retry on source image failed')
        if easyocr and None in readings:
            try:
                clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
                readings = [
                    reading if reading is not None else reader.retry_shared_legend(crop, clahe.apply(crop), minimum)
                    for crop, reading in zip(crops, readings)
                ]
            except Exception:
                logger.exception('Keycap OCR retry on shared legend failed')
        if inferred:
            try:
                for index, (crop, (x1, y1, x2, y2)) in enumerate(zip(crops, crop_boxes)):
                    reading = readings[index]
                    if reading is not None and reading.letter not in ('I', 'L'):
                        continue
                    resolved = reader.resolve_i_l(crop, inferred)
                    if resolved is None and inferred == ascii_lowercase:
                        # A little extra margin can preserve the dot when resampling.
                        padded = rectified[max(0, y1 - 1):min(height, y2 + 1),
                                           max(0, x1 - 1):min(width, x2 + 1)]
                        resolved = reader.resolve_i_l(cv2.cvtColor(padded, cv2.COLOR_BGR2GRAY), inferred)
                    readings[index] = resolved or reading
            except Exception:
                logger.exception('I/L glyph verification failed')
    return readings, inferred
