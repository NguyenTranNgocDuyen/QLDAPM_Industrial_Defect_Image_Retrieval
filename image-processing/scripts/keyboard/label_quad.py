"""Locally label keyboard outer quads as YOLO-seg polygons and pixel ground truth."""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from shared_vision.perspective import correct_perspective, order_corners

EXTS = {'.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff', '.webp'}
WINDOW = 'Keyboard quad labeler'
HEADER = 145
GUIDE = (
    'Trace the outer boundary of the complete key cluster incl. function row and numpad.',
    'Exclude touchpad, palm rest, hinge, screen and laptop shell.',
    'TL/TR/BR/BL follow image positions; at steep tilt, follow the true keyboard boundary.',
    'Occluded/off-frame: do not estimate; skip. Multiple keyboards: skip/exclude for current single-quad scope.',
    'Click 4 corners in any order; drag to adjust; Enter save; U undo; R reset; S skip; Q/Esc quit; X closes.',
)


def pixel_to_normalized(points, width, height):
    """Order source-pixel points TL/TR/BR/BL and convert them to YOLO units."""
    pts = order_corners(points).astype(np.float32)
    pts[:, 0] = np.clip(pts[:, 0] / width, 0.0, 1.0)
    pts[:, 1] = np.clip(pts[:, 1] / height, 0.0, 1.0)
    return pts


def normalized_to_pixel(points, width, height):
    """Convert normalized YOLO points back to source pixels in TL/TR/BR/BL order."""
    pts = np.asarray(points, dtype=np.float32).reshape(4, 2).copy()
    pts[:, 0] *= width
    pts[:, 1] *= height
    pts[:, 0] = np.clip(pts[:, 0], 0, width - 1)
    pts[:, 1] = np.clip(pts[:, 1], 0, height - 1)
    return order_corners(pts)


def read_image(path):
    with Image.open(path) as im:
        rgb = np.asarray(ImageOps.exif_transpose(im).convert('RGB'))
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def mark_provenance_labeled(provenance_path, relative_image):
    """Set only label_status; provenance decision/source/license remain intact."""
    provenance_path = Path(provenance_path)
    with provenance_path.open(newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    if 'image' not in fields:
        raise ValueError('provenance CSV must include an image column')
    if 'label_status' not in fields:
        fields.append('label_status')
    target = Path(relative_image).as_posix()
    found = False
    for row in rows:
        row.setdefault('label_status', 'unlabeled')
        if Path(row['image']).as_posix() == target:
            row['label_status'] = 'labeled'
            found = True
    if not found:
        print(f'WARNING: {target} has no provenance row; provenance unchanged.')
        return False
    temp = provenance_path.with_suffix(provenance_path.suffix + '.tmp')
    with temp.open('w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(provenance_path)
    return True


def provenance_group_id(provenance_path, relative_image):
    """Return the per-image group ID when a batch contains multiple scenes."""
    if not provenance_path:
        return ''
    target = Path(relative_image).as_posix()
    with Path(provenance_path).open(newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            if Path(row.get('image', '')).as_posix() == target:
                return (row.get('group_id') or '').strip()
    return ''


def list_images(folder, list_file=None):
    """List requested images without filtering by provenance decision.

    This intentionally permits a curated --list-file to include decision=hold;
    hold restrictions apply later during dataset construction.
    """
    folder = Path(folder)
    if list_file:
        files = []
        for raw in Path(list_file).read_text(encoding='utf-8-sig').splitlines():
            item = raw.strip()
            if not item or item.startswith('#'):
                continue
            path = Path(item)
            if not path.is_absolute():
                path = folder / path
            if path.suffix.lower() in EXTS and path.is_file():
                files.append(path)
            else:
                raise FileNotFoundError(f'Image in list does not exist or has unsupported extension: {item}')
        return files
    return sorted(p for p in folder.rglob('*') if p.suffix.lower() in EXTS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image_dir', type=Path)
    parser.add_argument('--propose', action='store_true', help='Seed points with KeyboardQuadLocalizer; Enter is still required to save.')
    parser.add_argument('--csv', type=Path, help='Ground-truth CSV (default: image_dir/gt.csv)')
    parser.add_argument('--label-dir', type=Path, help='Optional root for YOLO-seg .txt outputs; mirrors image paths. Default: beside each image.')
    parser.add_argument('--provenance', type=Path, help='Optional provenance.csv; only label_status is updated after a confirmed save.')
    parser.add_argument('--group-id', help='Override group identifier for every newly labeled image; otherwise use each image\'s provenance group_id.')
    parser.add_argument('--list-file', type=Path, help='Optional UTF-8 file listing images to label, relative to image_dir or absolute.')
    args = parser.parse_args()
    folder = args.image_dir
    try:
        files = list_images(folder, args.list_file)
    except FileNotFoundError as exc:
        parser.error(str(exc))
    if not files:
        parser.error(f'No supported images found under {folder}')
    csv_path = args.csv or folder / 'gt.csv'
    existing = {}
    if csv_path.exists():
        with csv_path.open(newline='', encoding='utf-8-sig') as f:
            existing = {row['image']: row for row in csv.DictReader(f)}
    fields = ['image', 'tl_x', 'tl_y', 'tr_x', 'tr_y', 'br_x', 'br_y', 'bl_x', 'bl_y', 'notes', 'group_id']
    proposals = None
    if args.propose:
        from keyboard_vision.quad_localizer import KeyboardQuadLocalizer
        proposals = KeyboardQuadLocalizer()

    state = {'points': [], 'drag': None, 'scale': 1.0, 'offset': (0, 0), 'image': None,
             'note_mode': False, 'notes': ''}
    def mouse(event, x, y, flags, _):
        ox, oy = state['offset']; scale = state['scale']
        px, py = (x - ox) / scale, (y - oy) / scale
        pts = state['points']
        if event == cv2.EVENT_LBUTTONDOWN:
            h, w = state['image'].shape[:2]
            if not (0 <= px <= w - 1 and 0 <= py <= h - 1):
                return
            if pts:
                d = [np.linalg.norm(np.asarray(p) - (px, py)) for p in pts]
                idx = int(np.argmin(d))
                if d[idx] < 14:
                    state['drag'] = idx; return
            if len(pts) < 4: pts.append((px, py))
        elif event == cv2.EVENT_MOUSEMOVE and flags & cv2.EVENT_FLAG_LBUTTON and state['drag'] is not None:
            pts[state['drag']] = (px, py)
        elif event == cv2.EVENT_LBUTTONUP:
            state['drag'] = None
    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(WINDOW, mouse)
    for path in files:
        rel = path.relative_to(folder).as_posix()
        if rel in existing:
            continue
        img = read_image(path); h, w = img.shape[:2]
        pts = []
        if proposals:
            proposal = proposals.localize(img)
            if proposal.detected:
                pts = [tuple(p) for p in proposal.corners]
                print(f'Proposal {rel}: {proposal.confidence:.3f}; inspect and confirm with Enter.')
        state.update(points=pts, image=img, note_mode=False, notes='')
        scale = min(1.0, 1400 / w, 850 / h)
        state['scale'] = scale
        while True:
            display = cv2.resize(img, None, fx=scale, fy=scale) if scale != 1 else img.copy()
            state['offset'] = (0, HEADER)
            shown = np.full((display.shape[0] + HEADER, display.shape[1], 3), 24, dtype=np.uint8)
            shown[HEADER:] = display
            for line_no, line in enumerate(GUIDE):
                cv2.putText(shown, line, (8, 19 + line_no * 19), cv2.FONT_HERSHEY_SIMPLEX, .43, (245,245,245), 1, cv2.LINE_AA)
            if state['note_mode']:
                cv2.putText(shown, 'Type notes here, then Enter to save (Backspace edits; Esc cancels notes)',
                            (8, 106), cv2.FONT_HERSHEY_SIMPLEX, .48, (0,220,255), 1, cv2.LINE_AA)
                cv2.putText(shown, state['notes'] + '|', (8, 128), cv2.FONT_HERSHEY_SIMPLEX, .55,
                            (255,255,255), 1, cv2.LINE_AA)
            for i, (x, y) in enumerate(state['points']):
                q = (round(x*scale), round(y*scale+HEADER))
                cv2.circle(shown, q, 6, (0,255,255), -1)
                cv2.putText(shown, str(i+1), (q[0]+7,q[1]-7), cv2.FONT_HERSHEY_SIMPLEX,.7,(0,255,255),2)
            if len(state['points']) >= 2:
                poly = np.round(np.asarray(state['points'])*scale).astype(np.int32)
                poly[:,1] += HEADER
                cv2.polylines(shown, [poly.reshape(-1,1,2)], len(poly)==4, (0,255,0), 2, cv2.LINE_AA)
            cv2.imshow(WINDOW, shown)
            if len(state['points']) == 4:
                try:
                    ordered = order_corners(state['points'])
                    preview = correct_perspective(img, ordered).image
                    cv2.imshow('Rectified preview (check bezel boundary)', cv2.resize(preview, (700, max(100, round(700*preview.shape[0]/preview.shape[1])))))
                except Exception as exc:
                    print(f'Invalid quad: {exc}')
            key = cv2.waitKey(20) & 0xFF
            try:
                window_closed = cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1
            except cv2.error:
                window_closed = True
            if window_closed:
                cv2.destroyAllWindows()
                return
            if state['note_mode']:
                if key in (10, 13):
                    notes = state['notes'].strip()
                    try: ordered = order_corners(state['points'])
                    except ValueError as exc:
                        print(exc); state['note_mode'] = False; continue
                    norm = pixel_to_normalized(ordered, w, h)
                    label_path = path.with_suffix('.txt')
                    if args.label_dir:
                        label_path = args.label_dir / path.relative_to(folder).with_suffix('.txt')
                    label_path.parent.mkdir(parents=True, exist_ok=True)
                    with label_path.open('w', encoding='utf-8') as f:
                        f.write('0 ' + ' '.join(f'{v:.6f}' for v in norm.reshape(-1)) + '\n')
                    group_id = args.group_id or provenance_group_id(args.provenance, rel)
                    row = {'image': rel, 'notes': notes, 'group_id': group_id}
                    for label, (x,y) in zip(('tl','tr','br','bl'), ordered):
                        row[label+'_x'] = f'{x:.2f}'; row[label+'_y'] = f'{y:.2f}'
                    existing[rel] = row
                    with csv_path.open('w', newline='', encoding='utf-8') as f:
                        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader()
                        writer.writerows(existing[k] for k in sorted(existing))
                    if args.provenance:
                        mark_provenance_labeled(args.provenance, rel)
                    break
                elif key in (8, 127):
                    state['notes'] = state['notes'][:-1]
                elif key in (27,):
                    state['note_mode'] = False; state['notes'] = ''
                elif 32 <= key <= 126:
                    state['notes'] += chr(key)
                continue
            if key in (10, 13):
                if len(state['points']) != 4:
                    print('Select four points first.'); continue
                try: ordered = order_corners(state['points'])
                except ValueError as exc: print(exc); continue
                state['note_mode'] = True; state['notes'] = ''
            elif key in (ord('u'), ord('U')):
                if state['points']: state['points'].pop()
            elif key in (ord('r'), ord('R')): state['points'].clear()
            elif key in (ord('s'), ord('S')): break
            elif key in (ord('q'), ord('Q'), 27): cv2.destroyAllWindows(); return
    cv2.destroyAllWindows()

if __name__ == '__main__': main()
