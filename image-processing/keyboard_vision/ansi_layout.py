"""Geometry of US ANSI letter positions, independent of keycap legends."""

from dataclasses import dataclass
from itertools import pairwise

import numpy as np

from .pipeline import KeyCandidate

MAIN_BLOCK = (
    (('Grave', 1), *((c, 1) for c in '1234567890-='), ('Backspace', 2)),
    (('Tab', 1.5), *((c, 1) for c in 'QWERTYUIOP[]'), ('Backslash', 1.5)),
    (('Caps Lock', 1.75), *((c, 1) for c in "ASDFGHJKL;'"), ('Enter', 2.25)),
    (('Left Shift', 2.25), *((c, 1) for c in 'ZXCVBNM,./'), ('Right Shift', 2.75)),
)


@dataclass(frozen=True)
class Slot:
    label: str
    row: int
    column: int
    center_x: float
    width: float
    edge: int = 0

    @property
    def letter(self) -> bool:
        return len(self.label) == 1 and 'A' <= self.label <= 'Z'


def _make_slots(right_edge_reduction=0.0):
    slots = []
    for row_index, row in enumerate(MAIN_BLOCK):
        left = 0.0
        for column, (label, width) in enumerate(row):
            if column == len(row) - 1:
                width -= right_edge_reduction
            edge = 0
            if width >= 1.5:
                edge = -1 if column == 0 else 1
            slots.append(Slot(label, row_index, column, left + width / 2, width, edge))
            left += width
    return tuple(slots)


SLOTS = _make_slots()
# Some low-profile boards shorten the rightmost cap in each row by half a key unit.
NARROW_RIGHT_SLOTS = _make_slots(right_edge_reduction=0.5)
LETTER_SLOTS = tuple(slot for slot in SLOTS if slot.letter)
_SLOT_ROW = np.array([slot.row for slot in SLOTS])


def _same_key(a, b):
    x1, y1 = max(a.x, b.x), max(a.y, b.y)
    x2, y2 = min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    overlap = max(0, x2 - x1) * max(0, y2 - y1)
    return overlap >= 0.70 * min(a.w * a.h, b.w * b.h)


def _candidate_rows(keys):
    valid = [
        key for key in keys
        if key.status not in ('missing', 'key_missing')
        and np.isfinite((key.x, key.y, key.w, key.h, key.confidence)).all()
        and key.h >= 8 and key.w >= 8 and key.confidence >= 0.25
    ]
    if not valid:
        return []
    height = np.percentile([key.h for key in valid], 60)
    valid = [
        key for key in valid
        if 0.68 * height <= key.h <= 1.40 * height and 0.55 * key.h <= key.w <= 3.25 * key.h
    ]
    if len(valid) > 512:
        return []
    unique = []
    for key in sorted(valid, key=lambda key: (-key.confidence, -key.w * key.h, key.y, key.x)):
        if not any(_same_key(key, existing) for existing in unique):
            unique.append(key)

    rows = []
    for key in sorted(unique, key=lambda key: key.center[1]):
        if not rows or key.center[1] - np.median([item.center[1] for item in rows[-1]]) > 0.48 * height:
            rows.append([])
        rows[-1].append(key)
    return [sorted(row, key=lambda key: key.center[0]) for row in rows if len(row) >= 5]


def _assign(solver, points, widths, rows, left, pitch, top, row_pitch, cap_gap, slot_x, slot_width):
    dx = (points[:, 0] - left) / pitch - slot_x[:, None]
    dy = (points[:, 1] - top) / row_pitch - _SLOT_ROW[:, None]
    dw = (widths + cap_gap) / pitch - slot_width[:, None]
    valid = (abs(dx) <= 0.35) & (abs(dy) <= 0.35) & (abs(dw) <= 0.45)
    valid &= _SLOT_ROW[:, None] == rows
    cost = np.where(valid, dx * dx + dy * dy + 0.25 * dw * dw, 1.0)
    augmented = np.pad(cost, ((0, 0), (0, len(SLOTS))), constant_values=0.40)
    slot_ids, key_ids = solver(augmented)
    pairs = {
        int(slot_id): int(key_id)
        for slot_id, key_id in zip(slot_ids, key_ids)
        if key_id < len(points) and valid[slot_id, key_id]
    }
    return pairs, float(sum(1.0 - cost[s, k] for s, k in pairs.items()))


def _record_hypotheses(rows, slots, solver, hypotheses, full_block):
    slot_x = np.array([slot.center_x for slot in slots])
    slot_width = np.array([slot.width for slot in slots])
    edges = tuple(slot for slot in slots if slot.edge)
    for start in range(len(rows) - 3):
        window = rows[start:start + 4]
        y_values = np.array([np.median([key.center[1] for key in row]) for row in window])
        gaps = np.diff(y_values)
        if max(abs(gaps - np.median(gaps))) > 0.28 * np.median(gaps):
            continue
        row_pitch, top = np.polyfit(range(4), y_values, 1)
        boxes = [key for row in window for key in row]
        points = np.array([key.center for key in boxes])
        widths = np.array([key.w for key in boxes])
        row_ids = np.repeat(np.arange(4), [len(row) for row in window])
        cap_width = float(np.median(widths))
        pitches = [b.center[0] - a.center[0] for row in window for a, b in pairwise(row)]
        nearby = [gap for gap in pitches if 0.82 * cap_width <= gap <= 1.60 * cap_width]
        if len(nearby) < 12:
            continue
        base_pitch = float(np.median(nearby))

        for scale in (0.92, 0.96, 1.0, 1.04, 1.08):
            pitch = base_pitch * scale
            cap_gap = np.clip(pitch - cap_width, 0, 0.30 * pitch)
            offsets = []
            for anchor in edges:
                for key in window[anchor.row]:
                    measured = (key.w + cap_gap) / pitch
                    if measured >= 1.23 and abs(measured - anchor.width) <= 0.45:
                        offsets.append(key.center[0] - pitch * anchor.center_x)
            for offset in sorted(set(round(value / (0.12 * pitch)) for value in offsets)):
                left = offset * 0.12 * pitch
                pairs, score = _assign(solver, points, widths, row_ids,
                                       left, pitch, top, row_pitch, cap_gap, slot_x, slot_width)
                if len(pairs) < 23:
                    continue
                fitted_pitch, fitted_left = np.polyfit(
                    slot_x[list(pairs)], points[list(pairs.values()), 0], 1,
                )
                if 0.88 * base_pitch <= fitted_pitch <= 1.12 * base_pitch:
                    refined, refined_score = _assign(
                        solver, points, widths, row_ids, fitted_left,
                        fitted_pitch, top, row_pitch, np.clip(fitted_pitch - cap_width, 0, 0.30 * fitted_pitch),
                        slot_x, slot_width,
                    )
                    if refined_score > score:
                        pairs, score = refined, refined_score

                letters = {slots[s]: boxes[k] for s, k in pairs.items() if slots[s].letter}
                anchors = [slots[s] for s, k in pairs.items() if slots[s].edge and widths[k] >= 1.15 * cap_width]
                ansi_anchor = any(
                    slots[s].label in ('Left Shift', 'Enter') and widths[k] >= 1.78 * cap_width
                    for s, k in pairs.items()
                )
                if (len(letters) < 20 or any(sum(slot.row == row for slot in letters) < 5 for row in (1, 2, 3))
                        or {slot.edge for slot in anchors} != {-1, 1}
                        or len(anchors) < 3 or len({slot.row for slot in anchors}) < 2 or not ansi_anchor):
                    continue
                assignment = {SLOTS[s]: boxes[k] for s, k in pairs.items()} if full_block else letters
                signature = tuple(id(assignment.get(slot)) for slot in (SLOTS if full_block else LETTER_SLOTS))
                if signature not in hypotheses or score > hypotheses[signature][0]:
                    hypotheses[signature] = score, assignment


def match_ansi_layout(keys: list[KeyCandidate], *, full_block=False) -> dict[Slot, KeyCandidate] | None:
    """Fit one unambiguous main block to detections, with no OCR in the objective."""
    rows = _candidate_rows(keys)
    if len(rows) < 4:
        return None
    from scipy.optimize import linear_sum_assignment

    hypotheses = {}
    for slots in (SLOTS, NARROW_RIGHT_SLOTS):
        _record_hypotheses(rows, slots, linear_sum_assignment, hypotheses, full_block)

    ranked = sorted(hypotheses.values(), key=lambda result: result[0], reverse=True)
    if not ranked:
        return None
    best_score, best = ranked[0]
    for score, alternative in ranked[1:]:
        if best_score - score >= 1.0:
            break
        # Near-tied fits may disagree only about whether a marginal box is present.
        # Competing keyboards or different assignments for the same key are ambiguous.
        inverse = {id(key): slot for slot, key in alternative.items()}
        if (not any(id(key) in inverse for key in best.values())
                or any(id(key) in inverse and inverse[id(key)] != slot for slot, key in best.items())
                or any(slot in alternative and alternative[slot] is not key for slot, key in best.items())):
            return None
    return best
