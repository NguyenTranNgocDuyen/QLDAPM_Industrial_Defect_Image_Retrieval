"""Recover legends with extra font templates and geometry-guided crops."""

from functools import lru_cache
from string import ascii_letters, digits

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import main_block_ocr as ocr


FONTS = (
    'arial.ttf', 'arialbd.ttf', 'ariali.ttf', 'arialbi.ttf', 'calibri.ttf', 'calibrib.ttf',
    'calibrii.ttf', 'segoeui.ttf', 'segoeuii.ttf', 'segoeuib.ttf', 'GOTHIC.TTF', 'GOTHICI.TTF',
    'GOTHICBI.TTF', 'verdana.ttf', 'tahoma.ttf', 'cambria.ttc', 'DejaVuSans.ttf',
)


@lru_cache(maxsize=3)
def rendered_templates(words, vocabulary=()):
    vocab = vocabulary or (ocr.WORDS if words else tuple(ocr.BASE + ''.join(ocr.PAIRS)))
    labels, vectors, aspects = [], [], []
    for filename in FONTS:
        for size in (12, 18, 28):
            try:
                font = ImageFont.truetype(filename, size)
            except OSError:
                continue
            for label in vocab:
                forms = (label, label.lower(), label.upper()) if words or vocabulary else (label,)
                for form in forms:
                    canvas = Image.new('L', (250, 65))
                    ImageDraw.Draw(canvas).text((2, 2), form, fill=255, font=font)
                    gray = np.asarray(canvas)
                    for threshold in (70, 145, 205):
                        shape = ocr.descriptor(np.uint8(gray >= threshold))
                        if shape is not None:
                            vector, aspect = shape
                            labels.append(ocr.canonical(label) if words else label)
                            vectors.append(vector)
                            aspects.append(aspect)
    if not vectors:
        return None
    return np.array(labels), np.stack(vectors), np.array(aspects)


def expanded_ranks(mask, *, words=False, vocabulary=()):
    shape = ocr.descriptor(mask)
    bank = rendered_templates(words, vocabulary)
    if shape is None or bank is None:
        return {}
    vector, aspect = shape
    labels, vectors, aspects = bank
    similarities = np.einsum('ij,j->i', vectors, vector) * np.exp(-.34 * abs(aspects - aspect))
    scores = {}
    count = min(50, len(similarities))
    for index in np.argpartition(similarities, -count)[-count:]:
        label = labels[index]
        scores[label] = max(float(similarities[index]), scores.get(label, 0.))
    return scores


def word_regions(mask):
    x, y, width, height = cv2.boundingRect(mask)
    if not width:
        return
    glyph = mask[y:y + height, x:x + width]
    yield glyph
    # A symbol below a word can contain a long horizontal arrow.
    for cut in range(max(6, round(.35 * height)), min(height - 2, round(.8 * height))):
        above, below = glyph[:cut], glyph[cut:]
        if below.sum() > 8 and np.max(below.sum(axis=1)) >= .42 * width and above.any():
            yield above
    # Some caps place a modifier symbol or an indicator to the right of the word.
    columns = glyph.sum(axis=0)
    for cut in range(max(12, round(.58 * width)), min(width - 3, round(.96 * width))):
        if columns[cut] <= .20 * columns.max() and glyph[:, cut:].sum() > 7:
            yield glyph[:, :cut]


def _word_scores(view):
    scores = {}
    for inset in (.04, .08, .12):
        mask = ocr.ink_mask(view, inset=inset)
        if mask is None:
            continue
        for region in word_regions(mask):
            _, _, width, height = cv2.boundingRect(region)
            if height < 6 or width < 1.25 * height:
                continue
            for word, score in expanded_ranks(region, words=True).items():
                scores[word] = max(scores.get(word, 0.), score)
    return scores


def contrast_view(crop):
    return cv2.createCLAHE(clipLimit=2., tileGridSize=(3, 3)).apply(crop)


def _read_text(view, bounds, reader):
    x, y, width, height = bounds
    glyph = view[y:y + height, x:x + width]
    if min(glyph.shape) < 4:
        return None
    if np.median(view) < 128:
        glyph = 255 - glyph
    glyph = cv2.resize(glyph, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    glyph = cv2.copyMakeBorder(glyph, 6, 6, 6, 6, cv2.BORDER_REPLICATE)
    with reader.lock:
        return reader._recognize_glyph(glyph, ascii_letters + ' ')


def _ink_bounds(view, mask, extra_y=0):
    x, y, w, h = cv2.boundingRect(mask)
    return (x + max(2, round(min(view.shape) * .08)),
            y + extra_y + max(2, round(view.shape[0] * .08)), w, h)


def _wide_word_ocr(crop, reader, minimum):
    votes = {}
    for view in (crop, contrast_view(crop), ocr.normalize_keycap_background(crop)):
        mask = ocr.ink_mask(view)
        if mask is None or not mask.any():
            continue
        vote = _read_text(view, _ink_bounds(view, mask), reader)
        if vote and vote.confidence >= minimum - .06:
            word = vote.letter.casefold().replace(' ', '')
            if word in ocr.WORD_LABELS:
                label = ocr.canonical(ocr.WORD_LABELS[word])
                votes.setdefault(label, []).append(vote.confidence)
    if len(votes) != 1:
        return None
    label, scores = next(iter(votes.items()))
    return (label, min(scores)) if len(scores) >= 2 and max(scores) >= max(.90, minimum) else None


def verify_keycap_reading(crop, vote, reader, minimum):
    """Resolve weak readings using evidence from the whole printed keycap."""
    label, score = vote
    if label in digits and score < .92:
        pair = [ocr.read_stacked(ocr.ink_mask(view), reader, minimum)
                for view in (crop, ocr.enhance_keycap(crop))]
        if (all(pair) and pair[0][0] == pair[1][0] and pair[0][0] in digits
                and min(v[1] for v in pair) >= max(.92, minimum)):
            return pair[0][0], min(v[1] for v in pair)
    # Guard against OCR misreading a letter as a digit (e.g. S→5, O→0).
    # Require the digit shape score to clearly exceed any letter shape score.
    # If the shapes are ambiguous (letter score within 0.015 of digit) and
    # OCR confidence is not very high, suppress the digit reading.
    if label in digits:
        mask = ocr.ink_mask(crop)
        if mask is not None:
            shape_scores = ocr.ranks(mask)
            digit_score = shape_scores.get(label, 0.)
            best_letter_score = max((shape_scores.get(c, 0.) for c in
                                     'ABCDEFGHIJKLMNOPQRSTUVWXYZ'), default=0.)
            # Suppress if: OCR confidence < 0.97 AND any letter shape is
            # within 0.015 of the digit shape (i.e. ambiguous shapes).
            if score < .97 and best_letter_score >= digit_score - .015 and best_letter_score >= .70:
                return None
    # Guard against OCR misreading one letter as another (e.g. H→A).
    # Only suppress when shape evidence is unambiguous and strongly disagrees.
    if label in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ' and score >= .92:
        mask = ocr.ink_mask(crop)
        if mask is not None:
            shape_scores = ocr.ranks(mask)
            # Only compare single uppercase letters/digits to avoid word bias.
            letter_scores = {k: v for k, v in shape_scores.items()
                             if len(k) == 1 and k in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'}
            if letter_scores:
                best_letter = max(letter_scores, key=letter_scores.get)
                best_letter_score = letter_scores[best_letter]
                label_shape = letter_scores.get(label, 0.)
                # Suppress only when: OCR label shape score is very low AND
                # a different letter scores clearly higher (gap >= 0.10).
                if (best_letter != label
                        and best_letter_score >= label_shape + .10
                        and best_letter_score >= .75
                        and label_shape < .72):
                    return None
    elif label == ',':
        local = ocr.normalize_keycap_background(crop)
        pair = [ocr.read_stacked(ocr.ink_mask(view), reader, minimum)
                for view in (local, ocr.enhance_keycap(local))]
        if all(v and v[0] == "'" for v in pair):
            return "'", min(v[1] for v in pair)
    elif label == '-' and crop.shape[1] >= 1.4 * crop.shape[0]:
        mask = ocr.ink_mask(crop)
        if mask is not None and cv2.boundingRect(mask)[3] > .16 * crop.shape[0]:
            return _wide_word_ocr(crop, reader, minimum)
    return vote


def recover_word(crop, minimum):
    if crop.shape[1] < 1.4 * crop.shape[0]:
        return None
    views = (crop, contrast_view(crop), ocr.normalize_keycap_background(crop))
    votes = [_word_vote(view, minimum) for view in views]
    for vote in votes:
        if vote is None:
            continue
        scores = sorted((other[1] for other in votes if other and other[0] == vote[0]), reverse=True)
        if len(scores) >= 2 and scores[0] >= max(.74, minimum - .065):
            return vote[0], scores[1]
    return None


def _stacked_vote(mask, minimum):
    if mask is None:
        return None
    rows = np.flatnonzero(mask.any(axis=1))
    if len(rows) < 8:
        return None
    split = np.argmax(np.diff(rows))
    if rows[split + 1] - rows[split] < max(4, .045 * mask.shape[0]):
        return None
    top, bottom = mask[:rows[split] + 1], mask[rows[split + 1]:]
    x1, _, w1, h1 = cv2.boundingRect(top)
    x2, _, w2, h2 = cv2.boundingRect(bottom)
    if min(h1, h2) < 4 or abs(x1 + .5*w1 - x2 - .5*w2) > .13*mask.shape[1]:
        return None
    upper, lower = expanded_ranks(top), expanded_ranks(bottom)
    if not upper or not lower:
        return None
    upper_floor = max(.71, max(upper.values()) - .09)
    lower_floor = max(.71, max(lower.values()) - .09)
    pairs = {ocr.canonical(base): (upper[shifted] + lower[base]) / 2 for shifted, base in ocr.PAIRS.items()
             if upper.get(shifted, 0.) >= upper_floor and lower.get(base, 0.) >= lower_floor}
    return ocr.winner(pairs, minimum, .035)


def recover_stacked(crop, minimum):
    views = (crop, contrast_view(crop), ocr.normalize_keycap_background(crop))
    votes = [vote for view in views if (vote := _stacked_vote(ocr.ink_mask(view), minimum))]
    if len(votes) >= 2 and len({vote[0] for vote in votes}) == 1:
        return votes[0][0], min(vote[1] for vote in votes)
    return None


def recover_with_contrast(crop, reader, minimum):
    mask = ocr.ink_mask(crop)
    if mask is None:
        return None
    evidence = ocr.read_stacked(mask, reader, minimum)
    if evidence is None:
        return None
    vote = ocr.read_cap(contrast_view(crop), reader, minimum)
    if vote and vote[0] == evidence[0]:
        return vote[0], min(evidence[1], vote[1])
    return None


def _word_vote(view, minimum):
    # Word templates compete only with other word templates. Require a separate
    # margin and agreement across two image preparations before accepting a label.
    return ocr.winner(_word_scores(view), max(.72, minimum - .10), .069)


def _recover_homing_letter(mask, minimum):
    rows = np.flatnonzero(mask.any(axis=1))
    if len(rows) < 10:
        return None
    split = np.argmax(np.diff(rows))
    if rows[split + 1] - rows[split] < 4:
        return None
    letter, marker = mask[:rows[split] + 1], mask[rows[split + 1]:]
    lx, _, lw, lh = cv2.boundingRect(letter)
    mx, _, mw, mh = cv2.boundingRect(marker)
    if not (lh >= 2.2 * mh and mw >= 2 * mh and abs(lx + lw / 2 - mx - mw / 2) <= .4 * lw):
        return None
    vote = ocr.winner(expanded_ranks(letter), minimum, .065)
    return vote if vote and vote[0] in ('F', 'J') else None


def _dominant_diagonal(mask, minimum):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if len(stats) not in (2, 3):
        return None
    index = np.argmax(stats[1:, cv2.CC_STAT_AREA]) + 1
    x, y, width, height, area = stats[index]
    if not .22 <= height / mask.shape[0] <= .52 or not .27 <= width / height <= .85:
        return None
    if mask.sum() - area > .75 * area:
        return None
    dominant = np.uint8(labels == index)
    ys, xs = np.nonzero(dominant)
    slope, offset = np.polyfit(ys, xs, 1)
    if not .23 <= abs(slope) <= .85 or np.percentile(abs(xs - (slope * ys + offset)), 95) > .14 * height:
        return None
    vote = ocr.winner(expanded_ranks(dominant), minimum, .052)
    symbol = '\\' if slope > 0 else '/'
    return (ocr.canonical(symbol), vote[1]) if vote and vote[0] == symbol else None


def recover_glyph(crop, minimum):
    votes = []
    for view in (crop, contrast_view(crop)):
        mask = ocr.ink_mask(view)
        if mask is None:
            return None
        vote = _recover_homing_letter(mask, minimum) or _dominant_diagonal(mask, minimum)
        if vote is None:
            return None
        votes.append(vote)
    if votes[0][0] == votes[1][0]:
        return votes[0][0], min(vote[1] for vote in votes)
    return None
