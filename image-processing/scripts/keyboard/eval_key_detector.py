from __future__ import annotations
import argparse,csv
from collections import defaultdict
import math
from pathlib import Path

def iou(a,b):
 x=max(0,min(a[0]+a[2]/2,b[0]+b[2]/2)-max(a[0]-a[2]/2,b[0]-b[2]/2)); y=max(0,min(a[1]+a[3]/2,b[1]+b[3]/2)-max(a[1]-a[3]/2,b[1]-b[3]/2)); inter=x*y
 return inter/max(1e-12,a[2]*a[3]+b[2]*b[3]-inter)
def read(p):
 boxes=[]
 for line_no,line in enumerate(p.read_text(encoding='utf-8').splitlines(),1):
  if not line.strip(): continue
  parts=line.split()
  if len(parts)!=5 or parts[0]!='0': raise SystemExit(f'BLOCKED: invalid class-0 YOLO box at {p}:{line_no}')
  try: box=[float(x) for x in parts[1:]]
  except ValueError: raise SystemExit(f'BLOCKED: non-numeric YOLO box at {p}:{line_no}')
  if not all(math.isfinite(x) and 0<=x<=1 for x in box) or box[2]<=0 or box[3]<=0:
   raise SystemExit(f'BLOCKED: out-of-range YOLO box at {p}:{line_no}')
  boxes.append(box)
 return boxes
def main():
 p=argparse.ArgumentParser(); p.add_argument('--kit',type=Path,required=True); p.add_argument('--iou',type=float,default=.5); p.add_argument('--out',type=Path,required=True); a=p.parse_args()
 m=list(csv.DictReader((a.kit/'kit_manifest.csv').open(encoding='utf8'))); all=[]
 if not m: raise SystemExit('BLOCKED: kit_manifest.csv has no images')
 for r in m:
  if r['label_status']!='reviewed': raise SystemExit(f"BLOCKED: {r['image_id']} label_status={r['label_status']}, expected reviewed")
  if not r.get('reviewer','').strip() or not r.get('reviewed_at','').strip():
   raise SystemExit(f"BLOCKED: {r['image_id']} is missing reviewer or reviewed_at audit metadata")
  gt=a.kit/'labels_gt'/f"{r['image_id']}.txt"
  if not gt.exists(): raise SystemExit(f'BLOCKED: missing reviewed label {gt}')
  pred=read(a.kit/'labels_init'/f"{r['image_id']}.txt"); truth=read(gt)
  if not truth: raise SystemExit(f'BLOCKED: reviewed ground truth is empty for positive image {r["image_id"]}')
  used=set(); tp=0
  for d in pred:
   cand=[(iou(d,g),j) for j,g in enumerate(truth) if j not in used]; best=max(cand,default=(0,-1))
   if best[0]>=a.iou: tp+=1; used.add(best[1])
  precision=tp/len(pred) if pred else 0; recall=tp/len(truth) if truth else 0
  all.append(dict(image_id=r['image_id'],group_id=r['group_id'],tp=tp,fp=len(pred)-tp,fn=len(truth)-tp,precision=precision,recall=recall,f1=2*precision*recall/(precision+recall) if precision+recall else 0,count_delta=len(pred)-len(truth)))
 groups=defaultdict(list)
 for x in all: groups[x['group_id']].append(x)
 a.out.parent.mkdir(parents=True,exist_ok=True)
 with a.out.open('w',newline='',encoding='utf8') as f:
  w=csv.DictWriter(f,fieldnames=list(all[0]) if all else ['image_id']);w.writeheader();w.writerows(all)
 def group_macro(key):
  return sum(sum(x[key] for x in rows)/len(rows) for rows in groups.values())/len(groups)
 print(f'images={len(all)} groups={len(groups)} iou={a.iou:.2f} '
       f'macro_group_precision={group_macro("precision"):.4f} '
       f'macro_group_recall={group_macro("recall"):.4f} '
       f'macro_group_f1={group_macro("f1"):.4f} '
       f'macro_group_count_delta={group_macro("count_delta"):.4f}')
if __name__=='__main__': main()
