"""Create review overlays from confirmed GT CSV rows and flag suspicious quads."""
from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path

import cv2
import numpy as np

from scripts.keyboard.label_quad import read_image
from shared_vision.perspective import PerspectiveCorrectionError, order_corners


COORDS = ("tl_x", "tl_y", "tr_x", "tr_y", "br_x", "br_y", "bl_x", "bl_y")


def validate(points: np.ndarray, width: int, height: int) -> list[str]:
    problems = []
    if not np.isfinite(points).all():
        return ["non-finite coordinate"]
    if (points[:, 0] < 0).any() or (points[:, 0] >= width).any() or (points[:, 1] < 0).any() or (points[:, 1] >= height).any():
        problems.append("corner outside image")
    if not cv2.isContourConvex(points.astype(np.float32).reshape(-1, 1, 2)):
        problems.append("concave or crossed point order")
    signed_area = 0.5 * float(np.sum(
        points[:, 0] * np.roll(points[:, 1], -1)
        - points[:, 1] * np.roll(points[:, 0], -1)
    ))
    if signed_area <= 0:
        problems.append("flipped corner order")
    area_fraction = abs(signed_area) / float(width * height)
    if area_fraction < 0.005 or area_fraction > 0.95:
        problems.append(f"implausible quad area fraction ({area_fraction:.4f})")
    try:
        ordered = order_corners(points)
        if not np.allclose(ordered, points, atol=1.5):
            problems.append("not ordered TL/TR/BR/BL")
    except PerspectiveCorrectionError:
        problems.append("degenerate quadrilateral")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, type=Path)
    parser.add_argument("--images", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--fraction", type=float, default=0.1)
    parser.add_argument("--seed", type=int, default=20261121)
    args = parser.parse_args()
    if not 0 < args.fraction <= 1:
        parser.error("--fraction must be in (0, 1]")

    with args.csv.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        parser.error("Ground-truth CSV has no rows")
    rng = random.Random(args.seed)
    count = max(1, round(len(rows) * args.fraction))
    chosen = sorted(rng.sample(rows, min(count, len(rows))), key=lambda row: row["image"])
    args.out.mkdir(parents=True, exist_ok=True)

    issues = []
    for row in chosen:
        rel = Path(row["image"])
        image_path = args.images / rel
        if not image_path.is_file():
            issues.append({"image": row["image"], "issues": "image file not found"})
            continue
        image = read_image(image_path)
        height, width = image.shape[:2]
        points = np.array([[float(row[key]) for key in COORDS[i:i+2]] for i in range(0, 8, 2)], dtype=np.float32)
        problems = validate(points, width, height)
        overlay = image.copy()
        poly = np.round(points).astype(np.int32).reshape(-1, 1, 2)
        color = (0, 0, 255) if problems else (0, 220, 0)
        cv2.polylines(overlay, [poly], True, color, max(2, round(min(width, height) / 300)), cv2.LINE_AA)
        for label, (x, y) in zip(("TL", "TR", "BR", "BL"), points):
            pt = (int(round(x)), int(round(y)))
            cv2.circle(overlay, pt, max(4, round(min(width, height) / 100)), color, -1, cv2.LINE_AA)
            cv2.putText(overlay, label, (pt[0] + 5, max(18, pt[1] - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2, cv2.LINE_AA)
        if problems:
            issues.append({"image": row["image"], "issues": "; ".join(problems)})
        dest = args.out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(dest.with_name(dest.stem + "_overlay.jpg")), overlay)

    report = args.out / "review_issues.csv"
    with report.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=("image", "issues"))
        writer.writeheader()
        writer.writerows(issues)
    print(f"Reviewed {len(chosen)} of {len(rows)} labels ({len(issues)} flagged); checks: TL/TR/BR/BL order, convexity, degeneracy, bounds, area; overlays: {args.out}; report: {report}")
    for issue in issues:
        print(f"SUSPECT {issue['image']}: {issue['issues']}")


if __name__ == "__main__":
    main()
