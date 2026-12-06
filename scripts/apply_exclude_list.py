"""
Loại ảnh (và nhãn) khỏi dataset YOLO đã tạo, theo danh sách trong file CSV.
KHÔNG đụng vào ảnh/XML nguồn; ảnh bị loại được DI CHUYỂN sang <dst>/excluded/ (không xoá),
nên có thể khôi phục bằng cách chuyển ngược lại.

Cách chạy (mặc định là dry-run, chỉ in ra những gì sẽ làm):
    python scripts/apply_exclude_list.py --dst data/keyboard_yolo --list datasets/keyboard/curation/exclude_list.csv
    python scripts/apply_exclude_list.py --dst data/keyboard_yolo --list datasets/keyboard/curation/exclude_list.csv --apply

File CSV (có dòng tiêu đề), dòng bắt đầu bằng # bị bỏ qua:
    split,pattern,reason
    valid,20240515_Mechanical-Keyboard-Infogra,sơ đồ layout, không phải ảnh bàn phím thật
    *,10402_jpg.rf.,box ngoài ôm cả bộ chuột + tai nghe

    split    : train | valid | test2 | *  (dấu * = tìm trong mọi split)
    pattern  : phần ĐẦU của tên file (không cần đuôi .jpg). Tên Roboflow có đuôi hash dài
               (.rf.<hash>) nên chỉ cần gõ phần đầu, đủ để khớp đúng 1 ảnh.
    reason   : lý do (ghi vào excluded_log.csv)

Quy tắc an toàn:
  - Pattern khớp 0 ảnh  -> báo "không khớp" (hoặc "đã loại trước đó" nếu đã nằm trong excluded/).
  - Pattern khớp >1 ảnh -> báo "mơ hồ" và BỎ QUA, trừ khi thêm --allow-multiple.
"""
import argparse
import csv
import shutil
import sys
from pathlib import Path

EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def load_rules(path):
    lines = [
        ln for ln in Path(path).read_text(encoding="utf-8-sig").splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    rules = []
    for row in csv.DictReader(lines):
        split = (row.get("split") or "").strip()
        pattern = (row.get("pattern") or "").strip()
        if split and pattern:
            rules.append((split, pattern, (row.get("reason") or "").strip()))
    return rules


def list_images(folder):
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in EXTS)


def count_split(dst, split):
    return len(list_images(dst / "images" / split))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dst", required=True, help="thư mục YOLO (có images/, labels/)")
    ap.add_argument("--list", required=True, help="file CSV danh sách cần loại")
    ap.add_argument("--apply", action="store_true", help="thực sự di chuyển file (mặc định: dry-run)")
    ap.add_argument("--allow-multiple", action="store_true", help="cho phép 1 pattern khớp nhiều ảnh")
    ap.add_argument("--source-map", help="CSV ánh xạ tên nguồn sang tên YOLO")
    ap.add_argument("--source-col", help="cột tên ảnh nguồn")
    ap.add_argument("--yolo-col", help="cột tên ảnh YOLO")
    args = ap.parse_args()

    dst = Path(args.dst)
    rules = load_rules(args.list)
    source_map = {}
    if args.source_map:
        with open(args.source_map, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            cols = reader.fieldnames or []
            source_col = args.source_col or next((c for c in cols if c.lower() in {"source_image", "source", "original_image"}), None)
            yolo_col = args.yolo_col or next((c for c in cols if c.lower() in {"output_image", "yolo_image", "output"}), None)
            if not source_col or not yolo_col or source_col not in cols or yolo_col not in cols:
                ap.error("Cannot detect source/yolo columns; pass --source-col and --yolo-col")
            source_map = list(reader)
    splits = sorted(p.name for p in (dst / "images").iterdir() if p.is_dir())
    before = {s: count_split(dst, s) for s in splits}

    moves, notes = [], []  # moves: (split, img_path, reason, pattern)
    for split, pattern, reason in rules:
        targets = splits if split == "*" else [split]
        found = []
        originals = {}
        if args.source_map:
            for row in source_map:
                src = Path(row[source_col]).stem
                s = row.get("split", "")
                out = Path(row[yolo_col]).name
                if s in targets and src.startswith(pattern):
                    p = dst / "images" / s / out
                    if p.is_file():
                        found.append((s, p)); originals[str(p)] = row[source_col]
        else:
            for s in targets:
                found += [(s, p) for p in list_images(dst / "images" / s) if p.stem.startswith(pattern)]
        if not found:
            already = []
            for s in targets:
                if args.source_map:
                    for row in source_map:
                        if row.get("split") == s and Path(row[source_col]).stem.startswith(pattern):
                            p = dst / "excluded" / s / "images" / Path(row[yolo_col]).name
                            if p.is_file(): already.append(p)
                else:
                    already += [p for p in list_images(dst / "excluded" / s / "images") if p.stem.startswith(pattern)]
            if already:
                notes.append(f"[đã loại trước đó] {split}/{pattern}")
            else:
                notes.append(f"[không khớp] {split}/{pattern}")
            continue
        if len(found) > 1 and not args.allow_multiple:
            notes.append(f"[mơ hồ - BỎ QUA] {split}/{pattern} khớp {len(found)} ảnh: "
                         + ", ".join(f"{s}/{p.name}" for s, p in found[:5]))
            continue
        for s, p in found:
            moves.append((s, p, reason, pattern, originals.get(str(p), p.name)))

    print(f"{'ÁP DỤNG' if args.apply else 'DRY-RUN'}: {len(moves)} ảnh sẽ được loại")
    for s, p, reason, _, original in moves:
        print(f"  - {s}: {original} -> {p.name}   ({reason})")
    for n in notes:
        print(n)

    if args.apply and moves:
        log_path = dst / "excluded_log.csv"
        new_log = not log_path.exists()
        with open(log_path, "a", newline="", encoding="utf-8") as f:
            wr = csv.writer(f)
            if new_log:
                wr.writerow(["split", "source_file", "yolo_file", "reason", "pattern"])
            for s, img, reason, pattern, original in moves:
                out_img = dst / "excluded" / s / "images"
                out_lbl = dst / "excluded" / s / "labels"
                out_img.mkdir(parents=True, exist_ok=True)
                out_lbl.mkdir(parents=True, exist_ok=True)
                lbl = dst / "labels" / s / f"{img.stem}.txt"
                shutil.move(str(img), str(out_img / img.name))
                if lbl.exists():
                    shutil.move(str(lbl), str(out_lbl / lbl.name))
                wr.writerow([s, original, img.name, reason, pattern])

    after = {s: count_split(dst, s) for s in splits} if args.apply else {
        s: before[s] - sum(1 for m in moves if m[0] == s) for s in splits}
    print("\nSố ảnh mỗi split (trước -> sau" + ("" if args.apply else ", dự kiến") + "):")
    for s in splits:
        print(f"  {s}: {before[s]} -> {after[s]}")
    if not args.apply:
        print("\nChưa thay đổi gì. Thêm --apply để thực hiện.")


if __name__ == "__main__":
    main()
