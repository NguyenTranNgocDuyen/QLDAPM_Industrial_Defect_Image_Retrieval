"""
Chuyển dataset VOC (Roboflow export) sang định dạng YOLO detection, kèm báo cáo chất lượng.

Cấu trúc đầu vào (mỗi split là một thư mục chứa ảnh + file .xml cùng tên):
    KEYBOARD.v1i.voc/
        train/  valid/  test2/

Cách chạy:
    python voc_to_yolo.py --src KEYBOARD.v1i.voc --dst data/keyboard_yolo
    python voc_to_yolo.py --src KEYBOARD.v1i.voc --dst data/keyboard_yolo --splits train valid test2

Đầu ra:
    dst/images/<split>/*.jpg    (copy)
    dst/labels/<split>/*.txt    (class cx cy w h, đã chuẩn hoá và kẹp biên)
    dst/data.yaml               (dùng cho ultralytics)
    dst/report.txt              (thống kê + danh sách cần kiểm tra thủ công)

Lưu ý: ảnh gần trùng giữa các split được phát hiện bằng dHash (ngưỡng --dup-thresh).
Script KHÔNG tự xoá gì, chỉ báo cáo để bạn quyết định.
"""
import argparse
import csv
import hashlib
import shutil
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
CLASS_NAME = "keyboard"


def read_image(path):
    """Read long or Unicode Windows paths without cv2.imread's path limit."""
    encoded = np.frombuffer(Path(path).read_bytes(), dtype=np.uint8)
    return cv2.imdecode(encoded, cv2.IMREAD_COLOR)


def dhash(img, size=8):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    g = cv2.resize(g, (size + 1, size), interpolation=cv2.INTER_AREA)
    return (g[:, 1:] > g[:, :-1]).flatten()


def parse_xml(xml_path):
    root = ET.parse(xml_path).getroot()
    size = root.find("size")
    xml_w = int(float(size.findtext("width", "0"))) if size is not None else 0
    xml_h = int(float(size.findtext("height", "0"))) if size is not None else 0
    boxes = []
    for obj in root.findall("object"):
        bb = obj.find("bndbox")
        if bb is None:
            continue
        boxes.append(
            (
                obj.findtext("name", "").strip(),
                float(bb.findtext("xmin")),
                float(bb.findtext("ymin")),
                float(bb.findtext("xmax")),
                float(bb.findtext("ymax")),
            )
        )
    return xml_w, xml_h, boxes


def convert_split(src_split, dst, split, stats, issues, hashes, mappings):
    img_out = dst / "images" / split
    lbl_out = dst / "labels" / split
    img_out.mkdir(parents=True, exist_ok=True)
    lbl_out.mkdir(parents=True, exist_ok=True)

    for index, img_path in enumerate(sorted(p for p in src_split.iterdir() if p.suffix.lower() in EXTS), start=1):
        stats["images"] += 1
        try:
            img = read_image(img_path)
        except OSError:
            img = None
        if img is None:
            issues["unreadable_image"].append(f"{split}/{img_path.name}")
            continue
        h, w = img.shape[:2]

        xml_path = img_path.with_suffix(".xml")
        if not xml_path.exists():
            issues["missing_xml"].append(f"{split}/{img_path.name}")
            continue

        xml_w, xml_h, boxes = parse_xml(xml_path)
        if (xml_w, xml_h) != (w, h):
            issues["size_mismatch"].append(f"{split}/{img_path.name}: xml={xml_w}x{xml_h} thật={w}x{h}")

        lines, n_valid = [], 0
        for name, x1, y1, x2, y2 in boxes:
            if name != CLASS_NAME:
                issues["other_class"].append(f"{split}/{img_path.name}: '{name}'")
                continue
            stats["boxes_raw"] += 1
            cx1, cy1 = min(max(x1, 0), w), min(max(y1, 0), h)
            cx2, cy2 = min(max(x2, 0), w), min(max(y2, 0), h)
            if (cx1, cy1, cx2, cy2) != (x1, y1, x2, y2):
                stats["boxes_clamped"] += 1
                overflow = max(-x1, -y1, x2 - w, y2 - h)
                if overflow > 1.0:
                    issues["clamp_over_1px"].append(f"{split}/{img_path.name}: lệch {overflow:.1f}px")
            if cx2 - cx1 < 2 or cy2 - cy1 < 2:
                stats["boxes_degenerate"] += 1
                issues["degenerate_box"].append(f"{split}/{img_path.name}")
                continue
            bw, bh = (cx2 - cx1) / w, (cy2 - cy1) / h
            if bw * bh < 0.01:
                issues["tiny_box(<1%)"].append(f"{split}/{img_path.name}")
            lines.append(f"0 {(cx1 + cx2) / 2 / w:.6f} {(cy1 + cy2) / 2 / h:.6f} {bw:.6f} {bh:.6f}")
            n_valid += 1
            stats["boxes_kept"] += 1

        if n_valid == 0:
            stats["images_no_box"] += 1
            issues["no_box"].append(f"{split}/{img_path.name}")
        elif n_valid > 1:
            stats["images_multi_box"] += 1
            issues["multi_box"].append(f"{split}/{img_path.name}: {n_valid} box")

        # Keep output paths short on Windows while preserving the source mapping.
        output_name = f"{split}_{index:04d}{img_path.suffix.lower()}"
        image_output = img_out / output_name
        source_stat = img_path.stat()
        if not image_output.is_file():
            shutil.copy2(img_path, image_output)
        else:
            output_stat = image_output.stat()
            if output_stat.st_size != source_stat.st_size or output_stat.st_mtime_ns != source_stat.st_mtime_ns:
                shutil.copy2(img_path, image_output)
        (lbl_out / f"{Path(output_name).stem}.txt").write_text(
            "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8"
        )
        mappings.append((split, output_name, img_path.name))
        hashes.append((split, img_path.name, dhash(img)))


def find_cross_split_duplicates(hashes, thresh):
    """Cặp ảnh gần trùng nằm ở split KHÁC nhau (nguy cơ rò rỉ dữ liệu)."""
    if not hashes:
        return []
    mat = np.stack([h for _, _, h in hashes])
    dups = []
    for i in range(len(hashes)):
        dist = (mat[i + 1:] != mat[i]).sum(axis=1)
        for j in np.where(dist <= thresh)[0]:
            k = i + 1 + int(j)
            if hashes[i][0] != hashes[k][0]:
                dups.append((hashes[i][0], hashes[i][1], hashes[k][0], hashes[k][1], int(dist[j])))
    return dups


def duplicate_review_rows(duplicates, decisions):
    """Build human-review rows, preserving decisions for current candidate pairs."""
    rows = []
    for split_a, image_a, split_b, image_b, distance in duplicates:
        if split_a == "train":
            train_image, other_split, other_image = image_a, split_b, image_b
        elif split_b == "train":
            train_image, other_split, other_image = image_b, split_a, image_a
        else:
            continue
        key = (train_image, other_split, other_image)
        decision, note = decisions.get(key, ("review", ""))
        rows.append({
            "train_image": train_image,
            "other_split": other_split,
            "other_image": other_image,
            "dhash_distance": distance,
            "decision": decision,
            "note": note,
        })
    return rows


def read_duplicate_decisions(path):
    """Read previous manual decisions, allowing only explicit keep/drop choices."""
    decisions = {}
    if not path.is_file():
        return decisions
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            decision = (row.get("decision") or "review").strip().lower()
            if decision not in {"review", "keep_train", "drop_train"}:
                raise ValueError(f"Unknown duplicate decision {decision!r} in {path}")
            key = (
                (row.get("train_image") or "").strip(),
                (row.get("other_split") or "").strip(),
                (row.get("other_image") or "").strip(),
            )
            if all(key):
                decisions[key] = (decision, (row.get("note") or "").strip())
    return decisions


def write_duplicate_review(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        fields = ("train_image", "other_split", "other_image", "dhash_distance", "decision", "note")
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="thư mục VOC gốc")
    ap.add_argument("--dst", required=True, help="thư mục YOLO đầu ra")
    ap.add_argument("--splits", nargs="+", default=["train", "valid", "test2"])
    ap.add_argument("--dup-thresh", type=int, default=4, help="ngưỡng Hamming dHash (0-64)")
    ap.add_argument("--drop-duplicates", action="store_true",
                    help="chỉ loại bản train có decision=drop_train trong CSV review; không xóa nguồn")
    ap.add_argument("--duplicate-decisions", type=Path,
                    help="CSV review lưu decision=drop_train/keep_train; mặc định <dst>/duplicate_review.csv")
    args = ap.parse_args()
    if not 0 <= args.dup_thresh <= 64:
        ap.error("--dup-thresh phải nằm trong khoảng 0-64")

    src, dst = Path(args.src).resolve(), Path(args.dst).resolve()
    if not src.is_dir():
        ap.error(f"không tìm thấy thư mục nguồn: {src}")
    decision_path = (args.duplicate_decisions or (dst / "duplicate_review.csv")).resolve()
    try:
        previous_decisions = read_duplicate_decisions(decision_path)
    except (OSError, ValueError) as exc:
        ap.error(str(exc))
    stats, issues, hashes = Counter(), {}, []
    mappings = []
    for key in ("unreadable_image", "missing_xml", "size_mismatch", "other_class", "clamp_over_1px",
                "degenerate_box", "tiny_box(<1%)", "no_box", "multi_box"):
        issues[key] = []

    for split in args.splits:
        d = src / split
        if not d.is_dir():
            print(f"[bỏ qua] không có thư mục {d}")
            continue
        convert_split(d, dst, split, stats, issues, hashes, mappings)

    dups = find_cross_split_duplicates(hashes, args.dup_thresh)
    duplicate_rows = duplicate_review_rows(dups, previous_decisions)
    write_duplicate_review(decision_path, duplicate_rows)

    dropped_train = set()
    if args.drop_duplicates:
        dropped_train = {
            row["train_image"] for row in duplicate_rows
            if row["decision"] == "drop_train"
        }
    mapping_by_source = {(split, source): output for split, output, source in mappings}
    boxes_dropped = 0
    for source_image in sorted(dropped_train):
        output_name = mapping_by_source.get(("train", source_image))
        if not output_name:
            continue
        image_output = dst / "images" / "train" / output_name
        label_output = dst / "labels" / "train" / f"{Path(output_name).stem}.txt"
        if image_output.is_file():
            image_output.unlink()
            stats["images_dropped_duplicates"] += 1
        if label_output.is_file():
            boxes_dropped += sum(bool(line.strip()) for line in label_output.read_text(encoding="utf-8").splitlines())
            label_output.unlink()
    stats["boxes_dropped_duplicates"] = boxes_dropped
    stats["images_in_output"] = len(mappings) - stats["images_dropped_duplicates"]
    stats["boxes_in_output"] = stats["boxes_kept"] - boxes_dropped

    yaml = [f"path: '{dst.as_posix()}'"]
    for split in args.splits:
        if (dst / "images" / split).is_dir():
            key = {"valid": "val", "test2": "test"}.get(split, split)
            yaml.append(f"{key}: images/{split}")
    yaml += ["nc: 1", f"names: ['{CLASS_NAME}']"]
    (dst / "data.yaml").write_text("\n".join(yaml) + "\n")
    with (dst / "source_map.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(("split", "output_image", "source_image", "included"))
        writer.writerows(
            (split, output, source, "no" if split == "train" and source in dropped_train else "yes")
            for split, output, source in mappings
        )

    out = ["=== THỐNG KÊ ==="]
    out += [f"{k}: {v}" for k, v in sorted(stats.items())]
    out.append(f"cặp ảnh gần trùng khác split: {len(dups)}")
    out.append(f"ảnh train bị loại theo quyết định thủ công: {stats['images_dropped_duplicates']}")
    out.append(f"CSV quyết định trùng: {decision_path}")
    if args.drop_duplicates:
        out.append("[dropped_train_duplicates]")
        out += [f"   {name}" for name in sorted(dropped_train)]
    out.append("")
    out.append("=== CẦN KIỂM TRA ===")
    for key, items in issues.items():
        out.append(f"[{key}] {len(items)}")
        out += [f"   {x}" for x in items[:30]]
        if len(items) > 30:
            out.append(f"   ... và {len(items) - 30} mục nữa")
    out.append(f"[cross_split_duplicates] {len(dups)}")
    out += [
        f"   {a}/{ia}  ~  {b}/{ib}  (d={distance})"
        for a, ia, b, ib, distance in dups[:30]
    ]
    if len(dups) > 30:
        out.append(f"   ... và {len(dups) - 30} cặp nữa")

    report = "\n".join(out)
    (dst / "report.txt").write_text(report, encoding="utf-8")
    print(f"Conversion complete: {stats['images_in_output']} output images, {stats['boxes_in_output']} boxes.")
    print(f"Report: {dst / 'report.txt'}")
    print(f"YOLO config: {dst / 'data.yaml'}")


if __name__ == "__main__":
    main()
