"""Evaluate KeyboardQuadLocalizer.

Dataset BSX/RSI has no outer-corner labels, so two modes are supported:

  1. --csv gt.csv        real ground truth (columns: image,tl_x,tl_y,...,bl_y,notes)
  2. --synthetic DIR     take keyboard crops from DIR, paste each onto a cluttered
                         background with a random perspective; the ground truth is
                         known exactly. Good for a first sanity check only --
                         it does NOT replace hand-labelled real photos.

Run from image-processing/:
  python -m scripts.eval_keyboard_quad --synthetic path/to/crops --n 30 --out outputs/thuy-model1-eval
"""
from __future__ import annotations

import argparse, csv, json, random, sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from keyboard_vision.quad_localizer import KeyboardQuadLocalizer          # noqa: E402
from keyboard_vision.yolo_quad_localizer import YoloKeyboardQuadLocalizer  # noqa: E402
from scripts.keyboard.label_quad import read_image                         # noqa: E402
from shared_vision.perspective import correct_perspective, draw_corners   # noqa: E402


def crop_nonblack(img):
    ys, xs = np.where(img.max(axis=2) > 25)
    return img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def synth_scene(kb, rng, size=(960, 1280), tilt=0.15, clutter_gap=40):
    """Return (scene, gt_corners TL,TR,BR,BL): keyboard warped onto a cluttered desk.

    Retries until all four corners lie fully inside the frame (a keyboard cut by the
    image border has no meaningful ground-truth corner). Clutter rectangles are kept
    ``clutter_gap`` px away from the keyboard; touching clutter is a separate, known
    hard case (see the limitations in the guide).
    """
    H, W = size
    h, w = kb.shape[:2]
    for _ in range(50):
        s = rng.uniform(0.45, 0.80) * min(W / w, H / h)
        w2, h2 = w * s, h * s
        cx, cy = W / 2 + rng.uniform(-60, 60), H / 2 + rng.uniform(-40, 40)
        base = np.array([[-w2 / 2, -h2 / 2], [w2 / 2, -h2 / 2], [w2 / 2, h2 / 2], [-w2 / 2, h2 / 2]])
        jit = rng.uniform(-tilt, tilt, (4, 2)) * [w2, h2]
        ang = np.radians(rng.uniform(-12, 12))
        R = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
        gt = ((base + jit) @ R.T + [cx, cy]).astype(np.float32)
        if gt[:, 0].min() > 8 and gt[:, 0].max() < W - 9 and gt[:, 1].min() > 8 and gt[:, 1].max() < H - 9 \
                and cv2.isContourConvex(gt.reshape(-1, 1, 2)):
            break
    else:
        raise RuntimeError('could not place keyboard inside frame')

    bg = np.full((H, W, 3), rng.integers(70, 200), np.uint8)
    noise = rng.integers(0, 40, (H // 8, W // 8, 3)).astype(np.uint8)
    bg = cv2.add(bg, cv2.resize(noise, (W, H), interpolation=cv2.INTER_CUBIC))
    keep_out = np.zeros((H, W), np.uint8)
    cv2.fillConvexPoly(keep_out, gt.astype(np.int32), 255)
    keep_out = cv2.dilate(keep_out, np.ones((2 * clutter_gap + 1,) * 2, np.uint8))
    for _ in range(8):                                   # desk clutter
        x, y = int(rng.integers(0, W - 40)), int(rng.integers(0, H - 20))
        x2, y2 = min(W - 1, x + int(rng.integers(40, 260))), min(H - 1, y + int(rng.integers(20, 160)))
        if keep_out[y:y2, x:x2].any():
            continue
        cv2.rectangle(bg, (x, y), (x2, y2), tuple(int(v) for v in rng.integers(20, 235, 3)), -1)

    src = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float32)
    M = cv2.getPerspectiveTransform(src, gt)
    warped = cv2.warpPerspective(kb, M, (W, H))
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), M, (W, H))
    scene = np.where(mask[..., None] > 0, warped, bg)
    return scene, gt


def corner_error(pred, gt, shape):
    """Mean normalized vertex distance after best cyclic corner alignment.

    Quad geometry is unchanged by choosing a different first vertex. The
    canonical TL/TR/BR/BL start can be ambiguous for steeply tilted keyboards,
    so compare all four clockwise cyclic alignments instead of penalizing a
    pure start-index rotation as a large localization error.
    """
    diag = float(np.hypot(*shape[:2]))
    pred = np.asarray(pred, np.float32).reshape(4, 2)
    gt = np.asarray(gt, np.float32).reshape(4, 2)
    return min(float(np.linalg.norm(pred - np.roll(gt, shift, axis=0), axis=1).mean() / diag)
               for shift in range(4))


def quad_iou(pred, gt):
    pred = np.asarray(pred, np.float32).reshape(-1, 1, 2)
    gt = np.asarray(gt, np.float32).reshape(-1, 1, 2)
    area_p, area_g = cv2.contourArea(pred), cv2.contourArea(gt)
    intersection, _ = cv2.intersectConvexConvex(pred, gt)
    union = area_p + area_g - intersection
    return float(intersection / union) if union > 0 else 0.0


def load_csv(path):
    for r in csv.DictReader(open(path, encoding='utf-8')):
        gt = np.array([[r['tl_x'], r['tl_y']], [r['tr_x'], r['tr_y']],
                       [r['br_x'], r['br_y']], [r['bl_x'], r['bl_y']]], np.float32)
        yield r['image'], gt, r.get('notes', ''), r.get('group_id') or 'ungrouped'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--csv'); ap.add_argument('--images', help='folder for --csv images')
    ap.add_argument('--synthetic'); ap.add_argument('--n', type=int, default=30)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--ok-error', type=float, default=0.03, help='mean corner error / diagonal considered usable')
    ap.add_argument('--min-iou', type=float, default=0.70, help='quad IoU considered usable; configure per review')
    ap.add_argument('--weights', help='.pt YOLO-seg weights; omit to evaluate the OpenCV baseline')
    ap.add_argument('--out', default='outputs/thuy-model1-eval')
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(a.seed); random.seed(a.seed)

    samples = []
    if a.csv:
        for name, gt, notes, group in load_csv(a.csv):
            samples.append((name, read_image(Path(a.images or '.') / name), gt, notes, group))
    elif a.synthetic:
        files = sorted(p for p in Path(a.synthetic).iterdir() if p.suffix.lower() in {'.jpg', '.jpeg', '.png'})
        for i in range(a.n):
            kb = crop_nonblack(cv2.imread(str(random.choice(files))))
            scene, gt = synth_scene(kb, rng)
            name = f'synthetic_{i:03d}.jpg'; cv2.imwrite(str(out / name), scene)
            samples.append((name, scene, gt, 'synthetic', 'synthetic'))
    else:
        ap.error('need --csv or --synthetic')

    loc = YoloKeyboardQuadLocalizer(weights=a.weights) if a.weights else KeyboardQuadLocalizer(); rows = []
    for name, img, gt, notes, group in samples:
        if img is None:
            continue
        r = loc.localize(img)
        row = {'image': name, 'status': r.status, 'confidence': r.confidence, 'ms': round(r.elapsed_ms, 1),
               'error': None, 'iou': None, 'group_id': group, 'usable': False,
               'source': r.scores.get('source', 'opencv_baseline'),
               'mask_quad_failure': bool(r.scores.get('source') == 'opencv_fallback' or
                                          any('Mask của model' in reason or 'Model không thấy' in reason for reason in r.reasons)),
               'reason': '; '.join(r.reasons), 'notes': notes}
        if r.detected:
            row['error'] = round(corner_error(r.corners, gt, img.shape), 4)
            row['iou'] = round(quad_iou(r.corners, gt), 4)
            row['usable'] = row['error'] <= a.ok_error and row['iou'] >= a.min_iou
            vis = draw_corners(img, r.corners)
            cv2.polylines(vis, [gt.astype(np.int32).reshape(-1, 1, 2)], True, (255, 255, 255), 1, cv2.LINE_AA)
            cv2.imwrite(str(out / f'{Path(name).stem}_debug.jpg'), vis)
            cv2.imwrite(str(out / f'{Path(name).stem}_rectified.jpg'), correct_perspective(img, r.corners).image)
        rows.append(row)

    det = [r for r in rows if r['status'] == 'detected']
    errs = [r['error'] for r in det]
    summary = {'images': len(rows), 'detected_rate': round(len(det) / max(len(rows), 1), 3),
               'pipeline_failure_rate': round(1 - len(det) / max(len(rows), 1), 3),
               'mask_to_quad_failure_rate': round(sum(r['mask_quad_failure'] for r in rows) / max(len(rows), 1), 3),
               'usable_rate': round(sum(r['usable'] for r in rows) / max(len(rows), 1), 3),
               'mean_corner_error': round(float(np.mean(errs)), 4) if errs else None,
               'median_corner_error': round(float(np.median(errs)), 4) if errs else None,
               'mean_ms': round(float(np.mean([r['ms'] for r in rows])), 1) if rows else None,
               'ok_error_threshold': a.ok_error, 'min_iou_threshold': a.min_iou,
               'groups': len(set(r['group_id'] for r in rows))}
    with open(out / 'results.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    (out / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding='utf-8')
    grouped = {}
    for row in rows:
        grouped.setdefault(row['group_id'], []).append(row)
    with open(out / 'groups.csv', 'w', newline='', encoding='utf-8') as f:
        fields = ['group_id', 'images', 'failure_rate', 'mask_to_quad_failure_rate', 'usable_rate', 'mean_corner_error', 'mean_iou']
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader()
        for group, group_rows in sorted(grouped.items()):
            valid = [r for r in group_rows if r['error'] is not None]
            w.writerow({'group_id': group, 'images': len(group_rows),
                        'failure_rate': round(1 - len(valid) / len(group_rows), 3),
                        'mask_to_quad_failure_rate': round(sum(r['mask_quad_failure'] for r in group_rows) / len(group_rows), 3),
                        'usable_rate': round(sum(r['usable'] for r in group_rows) / len(group_rows), 3),
                        'mean_corner_error': round(float(np.mean([r['error'] for r in valid])), 4) if valid else '',
                        'mean_iou': round(float(np.mean([r['iou'] for r in valid])), 4) if valid else ''})
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    for r in rows:
        if not r['usable']:
            print('FAIL', r['image'], r['status'], r['error'], r['reason'])


if __name__ == '__main__':
    main()
