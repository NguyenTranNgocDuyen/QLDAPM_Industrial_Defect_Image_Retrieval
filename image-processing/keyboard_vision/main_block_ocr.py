"""Read legends in the US ANSI main block without using their expected position."""
from functools import lru_cache
from string import ascii_uppercase, digits

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

PAIRS = dict(zip("~!@#$%^&*()_+{}|:\"<>?", "`1234567890-=[]\\;',./"))
NAMES = {"`": "Grave", "\\": "Backslash", "Return": "Enter", "Caps": "Caps Lock",
         "Delete": "Backspace", "⇥": "Tab", "⇪": "Caps Lock", "↵": "Enter",
         "⏎": "Enter", "⇧": "Shift", "⌫": "Backspace"}
WORDS = ("Tab", "Caps", "Caps Lock", "Enter", "Return", "Shift", "Backspace", "Delete")
BASE = ascii_uppercase + digits + "`-=[]\\;',./"
WORD_LABELS = {word.casefold().replace(" ", ""): word for word in WORDS}


def canonical(token):
    token = PAIRS.get(token, token)
    token = WORD_LABELS.get(token.casefold().replace(" ", ""), token)
    return NAMES.get(token, token)


def descriptor(mask):
    x, y, w, h = cv2.boundingRect(mask)
    if not w or not h:
        return None
    glyph = mask[y:y+h, x:x+w].astype(np.float32)
    scaled = cv2.resize(glyph, (48, 28), interpolation=cv2.INTER_AREA).flatten()
    return scaled / max(np.linalg.norm(scaled), 1e-8), np.log(w / h)


@lru_cache(maxsize=1)
def templates():
    vectors, aspects, tokens = [], [], []

    def add(token, pixels):
        desc = descriptor(np.uint8(pixels > 80))
        if desc is not None:
            vector, aspect = desc
            vectors.append(vector)
            aspects.append(aspect)
            tokens.append(token)

    legends = list(BASE + "".join(PAIRS)) + list(WORDS)
    for token in legends:
        for font in (cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX, cv2.FONT_HERSHEY_COMPLEX):
            for stroke in (1, 2):
                canvas = np.zeros((54, 220), np.uint8)
                cv2.putText(canvas, token, (3, 36), font, 1, 255, stroke, cv2.LINE_AA)
                add(token, canvas)
    for family, size in (("arial.ttf", 32), ("arial.ttf", 16), ("segoeui.ttf", 14),
                         ("DejaVuSans.ttf", 24), ("seguisym.ttf", 32)):
        try:
            font = ImageFont.truetype(family, size)
        except OSError:
            continue
        def render(text):
            canvas = Image.new("L", (220, 60))
            ImageDraw.Draw(canvas).text((2, 2), text, fill=255, font=font)
            return np.asarray(canvas)
        missing = render(chr(0x10FFFF))
        for token in legends + list("⇥⇪↵⏎⇧⌫"):
            pixels = render(token)
            if not np.array_equal(missing, pixels):
                add(token, pixels)
        for token in WORDS:
            add(token, render(token.lower()))
    return np.stack(vectors), np.array(aspects), np.array(tokens)


def ranks(mask):
    desc = descriptor(mask)
    if desc is None:
        return {}
    vector, aspect = desc
    bank, aspects, tokens = templates()
    scores = np.einsum('ij,j->i', bank, vector) * np.exp(-.28 * abs(aspects - aspect))
    scores_by_token = {}
    for idx in np.argpartition(scores, -32)[-32:]:
        token = tokens[idx]
        scores_by_token[token] = max(scores_by_token.get(token, 0.), float(scores[idx]))
    return scores_by_token


def winner(scores, minimum, gap):
    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    if not ordered or ordered[0][1] < minimum:
        return None
    if len(ordered) > 1 and ordered[0][1] - ordered[1][1] < gap:
        return None
    return ordered[0]


def ink_mask(image, *, inset=.08):
    h, w = image.shape
    my, mx = max(2, round(h * inset)), max(2, round(min(h, w) * inset))
    inner = image[my:h-my, mx:w-mx]
    if min(inner.shape) < 5:
        return None
    background = float(np.median(inner))
    residual = np.abs(inner.astype(np.float32) - background).astype(np.uint8)
    threshold, _ = cv2.threshold(residual, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(np.uint8(residual > max(9, threshold)))
    keep = np.zeros(len(stats), np.uint8)
    for i, (x,y,cw,ch,area) in enumerate(stats[1:],1):
        if area >= 2 and x > 0 and y > 0 and x+cw < inner.shape[1] and y+ch < inner.shape[0]:
            keep[i] = 1
    return keep[labels]


def _small_mark(component, cap_height):
    _, _, width, height, area = component
    if min(width, height) < 4 or height > .29 * cap_height or area < .57 * width * height:
        return None
    ratio = height / width
    if .78 <= ratio <= 1.21:
        return '.'
    if 1.38 <= ratio <= 1.85:
        return ','
    return None


def _punctuation_shape(mask):
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    components = sorted(stats[1:], key=lambda component: component[1])
    if len(components) == 1:
        mark = components[0]
        if mark[1] + .5 * mark[3] >= .58 * mask.shape[0]:
            return _small_mark(mark, mask.shape[0])
    if len(components) == 2:
        top, bottom = components
        gap = bottom[1] - top[1] - top[3]
        offset = abs(top[0] + .5 * top[2] - bottom[0] - .5 * bottom[2])
        if (1 <= gap <= .6 * top[3] and offset <= .25 * bottom[2]
                and _small_mark(top, mask.shape[0]) == '.' and _small_mark(bottom, mask.shape[0]) == ','):
            return ';'
    return None


def _diagonal_shape(mask):
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count != 2:
        return None
    x, y, width, height, _ = stats[1]
    if (not .52 <= height / mask.shape[0] <= .9 or not .40 <= width / height <= 1.
            or not .25 <= (x + width / 2) / mask.shape[1] <= .75):
        return None
    ys, xs = np.nonzero(mask)
    slope, offset = np.polyfit(ys, xs, 1)
    if .38 <= abs(slope) <= .85 and np.percentile(abs(xs - (slope * ys + offset)), 95) <= .085 * height:
        return '\\' if slope > 0 else '/'
    return None


def _shape_vote(image, mask, minimum):
    if mask is None:
        return None
    if not mask.any():
        # A glyph may end at the standard inset, even though it is clear of the cap rim.
        wide_mask = ink_mask(image, inset=.04)
        if wide_mask is None:
            return None
        diagonal = _diagonal_shape(wide_mask)
        if diagonal is None:
            return None
        score = ranks(wide_mask).get(diagonal, 0.)
        return (canonical(diagonal), score) if score >= minimum else None

    scores = ranks(mask)
    punct = _punctuation_shape(mask)
    if punct and scores.get(punct, 0.) >= minimum:
        return punct, scores[punct]

    # A tall glyph with a closed counter cannot be a dot, comma or accent.
    _, _, _, height = cv2.boundingRect(mask)
    _, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if height < .36 * mask.shape[0] or hierarchy is None or not np.any(hierarchy[0, :, 3] >= 0):
        return None
    canonical_scores = {}
    for token, score in scores.items():
        label = canonical(token)
        if label not in ('.', ',', 'Grave', "'", ';'):
            canonical_scores[label] = max(score, canonical_scores.get(label, 0.))
    vote = winner(canonical_scores, minimum, .035)
    return vote if vote and vote[0] in '04689' else None


def read_view(image, minimum):
    mask = ink_mask(image)
    if mask is None or mask.sum() < 5:
        return None
    rows = np.flatnonzero(mask.any(axis=1))
    # Paired legends may contain several disconnected strokes within either line.
    for cut in np.where(np.diff(rows) >= max(4, .07 * image.shape[0]))[0]:
        upper = ranks(mask[:rows[cut]+1])
        lower = ranks(mask[rows[cut+1]:])
        pairs = {canonical(base): (upper.get(shift, 0.) + lower.get(base, 0.)) / 2
                 for shift, base in PAIRS.items()
                 if min(upper.get(shift, 0.), lower.get(base, 0.)) >= .65}
        paired = winner(pairs, minimum, .045)
        if paired:
            return paired
    raw = ranks(mask)
    scores = {}
    for token, score in raw.items():
        name = canonical(token)
        scores[name] = max(score, scores.get(name, 0.))
    vote = winner(scores, minimum, .035)
    if vote and vote[0] in ('.', ',', 'Grave', "'"):
        # A few ink pixels cannot distinguish a dot, comma or short accent.
        _, _, w, h = cv2.boundingRect(mask)
        if min(w, h) < 4 or mask.sum() < 18:
            return None
    return vote


def read_stacked(mask, reader, minimum):
    rows = np.flatnonzero(mask.any(axis=1))
    if len(rows) < 6:
        return None
    split = np.argmax(np.diff(rows))
    if rows[split+1] - rows[split] < max(4, .07*mask.shape[0]):
        return None
    top, bottom = mask[:rows[split]+1], mask[rows[split+1]:]
    if min(cv2.boundingRect(part)[3] for part in (top,bottom)) < 4:
        return None
    return read_legend_pair(top, bottom, reader, minimum)


def read_legend_pair(top, bottom, reader, minimum, *, offset=False):
    evidence = []
    for part, symbols in ((top, ''.join(PAIRS)), (bottom, ''.join(PAIRS.values()))):
        scores = ranks(part)
        x,y,w,h = cv2.boundingRect(part)
        glyph = 255 - 255 * part[y:y+h, x:x+w]
        border = 4
        if offset:
            # Enlarge the isolated glyphs, keeping the separation between them.
            glyph = cv2.resize(glyph, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
            border = 5
        glyph = cv2.copyMakeBorder(glyph, border, border, border, border, cv2.BORDER_CONSTANT, value=255)
        with reader.lock:
            token = reader._recognize_glyph(glyph, symbols)
        support = 0. if offset else .64
        if (token and len(token.letter) == 1 and token.letter in symbols
                and token.confidence >= minimum and scores.get(token.letter, 0.) >= support):
            scores[token.letter] = max(scores.get(token.letter, 0.), token.confidence)
        evidence.append(scores)
    upper, lower = evidence
    pair_floor = .70 if offset else .68
    pairs = {canonical(base): (upper[shift] + lower[base])/2 for shift,base in PAIRS.items()
             if min(upper.get(shift, 0.), lower.get(base, 0.)) >= pair_floor}
    return winner(pairs, minimum, .045)


def read_offset_pair(mask, reader, minimum):
    if mask is None:
        return None
    columns = np.flatnonzero(mask.any(axis=0))
    if len(columns) < 5:
        return None
    gaps = np.flatnonzero(np.diff(columns) >= max(4, .09 * mask.shape[1]))
    if len(gaps) != 1:
        return None
    left_end = columns[gaps[0]]
    right_start = columns[gaps[0] + 1]
    left, right = mask[:, :left_end + 1], mask[:, right_start:]
    _, left_y, _, left_h = cv2.boundingRect(left)
    _, right_y, _, right_h = cv2.boundingRect(right)
    if (left_end > .30 * mask.shape[1] or left_h < 3 or right_h < 4
            or left_y + .5 * left_h >= right_y + .5 * right_h):
        return None
    return read_legend_pair(left, right, reader, minimum, offset=True)


def stacked_without_side_icon(mask, reader, minimum):
    columns = np.flatnonzero(mask.any(axis=0))
    groups = np.split(columns, np.where(np.diff(columns) >= max(4, .05 * mask.shape[1]))[0] + 1)
    if len(groups) != 2:
        return None
    candidates = []
    for group in groups:
        part = mask[:, group[0]:group[-1] + 1]
        if cv2.boundingRect(part)[3] < .38 * mask.shape[0]:
            continue
        vote = read_stacked(part, reader, minimum)
        if vote:
            candidates.append(vote)
    return candidates[0] if len(candidates) == 1 else None


def enhance_keycap(crop):
    enhanced = cv2.GaussianBlur(crop, (3, 3), .55)
    return cv2.LUT(enhanced, np.uint8(255 * (np.arange(256) / 255) ** .85))


def normalize_keycap_background(crop):
    background = cv2.GaussianBlur(crop, (0, 0), max(3., .09 * crop.shape[0]))
    return cv2.addWeighted(crop, 1.45, background, -1.45, 128)


def retry_unread_cap(crop, reader, minimum):
    """Retry an unread cap using its ink and relative glyph positions."""
    if not hasattr(reader, '_recognize_glyph'):
        return None
    local = read_cap(normalize_keycap_background(crop), reader, minimum)
    first, second = (read_offset_pair(ink_mask(view), reader, minimum)
                     for view in (crop, enhance_keycap(crop)))
    if first and second and first[0] == second[0]:
        if local and local[0] != first[0]:
            return None
        return first[0], min(first[1], second[1])
    return local


def read_cap(crop, reader, minimum):
    if reader is None:
        return None
    enhanced = enhance_keycap(crop)
    first, second = (read_view(view, minimum) for view in (crop, enhanced))
    if first and second and first[0] == second[0]:
        return first[0], min(first[1], second[1])
    # OCR can read a word in a typeface outside the template bank.
    if not hasattr(reader, "_recognize_glyph"):
        return None
    views = (crop, enhanced)
    masks = [ink_mask(view) for view in views]
    if all(mask is not None for mask in masks):
        paired = [read_stacked(mask, reader, minimum) for mask in masks]
        if all(paired) and paired[0][0] == paired[1][0]:
            return paired[0][0], min(v[1] for v in paired)
        paired = [stacked_without_side_icon(mask, reader, minimum) for mask in masks]
        if all(paired) and paired[0][0] == paired[1][0]:
            return paired[0][0], min(v[1] for v in paired)
    shaped = [_shape_vote(view, mask, minimum) for view, mask in zip(views, masks)]
    if all(shaped) and shaped[0][0] == shaped[1][0]:
        return shaped[0][0], min(v[1] for v in shaped)
    votes = []
    for view, mask in zip(views, masks):
        if mask is None or mask.sum() < 6:
            return None
        x, y, w, h = cv2.boundingRect(mask)
        # Reuse the ink bounds but retain antialiased edges for the OCR model.
        my = max(2, round(view.shape[0]*.08))
        mx = max(2, round(min(view.shape)*.08))
        glyph = view[my+y:my+y+h, mx+x:mx+x+w]
        bg = int(np.median(view))
        if bg < 128:
            glyph, bg = 255 - glyph, 255 - bg
        glyph = cv2.copyMakeBorder(glyph, 4,4,4,4,cv2.BORDER_CONSTANT,value=bg)
        with reader.lock:
            reading = reader._recognize_glyph(glyph, BASE + BASE.lower() + "".join(PAIRS))
        if reading is None or reading.confidence < minimum:
            return None
        token = reading.letter.strip()
        token = WORD_LABELS.get(token.casefold().replace(" ", ""), token.upper())
        if token not in WORDS and (len(token) != 1 or token not in BASE + "".join(PAIRS)):
            return None
        if token in ('.', ',', "'", chr(96)) and (min(w,h) < 4 or mask.sum() < 18):
            return None
        if token in ('0', 'O'):
            scores = ranks(mask)
            if abs(scores.get('O', 0.) - scores.get('0', 0.)) < .045:
                return None
        if len(token) == 1 and h >= 8:
            rows = np.flatnonzero(mask.any(axis=1))
            if any(np.diff(rows) >= max(5, .09*view.shape[0])):
                return None
        votes.append((canonical(token), reading.confidence))
    if votes[0][0] == votes[1][0] and all(not v or v[0] == votes[0][0] for v in (first, second)):
        return votes[0][0], min(v[1] for v in votes)
    return None


def read_primary_legend(crop, reader, minimum):
    mask = ink_mask(crop)
    if mask is None:
        return None
    rows = np.flatnonzero(mask.any(axis=1))
    bands = np.split(rows, np.where(np.diff(rows) >= max(4, .05 * crop.shape[0]))[0] + 1)
    if len(bands) != 2:
        return None
    primary, secondary = sorted(bands, key=len, reverse=True)
    start, end = primary[0], primary[-1] + 1
    if len(primary) < 1.7 * len(secondary) or len(primary) < 8:
        return None
    # A separate indicator dot or homing bar has fewer ink pixels than the legend.
    if mask[secondary].sum() > .45 * mask[primary].sum():
        return None
    margin = max(2, round(crop.shape[0] * .08))
    clean = np.full_like(crop, int(np.median(crop)))
    clean[margin + start:margin + end] = crop[margin + start:margin + end]
    vote = read_cap(clean, reader, minimum)
    if vote and (vote[0] in ascii_uppercase or vote[0] in map(canonical, WORDS)):
        return vote
    return None


def is_tall_straight_stroke(mask, image_height):
    x, y, width, height = cv2.boundingRect(mask)
    if height < .19 * image_height or width > .40 * height:
        return False
    ys, xs = np.nonzero(mask[y:y + height, x:x + width])
    if np.unique(ys).size < .9 * height:
        return False
    slope, offset = np.polyfit(ys, xs, 1)
    if abs(slope) > .32:
        return False
    deviations = np.abs(xs - (slope * ys + offset))
    return np.percentile(deviations, 95) <= max(2., .15 * height)


def single_letter_supported(image, letter, unrestricted):
    if unrestricted and unrestricted[0] == letter:
        return True
    mask = ink_mask(image)
    if mask is None or mask.sum() < 5:
        return False
    rows = np.flatnonzero(mask.any(axis=1))
    if np.any(np.diff(rows) >= max(5, .09 * image.shape[0])):
        return False
    scores = ranks(mask)
    if unrestricted:
        if letter == 'I' and unrestricted[0] in ('1', "'"):
            return is_tall_straight_stroke(mask, image.shape[0])
        return False
    return scores.get(letter, 0.) >= max(.65, max(scores.values(), default=0.) - .10)
