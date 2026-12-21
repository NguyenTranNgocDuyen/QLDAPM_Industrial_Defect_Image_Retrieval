"""Locate the dedicated Esc–F12 row and read its printed legends."""

import cv2
import numpy as np

from .ansi_layout import Slot
from .pipeline import KeyCandidate
from . import main_block_ocr as ocr
from .legend_recovery import expanded_ranks


FUNCTION_LABELS = ('Esc', *(f'F{i}' for i in range(1, 13)))
FUNCTION_SLOTS = tuple(Slot(label, 4, i, i + .5, 1.) for i, label in enumerate(FUNCTION_LABELS))


def _row_candidates(image, keys, top_y, bottom_y):
    candidates = [key for key in keys if key.status not in ('missing', 'key_missing')]
    band = cv2.cvtColor(image[top_y:bottom_y], cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(band, (3, 3), .6)
    for low, high in ((25, 70), (55, 130)):
        edges = cv2.Canny(blurred, low, high)
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x, y, width, height = cv2.boundingRect(contour)
            if cv2.contourArea(contour) >= .78 * width * height:
                candidates.append(KeyCandidate(x, top_y + y, width, height, 0., .85))
    return candidates


def _partial_even_row(row, pitch):
    if len(row) < 12:
        return {}
    centers = np.array([key.center[0] for key in row[:14]])
    step = np.median(np.diff(centers))
    if not .67 * pitch <= step <= 1.24 * pitch:
        return {}
    distances = (centers - centers[0]) / step
    indices = np.rint(distances).astype(int)
    if np.max(abs(distances - indices)) > .16 or len(set(indices)) != len(indices):
        return {}
    pairs = {FUNCTION_SLOTS[index]: key for index, key in zip(indices, row) if index < len(FUNCTION_SLOTS)}
    return pairs if len(pairs) == 12 and FUNCTION_SLOTS[-1] in pairs else {}


def match_function_row(image, main, keys):
    """Use the four-row fit as a reference. Assign labels by geometry alone."""
    number_row = [(slot, box) for slot, box in main.items() if slot.row == 0 and slot.width == 1]
    if len(number_row) < 8:
        return {}
    pitch, left = np.polyfit([slot.center_x for slot, _ in number_row],
                             [box.center[0] for _, box in number_row], 1)
    height = np.median([box.h for _, box in number_row])
    center_y = np.median([box.center[1] for _, box in number_row])
    top_y = max(0, round(center_y - 2.9 * height))
    bottom_y = min(image.shape[0], round(center_y - .51 * height))
    if pitch <= 0 or bottom_y - top_y < 8:
        return {}
    candidates = [key for key in _row_candidates(image, keys, top_y, bottom_y)
                  if (top_y <= key.y and key.y + key.h <= bottom_y + 2
                      and .22 * height <= key.h <= 1.05 * height
                      and .49 * pitch <= key.w <= 1.8 * pitch
                      and key.x >= left - .31 * pitch)]
    fits = {}
    partial = []
    for anchor in candidates:
        same_row = [key for key in candidates
                    if abs(key.center[1] - anchor.center[1]) <= .24 * height
                    and abs(key.h - anchor.h) <= .25 * height]
        selected = []
        for key in sorted(same_row, key=lambda box: (-box.confidence, -box.w * box.h)):
            if not any(abs(key.center[0] - other.center[0]) < .37 * pitch for other in selected):
                selected.append(key)
        row = sorted(selected, key=lambda key: key.center[0])
        if not row or abs(row[0].x - left) > .38 * pitch:
            continue
        if recovered := _partial_even_row(row, pitch):
            partial.append(recovered)
        row = row[:len(FUNCTION_SLOTS)]
        if len(row) != len(FUNCTION_SLOTS):
            continue
        gaps = np.diff([key.center[0] for key in row])
        ordinary_gaps = np.delete(gaps, [0, 4, 8])
        row_pitch = np.median(ordinary_gaps)
        if not .67 * pitch <= row_pitch <= 1.24 * pitch:
            continue
        if (np.any(abs(ordinary_gaps - row_pitch) > .24 * row_pitch)
                or np.any(gaps[[0, 4, 8]] < .69 * row_pitch)
                or gaps[0] > 2.2 * row_pitch
                or np.any(gaps[[4, 8]] > 1.75 * row_pitch)):
            continue
        signature = tuple(round(key.center[0] / (.28 * pitch)) for key in row)
        score = sum(key.confidence for key in row) - np.mean(abs(ordinary_gaps / row_pitch - 1))
        if signature not in fits or score > fits[signature][0]:
            fits[signature] = score, row
    if not fits:
        if not partial:
            return {}
        best = max(partial, key=lambda fit: sum(key.confidence for key in fit.values()))
        if any(fit.keys() != best.keys() or any(abs(fit[slot].center[0] - key.center[0]) > .35 * pitch
                                                for slot, key in best.items()) for fit in partial):
            return {}
        return best
    _, best = max(fits.values(), key=lambda value: value[0])
    if any(np.max([abs(a.center[0] - b.center[0]) for a, b in zip(best, row)]) > .35 * pitch
           for _, row in fits.values()):
        return {}
    return dict(zip(FUNCTION_SLOTS, best))


def _legend_regions(image):
    height, width = image.shape
    margin = max(1, round(min(height, width) * .06))
    inner = image[margin:-margin, margin:-margin]
    if min(inner.shape) < 7:
        return
    mask = ocr.ink_mask(inner, inset=.02)
    if mask is None or not mask.any():
        return
    # The source under the mask starts after ink_mask's additional inset.
    my, mx = max(2, round(inner.shape[0] * .02)), max(2, round(min(inner.shape) * .02))
    inner = inner[my:my + mask.shape[0], mx:mx + mask.shape[1]]
    regions = [(0, 0, mask)]
    # Legends beside media icons often share a y range. Split only at an
    # empty band wider than the spacing between glyphs in the same legend.
    columns = np.flatnonzero(mask.any(axis=0))
    for i in np.flatnonzero(np.diff(columns) >= 5):
        a, b = columns[i] + 1, columns[i+1]
        left, right = mask[:, :a], mask[:, b:]
        if b - a >= .76 * min(cv2.boundingRect(left)[3], cv2.boundingRect(right)[3]):
            regions.extend(((0, 0, left), (b, 0, right)))
    for dx, _, region in tuple(regions):
        rows = np.flatnonzero(region.any(axis=1))
        for i in np.flatnonzero(np.diff(rows) >= 3):
            a, b = rows[i] + 1, rows[i+1]
            regions.extend(((dx, 0, region[:a]), (dx, b, region[b:])))
    seen = set()
    yielded = False
    for dx, dy, region in regions:
        x, y, w, h = cv2.boundingRect(region)
        x, y = x + dx, y + dy
        # Accept normal text glyphs (wider than tall) AND small square/tall
        # glyphs that may be a lone "F" digit beside a media icon (h < 10px).
        aspect_ok = .78 <= w / h <= 5.2
        small_glyph_ok = h < 10 and .30 <= w / h <= 1.6
        if h < 4 or (not aspect_ok and not small_glyph_ok) or (x, y, w, h) in seen:
            continue
        seen.add((x, y, w, h))
        glyph = inner[y:y+h, x:x+w]
        bg = int(np.median(inner))
        if bg < 128:
            glyph, bg = 255 - glyph, 255 - bg
        enlarged = cv2.resize(glyph, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        yielded = True
        yield (cv2.copyMakeBorder(enlarged, 6, 6, 6, 6, cv2.BORDER_CONSTANT, value=bg),
               mask[y:y+h, x:x+w])
    # Fallback: if no region was found, try the entire inner image directly.
    # This covers cases where the icon and text are merged into one blob.
    if not yielded and mask.any():
        x, y, w, h = cv2.boundingRect(mask)
        glyph = inner[y:y+h, x:x+w]
        bg = int(np.median(inner))
        if bg < 128:
            glyph, bg = 255 - glyph, 255 - bg
        enlarged = cv2.resize(glyph, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        yield (cv2.copyMakeBorder(enlarged, 6, 6, 6, 6, cv2.BORDER_CONSTANT, value=bg),
               mask[y:y+h, x:x+w])


def _read_view(image, reader, minimum):
    candidates = {}
    for glyph, mask in _legend_regions(image):
        # A function legend contains several adjacent strokes in a compact line.
        if glyph.shape[1] > 5.2 * glyph.shape[0]:
            continue
        scores = expanded_ranks(mask, vocabulary=FUNCTION_LABELS)
        with reader.lock:
            vote = reader._recognize_glyph(glyph, 'Ff0123456789ESCesc')
        if vote and vote.confidence >= minimum:
            label = vote.letter.strip().upper()
            label = 'Esc' if label == 'ESC' else label
            if label in FUNCTION_LABELS and scores.get(label, 0.) >= .65:
                candidates[label] = max(candidates.get(label, 0.), vote.confidence)
        template = ocr.winner(scores, max(.78, minimum - .02), .024)
        if template:
            label, score = template
            candidates[label] = max(candidates.get(label, 0.), score)
    if candidates:
        return ocr.winner(candidates, max(.78, minimum - .02), .055)
    # Last-resort: try reading the right half of the key where "Fnn" text
    # often appears beside a media icon on backlit/compact keyboards.
    height, width = image.shape
    right_half = image[:, width // 2:]
    if min(right_half.shape) >= 7:
        rh_mask = ocr.ink_mask(right_half, inset=.02)
        if rh_mask is not None and rh_mask.any():
            rh_scores = expanded_ranks(rh_mask, vocabulary=FUNCTION_LABELS)
            rh_template = ocr.winner(rh_scores, max(.80, minimum), .028)
            if rh_template:
                return rh_template
            bg = int(np.median(right_half))
            x, y, w, h = cv2.boundingRect(rh_mask)
            if h >= 4 and .20 <= w / max(h, 1) <= 6.0:
                glyph = right_half[y:y+h, x:x+w]
                if bg < 128:
                    glyph, bg = 255 - glyph, 255 - bg
                enlarged = cv2.resize(glyph, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
                padded = cv2.copyMakeBorder(enlarged, 6, 6, 6, 6, cv2.BORDER_CONSTANT, value=bg)
                with reader.lock:
                    vote = reader._recognize_glyph(padded, 'Ff0123456789ESCesc')
                if vote and vote.confidence >= minimum:
                    label = vote.letter.strip().upper()
                    label = 'Esc' if label == 'ESC' else label
                    if label in FUNCTION_LABELS and rh_scores.get(label, 0.) >= .55:
                        return label, vote.confidence
    return ocr.winner(candidates, max(.78, minimum - .02), .055)


def read_function_label(crop, reader, minimum):
    if not hasattr(reader, '_recognize_glyph'):
        return None
    votes = [vote for _, view in function_views(crop) if (vote := _read_view(view, reader, minimum))]
    labels = [v[0] for v in votes]
    if len(votes) >= 2 and len(set(labels)) == 1:
        return votes[0][0], min(vote[1] for vote in votes)
    # Accept a single high-confidence vote when no other view returned a
    # conflicting label (views that yielded None do not count as conflicts).
    # Media icons can erase one of the three contrast variants, particularly
    # on the very small legends of laptop-style function rows.  A lone vote
    # is still useful when its recognizer confidence is comfortably above
    # the normal acceptance floor; the template gate in _read_view has
    # already constrained it to FUNCTION_LABELS.
    if len(votes) == 1 and votes[0][1] >= max(minimum + .02, .82):
        return votes[0][0], votes[0][1]
    # Majority vote: if 3+ views agree on a label, accept even with lower confidence.
    if len(votes) >= 3:
        from collections import Counter
        label_counts = Counter(labels)
        most_common, count = label_counts.most_common(1)[0]
        if count >= 3:
            matching = [v[1] for v in votes if v[0] == most_common]
            return most_common, min(matching)
    return None


def function_views(crop):
    yield 'crop', crop
    clahe = cv2.createCLAHE(clipLimit=2., tileGridSize=(3, 3))
    yield 'contrast', clahe.apply(crop)
    yield 'local', ocr.normalize_keycap_background(crop)
