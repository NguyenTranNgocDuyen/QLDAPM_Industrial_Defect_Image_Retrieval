"""Generate deterministic, labelled synthetic US ANSI keyboard inspections."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'image-processing'))

from keyboard_vision.ansi_layout import SLOTS
from keyboard_vision.function_row import FUNCTION_SLOTS
from keyboard_vision.positions import project_box

KINDS = ('full_size', 'tkl', 'compact')
PALETTES = (
    (47, 77, 240), (96, 182, 20), (62, 101, 242), (140, 217, 27),
    (40, 84, 245), (103, 200, 24), (55, 68, 248), (153, 227, 32),
    (75, 115, 243), (115, 190, 26),
)
WRONG_CASES = (
    {'Q': 'W', 'W': 'Q'}, {'A': 'Z', 'Z': 'A'}, {'R': 'T', 'T': 'R', 'F': 'G', 'G': 'F',
                                          'V': 'B', 'B': 'V', 'O': 'P', 'P': 'O'},
    {'K': 'X'}, {'B': 'N', 'N': 'B', 'E': 'S', 'S': 'E'},
)


def write_image(path, image):
    ok, data = cv2.imencode('.png', image)
    if not ok:
        raise OSError(f'Cannot encode {path}')
    path.write_bytes(data.tobytes())


def render_sample(board, index, condition, directory, *, swaps=None, function_row=False):
    rng = np.random.default_rng(17820 + board * 317 + index)
    kind = KINDS[board % 3]
    frame_width = (23, 19, 15.6)[board % 3]
    body, cap, ink = PALETTES[board]
    pitch = 47 + board % 5
    row_pitch = 49 + board % 4
    left, top = 23, 34
    if function_row:
        top += row_pitch
    width, height = round(frame_width * pitch) + 2 * left, 4 * row_pitch + top + 64
    image = np.full((height, width, 3), 123, np.uint8)
    cv2.rectangle(image, (7, 7), (width - 8, height - 8), (body,) * 3, -1)
    cv2.rectangle(image, (7, 7), (width - 8, height - 8), (194,) * 3, 2)

    if swaps is None:
        swaps = WRONG_CASES[index % len(WRONG_CASES)] if condition == 'wrong' else {}
    missing = ('Q', 'G', 'C')[index % 3] if condition == 'confounder' and index % 2 == 0 else None
    damaged = ('Y', 'J', 'V')[index % 3] if condition == 'confounder' and not missing else None
    case = condition
    if condition == 'insufficient':
        case = ('blur', 'glare', 'crop')[index % 3]
    boxes, labels = [], []
    font = (cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX, cv2.FONT_HERSHEY_COMPLEX)[board % 3]

    def draw_key(box, legend, *, scar=False, scale_override=None):
        x1, y1, x2, y2 = box
        color = int(np.clip(cap + rng.integers(-7, 8), 0, 255))
        cv2.rectangle(image, (x1 + 1, y1 + 2), (x2 + 1, y2 + 1), (max(0, body - 16),) * 3, -1)
        cv2.rectangle(image, (x1, y1), (x2 - 1, y2 - 1), (color,) * 3, -1)
        cv2.rectangle(image, (x1, y1), (x2 - 1, y2 - 1), (min(255, color + 22),) * 3, 1)
        scale = 0.74 + rng.uniform(0, 0.16) if len(legend) == 1 else 0.36
        if scale_override is not None:
            scale = scale_override
        thickness = 2 if len(legend) == 1 else 1
        (tw, th), _ = cv2.getTextSize(legend, font, scale, thickness)
        tx = x1 + ((x2 - x1 - tw) // 2 if board % 2 else 7)
        if not legend:
            return
        ty = y1 + (y2 - y1 + th) // 2 if board % 2 else y1 + th + 5
        cv2.putText(image, legend, (tx, ty), font, scale, (ink,) * 3, thickness, cv2.LINE_AA)
        if scar:
            cv2.line(image, (x1 + 4, y2 - 6), (x2 - 5, y1 + 4), (color - 18,) * 3, 3, cv2.LINE_AA)

    legends = {'Grave': '`', 'Backslash': '\\', 'Left Shift': 'Shift', 'Right Shift': 'Shift', 'Caps Lock': 'Caps'}
    for slot in SLOTS:
        jitter_x, jitter_y = rng.integers(-1, 2, 2)
        x = left + slot.center_x * pitch + jitter_x
        y = top + slot.row * row_pitch + jitter_y
        key_width, key_height = slot.width * pitch - 6, row_pitch - 8
        box = (round(x - key_width / 2), round(y - key_height / 2),
               round(x + key_width / 2), round(y + key_height / 2))
        legend = swaps.get(slot.label, slot.label)
        if slot.label == missing:
            draw_key(box, '')
            status = 'missing'
        else:
            draw_key(box, legends.get(legend, legend), scar=slot.label == damaged)
            status = 'damaged' if slot.label == damaged else 'ok'
        boxes.append({'bbox': list(map(int, box)), 'confidence': 0.96, 'status': status})
        if slot.letter:
            labels.append({'expected': slot.label, 'observed': legend if status != 'missing' else None, 'bbox': box})

    # Neutral lower row and non-ANSI-block keys supply realistic distractors.
    for unit, width_units in ((0.7, 1.25), (2.0, 1.25), (3.3, 1.25), (7.0, 5.8), (11, 1.25), (12.5, 1.25), (14.1, 1.25)):
        x = left + unit * pitch
        y = top + 4 * row_pitch
        box = (round(x - width_units * pitch / 2 + 3), y - 19,
               round(x + width_units * pitch / 2 - 3), y + 19)
        draw_key(box, '')
    for column in range((7, 3, 0)[board % 3]):
        for row in range(4):
            x, y = left + (15.9 + column) * pitch, top + row * row_pitch
            box = (round(x - pitch / 2 + 3), y - 20, round(x + pitch / 2 - 3), y + 20)
            draw_key(box, str(column))
            boxes.append({'bbox': list(box), 'confidence': 0.90, 'status': 'ok'})

    if function_row:
        y = top - row_pitch
        for slot in FUNCTION_SLOTS:
            x = left + slot.center_x * pitch
            box = (round(x - pitch / 2 + 3), y - 15, round(x + pitch / 2 - 3), y + 15)
            draw_key(box, swaps.get(slot.label, slot.label), scale_override=.52)
            boxes.append({'bbox': list(box), 'confidence': .96, 'status': 'ok'})

    if condition == 'confounder':
        duplicate = dict(boxes[19])
        duplicate['confidence'] = 0.36
        boxes.append(duplicate)
        boxes.append({'bbox': [width - 31, height - 33, width - 17, height - 18], 'confidence': 0.48, 'status': 'ok'})
    if case == 'crop':
        erase = left + 2 * pitch
        image[:, :erase] = 123
        boxes = [box for box in boxes if box['bbox'][0] >= erase]
    if case == 'glare':
        image[:, :round(width * 0.45)] = 255
    if case == 'blur':
        image = cv2.GaussianBlur(image, (23, 23), 8)
    if condition != 'insufficient' and index % 4 == 1:
        gradient = np.linspace(0.82, 1.08, width, dtype=np.float32)[None, :, None]
        image = np.clip(image.astype(np.float32) * gradient, 0, 255).astype(np.uint8)

    # Keep annotations in rectified coordinates, then project labels back to the captured view.
    corners = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
    if index % 3 == 1:
        target = corners + np.float32([[11, 14], [22, 2], [15, 16], [2, 23]])
        h = cv2.getPerspectiveTransform(corners, target)
        source = cv2.warpPerspective(image, h, (width + 25, height + 26), borderValue=(125, 125, 125))
    else:
        h = np.eye(3)
        source = image
    for label in labels:
        label['bbox'] = project_box(label['bbox'], h, source.shape)

    name = f'synthetic-{board:02d}-{index:02d}'
    image_path = f'images/{name}.png'
    rectified_path = f'images/{name}-rectified.png' if source is not image else image_path
    write_image(directory / image_path, source)
    if source is not image:
        write_image(directory / rectified_path, image)
    return {
        'id': name, 'boardId': f'synthetic-{board:02d}', 'format': kind,
        'split': 'evaluation' if 1 <= board <= 8 else 'calibration',
        'origin': 'synthetic', 'source': 'Generated by make_model3_fixtures.py (seeded drawings)',
        'license': 'project-generated synthetic fixture',
        'condition': condition, 'case': case, 'eligible': condition != 'insufficient',
        'image': image_path, 'rectifiedImage': rectified_path, 'rectifiedToSource': h.tolist(),
        'detections': boxes, 'labels': labels,
    }


def generate(directory: Path):
    (directory / 'images').mkdir(parents=True, exist_ok=True)
    samples = []
    for board in range(10):
        counts = (5, 4 if board <= 6 else 3, 2 if board <= 7 else 1, 2 if board <= 7 else 1)
        if board in (0, 9):
            counts = (5, 5, 2, 2)
        checks = [kind for kind, count in zip(('normal', 'wrong', 'confounder', 'insufficient'), counts)
                  for _ in range(count)]
        for index, condition in enumerate(checks):
            samples.append(render_sample(board, index, condition, directory))
    manifest = directory / 'manifest.json'
    manifest.write_text(json.dumps({'version': 1, 'samples': samples}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(manifest)
    print(dict(Counter(sample['condition'] for sample in samples if sample['split'] == 'evaluation')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    generate(parser.parse_args().output_dir)


if __name__ == '__main__':
    main()
