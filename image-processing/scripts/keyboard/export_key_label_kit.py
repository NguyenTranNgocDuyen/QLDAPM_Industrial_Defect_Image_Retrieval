from __future__ import annotations

import argparse, csv, hashlib, sys
from pathlib import Path
import cv2
import numpy as np

from keyboard_vision.pipeline import ContourKeyDetector, draw_grid_debug
from shared_vision.perspective import correct_perspective, order_corners

FORBID = ('200252', '200509', '200653', '200911', '153211')

def sha(path: Path) -> str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1<<20), b''): h.update(b)
    return h.hexdigest()

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--dataset',type=Path,required=True); p.add_argument('--groups',type=Path,required=True)
    p.add_argument('--image-col',default='dataset_image'); p.add_argument('--group-col',default='group_id')
    p.add_argument('--split-col',default='split'); p.add_argument('--splits',nargs='+',default=['train','val'])
    p.add_argument('--n',type=int,default=10); p.add_argument('--seed',type=int,default=0)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    if a.n < 1: p.error('--n must be at least 1')
    if a.out.exists() and any(a.out.iterdir()):
        p.error(f'Output directory is not empty; choose a fresh --out: {a.out}')
    rows=list(csv.DictReader(a.groups.open(encoding='utf-8-sig',newline='')))
    required={a.image_col,a.group_col,a.split_col}
    if not required.issubset(rows[0] if rows else {}):
        p.error(f'Groups CSV must contain columns: {sorted(required)}')
    rows=[r for r in rows if r[a.split_col].lower() in {s.lower() for s in a.splits}]
    rng=np.random.default_rng(a.seed); by={}
    for r in rows: by.setdefault(r[a.group_col],[]).append(r)
    chosen=[]
    for items in by.values(): rng.shuffle(items)
    # Round-robin groups first, then take a second image from each group.
    for offset in range(2):
        for g in sorted(by):
            if offset < len(by[g]) and len(chosen) < a.n: chosen.append(by[g][offset])
    weak=[]; eligible=[]
    for r in chosen:
        rel=Path(r[a.image_col]); split=r[a.split_col]
        imgp=a.dataset/'images'/split/rel.name
        if not imgp.exists(): imgp=Path(r[a.image_col])
        lab=a.dataset/'labels'/split/(imgp.stem+'.txt')
        img=cv2.imread(str(imgp))
        if img is None or not lab.exists(): continue
        q=None
        for line in lab.read_text().splitlines():
            v=line.split()
            if len(v)==9: q=order_corners(np.array(v[1:],np.float32).reshape(4,2)*[img.shape[1],img.shape[0]]); break
        if q is None: continue
        rect=correct_perspective(img,q).image
        keys=ContourKeyDetector().detect(rect)
        item=(r,imgp,lab,rect,keys)
        (weak if len(keys)<20 else eligible).append(item)
    # Reserve up to 20% of the kit for weak references, as identified by the
    # pilot's documented minimum-reference threshold (20 detected key boxes).
    # Keep the rest group-balanced and never exceed two images per group.
    weak_target=min(len(weak), max(1, a.n // 5)) if a.n >= 2 else min(1, len(weak))
    selected=[]; selected_per_group={}
    for item in weak[:weak_target]:
        selected.append(item); g=item[0][a.group_col]
        selected_per_group[g]=selected_per_group.get(g,0)+1
    for item in eligible + weak[weak_target:]:
        g=item[0][a.group_col]
        if len(selected) >= a.n: break
        if selected_per_group.get(g,0) >= 2: continue
        selected.append(item); selected_per_group[g]=selected_per_group.get(g,0)+1
    if not selected: sys.exit('No eligible train/val images with quad labels were found')
    a.out.mkdir(parents=True,exist_ok=True)
    for r,imgp,lab,rect,keys in selected:
        iid=imgp.stem
        if any(x in iid for x in FORBID): sys.exit('Refusing retired test image')
        for d in ('rectified','labels_init','overlays'): (a.out/d).mkdir(parents=True,exist_ok=True)
        rp=a.out/'rectified'/f'{iid}.png'; cv2.imwrite(str(rp),rect)
        h,w=rect.shape[:2]
        with (a.out/'labels_init'/f'{iid}.txt').open('w',encoding='utf8') as f:
            for k in keys: f.write(f'0 {(k.x+k.w/2)/w:.6f} {(k.y+k.h/2)/h:.6f} {k.w/w:.6f} {k.h/h:.6f}\n')
        cv2.imwrite(str(a.out/'overlays'/f'{iid}.png'),draw_grid_debug(rect, __import__('keyboard_vision.pipeline',fromlist=['cluster_rows']).cluster_rows(keys)))
    with (a.out/'kit_manifest.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=['image_id','group_id','split','source_sha256','rectified_sha256','n_initial_boxes','difficulty','label_status','reviewer','reviewed_at','review_notes']); w.writeheader()
        for r,imgp,lab,rect,keys in selected:
            w.writerow(dict(image_id=imgp.stem,group_id=r[a.group_col],split=r[a.split_col],source_sha256=sha(imgp),rectified_sha256=sha(a.out/'rectified'/f'{imgp.stem}.png'),n_initial_boxes=len(keys),difficulty='weak_ref' if len(keys)<20 else 'regular',label_status='preannotated',reviewer='',reviewed_at='',review_notes=''))
    print(f'Exported {len(selected)} preannotated images from {len({x[0][a.group_col] for x in selected})} groups; weak_ref={sum(len(x[4]) < 20 for x in selected)}. Labels require human review.')
if __name__=='__main__': main()
