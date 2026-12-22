"""Tkinter editor for reviewing and correcting Batch C YOLO keyboard polygons."""
from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

import numpy as np
from PIL import Image, ImageDraw, ImageTk

REPO_ROOT = Path(__file__).resolve().parents[3]
VISION_DIR = REPO_ROOT / "image-processing"
if str(VISION_DIR) not in sys.path:
    sys.path.insert(0, str(VISION_DIR))
from shared_vision.perspective import order_corners

NEGATIVE_CLASSES = {"negative_no_keyboard", "hard_negative_no_physical_keyboard"}
COLORS = ["#00dd55", "#ffad33", "#d83cff", "#00ddee", "#ff6b5f", "#55aaff"]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_polygons(path: Path | None, width: int, height: int) -> list[list[tuple[float, float]]]:
    if path is None or not path.is_file():
        return []
    polygons = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        fields = line.split()
        if not fields:
            continue
        if len(fields) < 7 or (len(fields) - 1) % 2:
            raise ValueError(f"Nhãn lỗi tại {path}, dòng {line_no}")
        values = np.asarray([float(v) for v in fields[1:]], dtype=np.float32).reshape(-1, 2)
        values[:, 0] = np.clip(values[:, 0] * width, 0, width - 1)
        values[:, 1] = np.clip(values[:, 1] * height, 0, height - 1)
        polygons.append([(float(x), float(y)) for x, y in values])
    return polygons


def encode_polygons(polygons: list[list[tuple[float, float]]], width: int, height: int) -> bytes:
    lines = []
    for poly in polygons:
        points = np.asarray(poly, dtype=np.float64).reshape(-1, 2)
        if len(np.unique(np.round(points, 5), axis=0)) < 3:
            raise ValueError("Mỗi polygon cần ít nhất 3 đỉnh phân biệt.")
        area2 = sum(x1*y2 - x2*y1 for (x1, y1), (x2, y2) in zip(points, np.roll(points, -1, axis=0)))
        if abs(area2) < 1:
            raise ValueError("Polygon có diện tích bằng 0.")
        points[:, 0] = np.clip(points[:, 0] / width, 0, 1)
        points[:, 1] = np.clip(points[:, 1] / height, 0, 1)
        lines.append("0 " + " ".join(f"{v:.6f}" for v in points.reshape(-1)))
    return ("\n".join(lines) + "\n").encode("utf-8") if lines else b""


def point_in_polygon(point: tuple[float, float], polygon: list[tuple[float, float]]) -> bool:
    x, y = point
    inside = False
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            inside = not inside
    return inside


class BatchCEditor:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        with args.manifest.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            self.fields = list(reader.fieldnames or [])
            self.rows = list(reader)
        required = {"image", "scene_class", "group_id", "split", "keyboard_instance_count", "instance_label_path", "label_sha256", "review_status"}
        if not self.rows or required - set(self.fields):
            raise ValueError(f"Manifest trống hoặc thiếu cột: {sorted(required - set(self.fields))}")
        if args.approve and ("reviewer" not in self.fields or "reviewed_at" not in self.fields or not args.reviewer.strip()):
            raise ValueError("--approve cần cột reviewer/reviewed_at và tên --reviewer.")

        self.root = args.manifest_root.resolve()
        self.todo = [i for i, r in enumerate(self.rows) if args.all_rows or r["review_status"] not in {"labeled_ready", "negative_ready"}]
        self.position = 0
        self.current_index: int | None = None
        self.image: Image.Image | None = None
        self.photo: ImageTk.PhotoImage | None = None
        self.polygons: list[list[tuple[float, float]]] = []
        self.points: list[tuple[float, float]] = []
        self.selected: int | None = None
        self.drag_vertex: int | None = None
        self.scale = 1.0
        self.offset_x = 0
        self.offset_y = 0
        self.canvas_w = 1200
        self.canvas_h = 760

        self.window = tk.Tk()
        self.window.title("Batch C — rà và sửa polygon bàn phím")
        self.window.geometry("1450x940")
        self.window.minsize(950, 650)
        self.status = tk.StringVar()
        self.info = tk.StringVar()
        self._build_ui()
        self.window.bind("<KeyPress-n>", lambda _e: self.start_new())
        self.window.bind("<KeyPress-N>", lambda _e: self.start_new())
        self.window.bind("<KeyPress-d>", lambda _e: self.delete_selected())
        self.window.bind("<KeyPress-D>", lambda _e: self.delete_selected())
        self.window.bind("<KeyPress-u>", lambda _e: self.undo())
        self.window.bind("<KeyPress-U>", lambda _e: self.undo())
        self.window.bind("<KeyPress-s>", lambda _e: self.skip())
        self.window.bind("<KeyPress-S>", lambda _e: self.skip())
        self.window.bind("<Return>", lambda _e: self.save_next())
        self.window.bind("<Escape>", lambda _e: self.cancel_points())
        self.window.bind("<KeyPress-q>", lambda _e: self.window.destroy())
        self.window.bind("<KeyPress-Q>", lambda _e: self.window.destroy())
        self.load_current()

    def _build_ui(self) -> None:
        top = ttk.Frame(self.window, padding=8)
        top.pack(fill="x")
        ttk.Label(top, textvariable=self.info, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(top, textvariable=self.status, foreground="#9a5200").pack(anchor="w", pady=(4, 0))
        bar = ttk.Frame(self.window, padding=(8, 0, 8, 8))
        bar.pack(fill="x")
        buttons = [
            ("Polygon mới (N)", self.start_new),
            ("Xóa polygon chọn (D)", self.delete_selected),
            ("Undo (U)", self.undo),
            ("Bỏ qua (S)", self.skip),
            ("Lưu và tiếp (Enter)", self.save_next),
            ("Thoát (Q)", self.window.destroy),
        ]
        for label, command in buttons:
            ttk.Button(bar, text=label, command=command).pack(side="left", padx=(0, 6))
        guide = (
            "Chọn polygon cũ bằng cách click vào bên trong. Kéo đỉnh nếu polygon có đúng 4 đỉnh; polygon nháp nhiều đỉnh thì xóa rồi vẽ lại.",
            "Vẽ mới: bấm Polygon mới, click 4 góc theo chiều quanh cụm phím; polygon tự thêm sau góc thứ tư.",
            "Single cần 1 polygon; Multi cần ít nhất 2; Negative phải để trống. Polygon ôm cụm phím, không gồm TrackPoint/palmrest.",
        )
        for line in guide:
            ttk.Label(self.window, text=line).pack(anchor="w", padx=10)
        self.canvas = tk.Canvas(self.window, background="#202124", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=8, pady=8)
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Configure>", self.on_resize)

    def on_resize(self, event) -> None:
        self.canvas_w, self.canvas_h = max(100, event.width), max(100, event.height)
        self.redraw()

    def load_current(self) -> None:
        if self.position >= len(self.todo):
            self.current_index = None
            self.canvas.delete("all")
            self.info.set("Đã đến cuối danh sách ảnh.")
            self.status.set("Đóng cửa sổ hoặc chạy lại nếu cần rà lại các hàng.")
            return
        self.current_index = self.todo[self.position]
        row = self.rows[self.current_index]
        path = (self.root / row["image"]).resolve()
        if self.root not in path.parents:
            raise ValueError(f"Đường dẫn ảnh ra ngoài manifest root: {row['image']}")
        if not path.is_file():
            self.status.set(f"Không tìm thấy ảnh: {path}")
            self.position += 1
            self.window.after(100, self.load_current)
            return
        with Image.open(path) as im:
            self.image = im.convert("RGB")
        label_rel = row["instance_label_path"].strip()
        label_path = (self.root / label_rel).resolve() if label_rel else None
        if label_path is not None and self.root not in label_path.parents:
            raise ValueError(f"Đường dẫn nhãn ra ngoài manifest root: {label_rel}")
        self.polygons = read_polygons(label_path, self.image.width, self.image.height)
        self.points = []
        self.selected = None
        self.drag_vertex = None
        self.redraw()
        self.info.set(f"{self.position + 1}/{len(self.todo)}  |  {row['image']}  |  {row['scene_class']}  |  {row['split']}  |  {row['group_id']}")
        self.status.set(f"Đang có {len(self.polygons)} polygon; trạng thái {row['review_status']}.")

    def redraw(self) -> None:
        self.canvas.delete("all")
        if self.image is None:
            return
        iw, ih = self.image.size
        self.scale = min(self.canvas_w / iw, self.canvas_h / ih, 1.0)
        dw, dh = max(1, round(iw * self.scale)), max(1, round(ih * self.scale))
        self.offset_x, self.offset_y = (self.canvas_w - dw) // 2, (self.canvas_h - dh) // 2
        shown = self.image.resize((dw, dh), Image.Resampling.LANCZOS)
        self.photo = ImageTk.PhotoImage(shown)
        self.canvas.create_image(self.offset_x, self.offset_y, image=self.photo, anchor="nw")
        for i, poly in enumerate(self.polygons):
            color = "#ff3030" if i == self.selected else COLORS[i % len(COLORS)]
            pts = [self.to_canvas(p) for p in poly]
            self.canvas.create_polygon(*[v for p in pts for v in p], outline=color, fill="", width=3, tags=(f"poly{i}",))
            if len(poly) == 4:
                for j, p in enumerate(pts):
                    radius = 5
                    self.canvas.create_oval(p[0]-radius,p[1]-radius,p[0]+radius,p[1]+radius,fill=color,outline="white",tags=(f"vertex{i}_{j}",))
        for i, point in enumerate(self.points):
            x, y = self.to_canvas(point)
            self.canvas.create_oval(x-5,y-5,x+5,y+5,fill="#ffe600",outline="black")
            if i:
                x0,y0=self.to_canvas(self.points[i-1]); self.canvas.create_line(x0,y0,x,y0 if False else y,fill="#ffe600",width=2)
        if self.points:
            self.status.set(f"Đang vẽ: đã chọn {len(self.points)}/4 góc; nhấn Esc để hủy.")

    def to_canvas(self, point: tuple[float, float]) -> tuple[float, float]:
        return self.offset_x + point[0] * self.scale, self.offset_y + point[1] * self.scale

    def to_image(self, x: float, y: float) -> tuple[float, float] | None:
        if self.image is None:
            return None
        px, py = (x - self.offset_x) / self.scale, (y - self.offset_y) / self.scale
        if not (0 <= px < self.image.width and 0 <= py < self.image.height):
            return None
        return px, py

    def on_press(self, event) -> None:
        point = self.to_image(event.x, event.y)
        if point is None:
            return
        if self.points or self.drawing:
            self.points.append(point)
            if len(self.points) == 4:
                try:
                    quad = order_corners(np.asarray(self.points, dtype=np.float32))
                    self.polygons.append([(float(x), float(y)) for x, y in quad])
                    self.selected = len(self.polygons) - 1
                    self.points = []
                    self.drawing = False
                    self.status.set("Polygon ajouté. Vérifie ses bords; Enter sauvegarde.")
                except ValueError as exc:
                    self.points = []
                    self.status.set(f"Bốn góc không tạo thành tứ giác hợp lệ: {exc}. Bắt đầu lại.")
                    self.drawing = True
            self.redraw()
            return
        if self.selected is not None and len(self.polygons[self.selected]) == 4:
            cvx, cvy = self.to_canvas(point)
            verts = [self.to_canvas(p) for p in self.polygons[self.selected]]
            nearest = min(range(4), key=lambda i: (verts[i][0]-event.x)**2 + (verts[i][1]-event.y)**2)
            if (verts[nearest][0]-event.x)**2 + (verts[nearest][1]-event.y)**2 <= 18**2:
                self.drag_vertex = nearest
                return
        for i in reversed(range(len(self.polygons))):
            if point_in_polygon(point, self.polygons[i]):
                self.selected = i
                self.status.set(f"Đã chọn polygon {i+1}; nhấn D để xóa hoặc kéo đỉnh nếu có 4 đỉnh.")
                self.redraw()
                return
        self.selected = None
        self.redraw()

    def on_drag(self, event) -> None:
        if self.drag_vertex is None or self.selected is None:
            return
        point = self.to_image(event.x, event.y)
        if point is not None:
            self.polygons[self.selected][self.drag_vertex] = point
            self.redraw()

    def on_release(self, _event) -> None:
        self.drag_vertex = None

    @property
    def drawing(self) -> bool:
        return getattr(self, "_drawing", False)

    @drawing.setter
    def drawing(self, value: bool) -> None:
        self._drawing = value

    def start_new(self) -> None:
        self.points = []
        self.drawing = True
        self.selected = None
        self.status.set("Bấm bốn góc ngoài cụm phím theo chiều quanh bàn phím.")
        self.redraw()

    def delete_selected(self) -> None:
        if self.selected is None:
            self.status.set("Click vào bên trong polygon cần xóa trước.")
            return
        self.polygons.pop(self.selected)
        self.selected = None
        self.redraw()
        self.status.set("Đã xóa polygon; vẽ lại bằng nút Polygon mới nếu cần.")

    def undo(self) -> None:
        if self.points:
            self.points.pop()
        elif self.selected is not None and self.selected == len(self.polygons) - 1:
            self.polygons.pop()
            self.selected = None
        self.redraw()

    def cancel_points(self) -> None:
        self.points = []
        self.drawing = False
        self.redraw()

    def skip(self) -> None:
        self.position += 1
        self.load_current()

    def save_next(self) -> None:
        if self.current_index is None or self.image is None:
            return
        if self.points:
            self.status.set("Polygon đang vẽ chưa đủ 4 góc; hoàn tất hoặc nhấn Esc.")
            return
        row = self.rows[self.current_index]
        is_negative = row["scene_class"] in NEGATIVE_CLASSES
        count = len(self.polygons)
        if is_negative and count:
            self.status.set("Ảnh negative không được chứa polygon; chọn và xóa polygon trước.")
            return
        if row["scene_class"] == "single_keyboard_in_scope" and count != 1:
            self.status.set(f"Single cần đúng 1 polygon; hiện có {count}.")
            return
        if row["scene_class"] == "multiple_keyboards_out_of_scope" and count < 2:
            self.status.set(f"Multi cần ít nhất 2 polygon; hiện có {count}.")
            return
        try:
            data = encode_polygons(self.polygons, self.image.width, self.image.height)
        except ValueError as exc:
            self.status.set(str(exc))
            return
        label_rel = row["instance_label_path"].strip()
        if label_rel:
            label_path = (self.root / label_rel).resolve()
            if self.root not in label_path.parents:
                self.status.set("Đường dẫn nhãn vượt ra ngoài thư mục gốc.")
                return
            label_path.parent.mkdir(parents=True, exist_ok=True)
            label_path.write_bytes(data)
        elif data:
            self.status.set("Manifest negative phải để instance_label_path rỗng.")
            return
        row["keyboard_instance_count"] = str(count)
        row["label_sha256"] = sha256(data)
        if self.args.approve:
            row["review_status"] = "negative_ready" if is_negative else "labeled_ready"
            row["reviewer"] = self.args.reviewer.strip()
            row["reviewed_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        else:
            row["review_status"] = "pending_label_review"
        with self.args.manifest.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=self.fields)
            writer.writeheader()
            writer.writerows(self.rows)
        self.save_overlay(row)
        self.position += 1
        self.load_current()

    def save_overlay(self, row: dict[str, str]) -> None:
        if self.image is None:
            return
        canvas_image = self.image.copy()
        draw = ImageDraw.Draw(canvas_image)
        for i, poly in enumerate(self.polygons):
            color = COLORS[i % len(COLORS)]
            draw.line(poly + [poly[0]], fill=color, width=max(2, round(min(canvas_image.size) / 350)))
        rel = Path(row["image"]).relative_to("batch_c/images")
        target = self.root / "batch_c" / "reviewed_overlays" / f"{rel.parent.name}_{rel.stem}_review.jpg"
        target.parent.mkdir(parents=True, exist_ok=True)
        canvas_image.save(target, quality=92)

    def run(self) -> None:
        self.window.mainloop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=REPO_ROOT / "outputs/keyboard-training/part_b_prep_20261204/part_b_data_inbox/batch_c_manifest.csv")
    parser.add_argument("--manifest-root", type=Path, default=REPO_ROOT / "outputs/keyboard-training/part_b_prep_20261204/part_b_data_inbox")
    parser.add_argument("--reviewer", default="")
    parser.add_argument("--approve", action="store_true", help="Mark saved rows ready after human review")
    parser.add_argument("--all-rows", action="store_true", help="Include rows already marked ready")
    args = parser.parse_args()
    try:
        BatchCEditor(args).run()
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
