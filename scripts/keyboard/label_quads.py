"""Gán nhãn bốn góc bàn phím cục bộ theo định dạng YOLO-seg hiện có.

Chạy từ thư mục gốc repo:
  python scripts/keyboard/label_quads.py
  python scripts/keyboard/label_quads.py --review

Định dạng ghi: class 0, sau đó là 4 cặp x,y chuẩn hóa theo TL,TR,BR,BL.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np


REPO = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = REPO / "datasets/keyboard/model1_group_split_20261201/manifest.csv"
DEFAULT_EXCLUDED = REPO / "datasets/keyboard/model1_group_split_20261201/excluded.csv"
VIEWS = ("TL", "TR", "BR", "BL")


def read_csv(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return list(reader), list(reader.fieldnames or [])


def write_manifest(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def abs_path(value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else REPO / p


def is_target(row: dict[str, str]) -> bool:
    group = (row.get("group_id") or "").strip()
    return (row.get("split") == "train" and row.get("negative", "").lower() == "false"
            and len(group) == 3 and group.startswith("T") and group[1:].isdigit())


def read_excluded(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    rows, _ = read_csv(path)
    return {(r.get("image") or "").replace("\\", "/") for r in rows if r.get("image")}


def quad_valid(points: list[tuple[int, int]], width: int, height: int) -> tuple[bool, str]:
    if len(points) != 4:
        return False, "Can du 4 diem theo TL, TR, BR, BL."
    q = np.asarray(points, dtype=np.float32).reshape(4, 2)
    if not np.isfinite(q).all() or np.any(q[:, 0] < 0) or np.any(q[:, 0] >= width) \
            or np.any(q[:, 1] < 0) or np.any(q[:, 1] >= height):
        return False, "Co diem nam ngoai anh goc."
    if len({(int(x), int(y)) for x, y in points}) != 4:
        return False, "Co diem bi trung nhau."
    contour = q.reshape(-1, 1, 2)
    if not cv2.isContourConvex(contour):
        return False, "Tu giac khong loi hoac cac canh tu cat nhau."
    area = float(cv2.contourArea(contour))
    if area <= 0.03 * width * height:
        return False, "Dien tich tu giac phai lon hon 3% dien tich anh."
    if cv2.contourArea(contour, oriented=True) <= 0:
        return False, "Thu tu diem khong theo chieu TL, TR, BR, BL."
    if int(np.argmin(q[:, 0] + q[:, 1])) != 0:
        return False, "Diem so 1 chua o goc tren-trai theo quy uoc anh."
    return True, "Hop le."


def parse_label(path: Path) -> np.ndarray:
    values = np.asarray([float(x) for x in path.read_text(encoding="utf-8-sig").split()], dtype=np.float32)
    if len(values) != 9 or int(values[0]) != 0:
        raise ValueError("Nhãn phải gồm class 0 và đúng 4 cặp tọa độ.")
    return values[1:].reshape(4, 2)


class QuadWindow:
    def __init__(self, image: np.ndarray, max_width: int, max_height: int):
        self.image = image
        self.height, self.width = image.shape[:2]
        self.scale = min(max_width / self.width, max_height / self.height, 1.0)
        self.display_width = max(1, round(self.width * self.scale))
        self.display_height = max(1, round(self.height * self.scale))
        self.scale_x = self.display_width / self.width
        self.scale_y = self.display_height / self.height
        self.points: list[tuple[int, int]] = []
        self.status = ""
        self.window = "Gán nhãn quad bàn phím"
        cv2.namedWindow(self.window, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(self.window, self.on_mouse)

    def on_mouse(self, event, x, y, flags, userdata):
        if event != cv2.EVENT_LBUTTONDOWN or len(self.points) >= 4 or y < 82:
            return
        ox = int(round(x / self.scale_x))
        oy = int(round((y - 82) / self.scale_y))
        ox = min(max(ox, 0), self.width - 1)
        oy = min(max(oy, 0), self.height - 1)
        self.points.append((ox, oy))

    def frame(self) -> np.ndarray:
        resized = cv2.resize(self.image, (self.display_width, self.display_height), interpolation=cv2.INTER_AREA)
        canvas = np.zeros((self.display_height + 82, self.display_width, 3), dtype=np.uint8)
        canvas[:82] = (35, 35, 35)
        canvas[82:] = resized
        help_text = "Click TL->TR->BR->BL | u undo  r reset  s save  x exclude  n skip  q quit"
        cv2.putText(canvas, help_text, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (245, 245, 245), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"Diem: {len(self.points)}/4    {self.status}", (10, 56),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.58, (80, 220, 255), 1, cv2.LINE_AA)
        displayed = []
        for i, (x, y) in enumerate(self.points):
            dx, dy = int(round(x * self.scale_x)), int(round(y * self.scale_y)) + 82
            displayed.append((dx, dy))
            cv2.circle(canvas, (dx, dy), 7, (0, 0, 255), -1, cv2.LINE_AA)
            cv2.putText(canvas, f"{i+1}:{VIEWS[i]}", (dx + 8, dy - 8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2, cv2.LINE_AA)
        for a, b in zip(displayed, displayed[1:]):
            cv2.line(canvas, a, b, (0, 255, 0), 2, cv2.LINE_AA)
        if len(displayed) == 4:
            cv2.line(canvas, displayed[-1], displayed[0], (0, 255, 0), 2, cv2.LINE_AA)
        return canvas

    def show(self, title: str) -> None:
        self.status = title
        cv2.imshow(self.window, self.frame())


def append_exclusion(path: Path, image: str, group: str, reason: str) -> None:
    fields = ["image", "group_id", "reason", "excluded_at"]
    rows, old_fields = read_csv(path) if path.is_file() else ([], fields)
    rows = [r for r in rows if (r.get("image") or "").replace("\\", "/") != image]
    rows.append({"image": image, "group_id": group, "reason": reason,
                 "excluded_at": datetime.now().astimezone().isoformat(timespec="seconds")})
    write_manifest(path, rows, fields)


def update_manifest_row(manifest: Path, image: str, *, status: str, label_path: Path | None = None) -> None:
    rows, fields = read_csv(manifest)
    for row in rows:
        if (row.get("image") or "").replace("\\", "/") == image:
            row["label_status"] = status
            if label_path is not None:
                row["label"] = label_path.relative_to(REPO).as_posix()
                row["label_sha256"] = hashlib.sha256(label_path.read_bytes()).hexdigest()
            break
    else:
        raise ValueError(f"Không thấy ảnh trong manifest: {image}")
    for field in ("label_status", "label_sha256"):
        if field not in fields:
            fields.append(field)
    write_manifest(manifest, rows, fields)


def save_quad(path: Path, points: list[tuple[int, int]], width: int, height: int) -> None:
    coords = [coordinate for x, y in points for coordinate in (x / width, y / height)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("0 " + " ".join(f"{v:.8f}" for v in coords) + "\n", encoding="utf-8")


def labeling_mode(rows, manifest: Path, excluded_path: Path, max_width: int, max_height: int,
                  *, edit_existing: bool = False, only_image: str | None = None) -> None:
    excluded = read_excluded(excluded_path)
    todo = []
    for row in rows:
        image_rel = (row.get("image") or "").replace("\\", "/")
        label_path = abs_path(row.get("label", ""))
        selected = only_image is None or only_image.replace("\\", "/") in {image_rel, Path(image_rel).name}
        has_label = label_path.is_file() and label_path.stat().st_size > 0
        if (is_target(row) and image_rel not in excluded and selected
                and (has_label if edit_existing else not has_label)):
            todo.append(row)
    print(f"Còn {len(todo)} ảnh cần gán nhãn.")
    for row in todo:
        image_rel = row["image"].replace("\\", "/")
        image_path, label_path = abs_path(image_rel), abs_path(row["label"])
        image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
        if image is None:
            print(f"Không đọc được ảnh, bỏ qua: {image_rel}")
            continue
        ui = QuadWindow(image, max_width, max_height)
        if edit_existing:
            try:
                norm = parse_label(label_path)
                ui.points = [(min(max(int(round(float(x) * image.shape[1])), 0), image.shape[1] - 1),
                              min(max(int(round(float(y) * image.shape[0])), 0), image.shape[0] - 1))
                             for x, y in norm]
                valid, reason = quad_valid(ui.points, image.shape[1], image.shape[0])
                ui.status = "Nhan cu hop le; nhan r de ve lai." if valid else f"Nhan cu sai: {reason}; nhan r de ve lai."
            except Exception as exc:
                ui.status = f"Khong doc duoc nhan cu: {type(exc).__name__}; nhan r de ve lai."
        print(f"Ảnh: {image_rel}")
        action = None
        while action is None:
            ui.show(f"{row['group_id']} | {image_path.name}")
            key = cv2.waitKey(20) & 0xFF
            if key == ord("u"):
                if ui.points:
                    ui.points.pop()
                ui.status = "Da bo diem cuoi."
            elif key == ord("r"):
                ui.points.clear()
                ui.status = "Da xoa diem cua anh hien tai."
            elif key == ord("n"):
                action = "skip"
            elif key == ord("q"):
                action = "quit"
            elif key == ord("x"):
                cv2.destroyWindow(ui.window)
                reason = input("Nhập lý do loại ảnh: ").strip()
                while not reason:
                    reason = input("Lý do không được để trống. Nhập lý do: ").strip()
                append_exclusion(excluded_path, image_rel, row["group_id"], reason)
                update_manifest_row(manifest, image_rel, status="excluded")
                excluded.add(image_rel)
                action = "excluded"
            elif key == ord("s"):
                valid, reason = quad_valid(ui.points, image.shape[1], image.shape[0])
                if not valid:
                    ui.status = f"Khong luu: {reason}"
                    continue
                if label_path.exists() and label_path.stat().st_size > 0 and not edit_existing:
                    ui.status = "Nhan da co; bo qua de tranh ghi de."
                    continue
                save_quad(label_path, ui.points, image.shape[1], image.shape[0])
                update_manifest_row(manifest, image_rel, status="labeled", label_path=label_path)
                action = "saved"
        if action not in {"excluded", "quit"}:
            cv2.destroyWindow(ui.window)
        print(f"{action}: {image_rel}")
        if action == "quit":
            break
    cv2.destroyAllWindows()


def review_mode(rows, excluded_path: Path, max_width: int, max_height: int) -> None:
    excluded = read_excluded(excluded_path)
    todo = [r for r in rows if is_target(r) and (r.get("image") or "").replace("\\", "/") not in excluded
            and abs_path(r.get("label", "")).is_file()]
    print(f"Có {len(todo)} ảnh đã gán nhãn để duyệt.")
    for row in todo:
        image_rel = row["image"].replace("\\", "/")
        image_path, label_path = abs_path(image_rel), abs_path(row["label"])
        image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
        if image is None:
            print(f"Không đọc được ảnh: {image_rel}")
            continue
        try:
            normalized = parse_label(label_path)
            h, w = image.shape[:2]
            points = [(int(round(float(x) * w)), int(round(float(y) * h))) for x, y in normalized]
            valid, reason = quad_valid(points, w, h)
        except Exception as exc:
            points, valid, reason = [], False, f"Nhan loi: {type(exc).__name__}: {exc}"
        ui = QuadWindow(image, max_width, max_height)
        ui.points = points
        ui.show(f"{row['group_id']} | {image_path.name} | {'OK' if valid else reason} | n: next, q: quit")
        while True:
            cv2.imshow(ui.window, ui.frame())
            key = cv2.waitKey(20) & 0xFF
            if key == ord("n"):
                break
            if key == ord("q"):
                cv2.destroyAllWindows()
                return
        cv2.destroyWindow(ui.window)
    cv2.destroyAllWindows()


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--excluded", type=Path, default=DEFAULT_EXCLUDED)
    parser.add_argument("--review", action="store_true", help="Chỉ xem lại nhãn đã có, không chỉnh sửa.")
    parser.add_argument("--edit-existing", action="store_true", help="Sửa lại một nhãn đã có; bắt buộc kèm --image.")
    parser.add_argument("--image", help="Đường dẫn tương đối trong manifest hoặc tên file, dùng với --edit-existing.")
    parser.add_argument("--max-width", type=int, default=1280)
    parser.add_argument("--max-height", type=int, default=760)
    args = parser.parse_args()
    if not args.manifest.is_file():
        parser.error(f"Không tìm thấy manifest: {args.manifest}")
    if args.max_width < 320 or args.max_height < 240:
        parser.error("Kích thước cửa sổ quá nhỏ.")
    if args.review and args.edit_existing:
        parser.error("Không dùng --review cùng --edit-existing.")
    if args.edit_existing and not args.image:
        parser.error("--edit-existing cần chỉ định --image để tránh sửa nhầm nhãn khác.")
    rows, _ = read_csv(args.manifest)
    excluded_path = args.excluded if args.excluded.is_absolute() else REPO / args.excluded
    if args.review:
        review_mode(rows, excluded_path, args.max_width, args.max_height)
    else:
        if args.edit_existing:
            matches = [r for r in rows if is_target(r) and args.image.replace("\\", "/")
                       in {(r.get("image") or "").replace("\\", "/"), Path(r.get("image", "")).name}]
            if len(matches) != 1 or not abs_path(matches[0].get("label", "")).is_file():
                parser.error(f"Cần đúng một ảnh T-train có nhãn để sửa: {args.image}")
        labeling_mode(rows, args.manifest, excluded_path, args.max_width, args.max_height,
                      edit_existing=args.edit_existing, only_image=args.image if args.edit_existing else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
