"""Evaluate a YOLO detector bbox against manually labeled keyboard quads."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps
from ultralytics import YOLO


def bbox_from_quad(quad):
    p = np.asarray(quad, dtype=float).reshape(4, 2)
    return np.array([p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()], dtype=float)


def iou(boxA, boxB):
    a, b = np.asarray(boxA, dtype=float), np.asarray(boxB, dtype=float)
    iw, ih = max(0., min(a[2], b[2]) - max(a[0], b[0])), max(0., min(a[3], b[3]) - max(a[1], b[1]))
    inter = iw * ih
    aa = max(0., a[2]-a[0]) * max(0., a[3]-a[1])
    ab = max(0., b[2]-b[0]) * max(0., b[3]-b[1])
    return inter / (aa + ab - inter) if aa + ab > inter else 0.


def excess_fraction(box, quad, shape):
    h, w = shape[:2]
    mask = np.zeros((h, w), np.uint8)
    q = np.rint(np.asarray(quad).reshape(4, 2)).astype(np.int32)
    cv2.fillPoly(mask, [q], 1)
    region = np.zeros_like(mask)
    x1, y1, x2, y2 = np.rint(box).astype(int)
    x1, x2 = np.clip([x1, x2], 0, w); y1, y2 = np.clip([y1, y2], 0, h)
    if x2 >= x1 and y2 >= y1: region[y1:min(h, y2 + 1), x1:min(w, x2 + 1)] = 1
    area = int(region.sum())
    return float((region * (1 - mask)).sum() / area) if area else 0.


def coverage_fraction(box, quad, shape):
    h, w = shape[:2]
    mask = np.zeros((h, w), np.uint8)
    q = np.rint(np.asarray(quad).reshape(4, 2)).astype(np.int32)
    cv2.fillPoly(mask, [q], 1)
    x1, y1, x2, y2 = np.rint(box).astype(int)
    x1, x2 = np.clip([x1, x2], 0, w); y1, y2 = np.clip([y1, y2], 0, h)
    area = int(mask.sum())
    return float(mask[y1:min(h, y2 + 1), x1:min(w, x2 + 1)].sum() / area) if area else 0.


def read_bgr(path):
    with Image.open(path) as im:
        rgb = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def warn_if_small_sample(n_images):
    """Print a caution when the labeled sample is too small for conclusions."""
    if n_images < 10:
        print(f"CANH BAO: chi co n={n_images} anh; khong du de ket luan H1/H2/H3")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--weights", required=True, type=Path)
    ap.add_argument("--csv", required=True, type=Path)
    ap.add_argument("--images", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--conf", type=float, default=.25)
    a = ap.parse_args(); a.out.mkdir(parents=True, exist_ok=True)
    with a.csv.open(newline="", encoding="utf-8-sig") as f: labels = list(csv.DictReader(f))
    model = YOLO(str(a.weights))
    rows, groups = [], set(); group_known = bool(labels)
    for row in labels:
        path = a.images / row["image"]
        image = read_bgr(path); h, w = image.shape[:2]
        quad = np.array([[float(row[f"{p}_{axis}"]) for axis in ("x", "y")] for p in ("tl", "tr", "br", "bl")])
        target = bbox_from_quad(quad)
        pred = model.predict(image, conf=a.conf, verbose=False)[0]
        n = len(pred.boxes)
        best = None
        if n:
            idx = int(pred.boxes.conf.argmax().item())
            best = pred.boxes.xyxy[idx].cpu().numpy()
            confidence = float(pred.boxes.conf[idx].item())
            overlap, excess, coverage = iou(best, target), excess_fraction(best, quad, image.shape), coverage_fraction(best, quad, image.shape)
        else:
            confidence = overlap = excess = coverage = None
        note = (row.get("notes") or "").strip()
        group = note if note.lower().startswith("group_id=") else ""
        if not group: group_known = False
        else: groups.add(group.split("=", 1)[1].strip())
        rows.append({"image": row["image"], "num_predictions": n, "confidence": confidence,
                     "iou": overlap, "excess_fraction": excess, "coverage_fraction": coverage, "group_id": group})
        overlay = image.copy()
        q = np.rint(quad).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(overlay, [q], True, (0, 255, 0), 3)
        cv2.rectangle(overlay, tuple(np.rint(target[:2]).astype(int)), tuple(np.rint(target[2:]).astype(int)), (0, 255, 255), 2)
        if best is not None: cv2.rectangle(overlay, tuple(np.rint(best[:2]).astype(int)), tuple(np.rint(best[2:]).astype(int)), (255, 0, 0), 3)
        cv2.imwrite(str(a.out / f"{path.stem}_overlay.jpg"), overlay)
    result_fields = ["image", "num_predictions", "confidence", "iou", "excess_fraction", "coverage_fraction", "group_id"]
    with (a.out / "results.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=result_fields); w.writeheader(); w.writerows(rows)
    def summary_metric(key):
        values = [r[key] for r in rows if r[key] is not None]
        return {"mean": float(np.mean(values)) if values else None, "median": float(np.median(values)) if values else None}
    matched = [r for r in rows if r["iou"] is not None]
    n_images = len(rows)
    n_groups = len(groups) if group_known else None
    summary = {"images": n_images, "n_images": n_images, "n_groups": n_groups,
               "mean_iou": summary_metric("iou")["mean"], "median_iou": summary_metric("iou")["median"],
               "mean_excess": summary_metric("excess_fraction")["mean"], "median_excess": summary_metric("excess_fraction")["median"],
               "mean_coverage": summary_metric("coverage_fraction")["mean"], "median_coverage": summary_metric("coverage_fraction")["median"],
               "fraction_iou_ge_0_7": float(sum(r["iou"] >= .7 for r in matched) / len(rows)) if rows else None,
               "images_without_prediction": sum(r["num_predictions"] == 0 for r in rows),
               "distinct_groups": n_groups,
               "group_id_status": "identified from notes" if group_known else "unknown; no group_id inferred from image filenames"}
    (a.out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    warn_if_small_sample(n_images)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__": main()
