"""Read-only audit and contact sheets for a YOLO keyboard bbox dataset."""
from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps


def read_source_map(path: Path) -> dict[str, str]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        return {r["output_image"]: r.get("source_image", "") for r in csv.DictReader(f)}


def parse_label(path: Path, width: int, height: int):
    boxes = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        values = [float(x) for x in line.split()]
        if len(values) != 5:
            raise ValueError(f"{path}:{line_no}: expected class cx cy w h")
        cls, cx, cy, nw, nh = values
        x1, y1 = (cx - nw / 2) * width, (cy - nh / 2) * height
        x2, y2 = (cx + nw / 2) * width, (cy + nh / 2) * height
        area = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        frac = area / (width * height)
        ratio = (x2 - x1) / (y2 - y1) if y2 != y1 else float("inf")
        touches = [x1 <= 1, y1 <= 1, x2 >= width - 1, y2 >= height - 1]
        flags = []
        if frac > .90: flags.append("area_gt_0.90")
        if frac < .02: flags.append("area_lt_0.02")
        if all(touches): flags.append("touches_all_4_edges")
        if ratio > 6: flags.append("aspect_gt_6")
        if ratio < 1 / 6: flags.append("aspect_lt_1_6")
        boxes.append(dict(class_id=int(cls), x1=x1, y1=y1, x2=x2, y2=y2,
                          area_fraction=frac, aspect_ratio=ratio,
                          edge_count=sum(touches), flags="|".join(flags)))
    return boxes


def make_sheet(rows, title, out: Path):
    cell_w, cell_h, cols = 320, 250, 4
    rows_n = max(1, (len(rows) + cols - 1) // cols)
    sheet = Image.new("RGB", (cols * cell_w, rows_n * cell_h), "#eeeeee")
    draw = ImageDraw.Draw(sheet)
    for i, item in enumerate(rows):
        with Image.open(item["image_path"]) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((cell_w - 12, cell_h - 52))
            x, y = (i % cols) * cell_w, (i // cols) * cell_h
            px, py = x + (cell_w - im.width) // 2, y + 4
            sheet.paste(im, (px, py))
            sx, sy = im.width / item["width"], im.height / item["height"]
            b = item["box"]
            draw.rectangle((px + b["x1"] * sx, py + b["y1"] * sy,
                            px + b["x2"] * sx, py + b["y2"] * sy), outline="#00aaff", width=3)
            draw.text((x + 5, y + cell_h - 43), item["yolo_name"], fill="black")
            draw.text((x + 5, y + cell_h - 23), f"area/image={b['area_fraction']:.4f}", fill="black")
    sheet.save(out, quality=90)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dataset", type=Path, default=Path("data/keyboard_yolo"))
    ap.add_argument("--out", type=Path, default=Path("outputs/keyboard-training"))
    args = ap.parse_args()
    source_map = read_source_map(args.dataset / "source_map.csv")
    records, stats = [], {}
    rng = random.Random(0)
    for split in ("train", "valid", "test2"):
        split_records, areas, aspects, multi = [], [], [], 0
        for label in sorted((args.dataset / "labels" / split).glob("*.txt")):
            image_path = args.dataset / "images" / split / f"{label.stem}.jpg"
            with Image.open(image_path) as im:
                width, height = ImageOps.exif_transpose(im).size
            boxes = parse_label(label, width, height)
            multi += len(boxes) >= 3
            for n, box in enumerate(boxes):
                row = {"split": split, "yolo_name": image_path.name,
                       "source_name": source_map.get(image_path.name, ""),
                       "box_index": n, "image_box_count": len(boxes),
                       "width": width, "height": height,
                       "image_path": image_path, "box": box}
                records.append(row); split_records.append(row)
                areas.append(box["area_fraction"]); aspects.append(box["aspect_ratio"])
        def qs(vals):
            return np.percentile(vals, [5, 25, 50, 75, 95]).round(6).tolist() if vals else [None] * 5
        stats[split] = {"images": len(list((args.dataset / "images" / split).glob("*"))),
                        "boxes": len(split_records), "images_ge_3_boxes": multi,
                        "area_percentiles_5_25_50_75_95": qs(areas),
                        "aspect_percentiles_5_25_50_75_95": qs(aspects)}
    args.out.mkdir(parents=True, exist_ok=True)
    csv_path = args.out / "bbox-audit.csv"
    fields = ["split", "yolo_name", "source_name", "box_index", "width", "height", "image_box_count",
              "area_fraction", "aspect_ratio", "edge_count", "flags"]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader()
        for r in records:
            b = r["box"]
            w.writerow({"split": r["split"], "yolo_name": r["yolo_name"],
                        "source_name": r["source_name"], "box_index": r["box_index"],
                        "width": r["width"], "height": r["height"],
                        "image_box_count": r["image_box_count"],
                        "area_fraction": b["area_fraction"], "aspect_ratio": b["aspect_ratio"],
                        "edge_count": b["edge_count"], "flags": b["flags"]})
    largest = sorted(records, key=lambda r: r["box"]["area_fraction"], reverse=True)[:24]
    smallest = sorted(records, key=lambda r: r["box"]["area_fraction"])[:24]
    train_images = {}
    for r in records:
        if r["split"] == "train": train_images.setdefault(r["yolo_name"], r)
    random_train = rng.sample(list(train_images.values()), min(24, len(train_images)))
    make_sheet(largest, "largest", args.out / "bbox-largest-24.jpg")
    make_sheet(smallest, "smallest", args.out / "bbox-smallest-24.jpg")
    make_sheet(random_train, "random train", args.out / "bbox-random-train-24.jpg")
    print(f"rows={len(records)} flagged={sum(bool(r['box']['flags']) for r in records)}")
    print(f"csv={csv_path}")
    print(f"sheets={args.out / 'bbox-largest-24.jpg'}, {args.out / 'bbox-smallest-24.jpg'}, {args.out / 'bbox-random-train-24.jpg'}")
    for split, item in stats.items(): print(f"{split}: {item}")
    print("flagged_boxes=" + str(sum(bool(r["box"]["flags"]) for r in records)))
    flag_counts = {}
    for r in records:
        for flag in filter(None, r["box"]["flags"].split("|")):
            flag_counts[flag] = flag_counts.get(flag, 0) + 1
    print(f"flags_by_type={flag_counts}")


if __name__ == "__main__": main()
