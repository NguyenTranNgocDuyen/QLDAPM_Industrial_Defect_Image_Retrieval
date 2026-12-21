"""Extract grayscale glyph views and detect aligned dots for I/L recognition."""

import cv2
import numpy as np


def glyph_views(crop, *, trace=None):
    scale = 64 / min(crop.shape)
    image = cv2.resize(crop, None, fx=scale, fy=scale,
                       interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
    height, width = image.shape
    margin_y, margin_x = round(height * .06), round(width * .06)
    image = image[margin_y:height - margin_y, margin_x:width - margin_x]
    height, width = image.shape
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                      (round(width * .30) | 1, round(height * .30) | 1))
    if trace is not None:
        trace['residuals'] = {}
    candidates = []
    for polarity in (cv2.MORPH_BLACKHAT, cv2.MORPH_TOPHAT):
        residual = cv2.morphologyEx(image, polarity, kernel)
        if trace is not None:
            trace['residuals'][polarity] = residual
        threshold, _ = cv2.threshold(residual, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        strong = residual >= max(9, threshold)
        _, labels, stats, _ = cv2.connectedComponentsWithStats((residual >= max(4, .52 * threshold)).astype('uint8'))
        supported = np.bincount(labels[strong], minlength=len(stats))
        for component, (x, y, w, h, area) in enumerate(stats[1:], 1):
            if min(x, y, width - x - w, height - y - h) < 1:
                continue
            if not (.10 * height <= h <= .65 * height and w <= .62 * width and area >= 12):
                continue
            # A serifless I or l may be only a few pixels wide after resizing.
            if w < .05 * width and h < .20 * height:
                continue
            if supported[component] < max(4, .12 * area):
                continue
            center_x, center_y = (x + w / 2) / width, (y + h / 2) / height
            pixels = residual[y:y+h, x:x+w][labels[y:y+h, x:x+w] == component]
            strength = np.percentile(pixels, 85)
            score = np.sqrt(area) * strength * (1 - .8 * abs(center_y - .43)) * (1 - .6 * abs(center_x - .43))
            candidates.append((score, component, labels, stats, residual, strength))
    if not candidates:
        return None
    _, component, labels, stats, residual, strength = max(candidates, key=lambda candidate: candidate[0])
    x, y, w, h, area = map(int, stats[component])
    mask = labels == component
    # Keep a dot above a narrow stroke if its size and horizontal alignment fit.
    if w <= .65 * h:
        for other, (left, top, dw, dh, count) in enumerate(stats[1:], 1):
            gap = y - top - dh
            if (0 <= gap <= .55 * h and .07 * area <= count <= .45 * area
                    and dw <= .95 * w + 2 and dh <= .55 * h
                    and abs(left + dw / 2 - (x + w / 2)) <= .45 * w):
                mask |= labels == other
    if trace is not None:
        trace['residual'] = residual
        trace['mask'] = 255 * mask.astype('uint8')
    ys, xs = np.nonzero(mask)
    ink = np.where(mask, residual / strength, 0)[ys.min():ys.max()+1, xs.min():xs.max()+1]
    # Present two grayscale versions with different stroke weights.
    border = max(3, round(.18 * ink.shape[0]))
    soft = 255 - np.clip(ink * 200, 0, 235).astype('uint8')
    firm = 255 - np.clip(ink**1.4 * 245, 0, 255).astype('uint8')
    return tuple(cv2.copyMakeBorder(view, border, border, border, border,
                                    cv2.BORDER_CONSTANT, value=255) for view in (soft, firm))


def has_aligned_dot(components):
    if len(components) != 2:
        return False
    dot, stem = sorted(components, key=lambda box: box[1])
    x, y, w, h, area = dot
    sx, sy, sw, sh, stem_area = stem
    return (sh >= 2 * h and 0 <= sy-y-h <= .6*sh
            and 0.06 * stem_area <= area <= .42 * stem_area
            and abs(x+w/2-sx-sw/2) <= .60*sw)


def i_l_shape(mask, residual, *, lowercase):
    """Return a shape hypothesis. OCR must still support the glyph."""
    x, y, width, height = cv2.boundingRect(mask)
    interior = mask[y:y + height, x:x + width] > 0
    if lowercase and width > .42 * height:
        return None
    if not lowercase and width > .28 * height:
        density = np.count_nonzero(interior, axis=1)
        middle = np.median(density[height // 3:2 * height // 3])
        bottom = np.max(density[3 * height // 4:])
        top = np.max(density[:height // 4])
        return 'L' if bottom >= 1.7 * middle and top <= 1.45 * middle else None

    strength = residual[y:y + height, x:x + width]
    peak = np.percentile(strength[interior], 95)
    shapes = []
    for fraction in (.60, .70):
        strong = ((strength >= fraction * peak) & interior).astype(np.uint8)
        _, _, stats, _ = cv2.connectedComponentsWithStats(strong)
        shapes.append(stats[1:])
    if lowercase:
        if all(has_aligned_dot(components) for components in shapes):
            return 'i'
        if all(len(components) == 1 and components[0, 3] >= 3 * components[0, 2] for components in shapes):
            return 'l'
    elif all(len(components) == 1 for components in shapes):
        return 'I'
    return None


