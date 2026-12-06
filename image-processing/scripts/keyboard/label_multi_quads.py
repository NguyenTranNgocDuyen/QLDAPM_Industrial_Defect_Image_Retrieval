"""Locally label every visible keyboard as a four-corner YOLO-seg polygon."""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np

from scripts.keyboard.label_quad import list_images, pixel_to_normalized, read_image
from shared_vision.perspective import PerspectiveCorrectionError, order_corners


WINDOW = "Multi-keyboard quad labeler"
HEADER = 150
FIELDS = [
    "image", "instance_index", "tl_x", "tl_y", "tr_x", "tr_y",
    "br_x", "br_y", "bl_x", "bl_y", "notes", "group_id",
]
GUIDE = (
    "Label each visible keyboard once; one quad per physical keyboard.",
    "Trace outer key-cluster boundary; exclude screen, hinge, touchpad, palm rest and laptop shell.",
    "Do not label closed laptops/screens as keyboards. If a keyboard boundary is unclear, press S to skip the image.",
    "Click 4 corners, then A to add that keyboard. Repeat for all keyboards in the image.",
    "Enter saves this image; U undo point / last quad; R reset current; D delete last quad; S skip; Q quit.",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image_dir", type=Path)
    parser.add_argument("--csv", type=Path, required=True, help="GT CSV; one row per keyboard instance.")
    parser.add_argument("--label-dir", type=Path, required=True, help="YOLO-seg output directory.")
    parser.add_argument("--list-file", type=Path, help="Optional UTF-8 list of images relative to image_dir.")
    args = parser.parse_args()

    try:
        files = list_images(args.image_dir, args.list_file)
    except FileNotFoundError as exc:
        parser.error(str(exc))
    if not files:
        parser.error(f"No supported images found under {args.image_dir}")

    args.csv.parent.mkdir(parents=True, exist_ok=True)
    args.label_dir.mkdir(parents=True, exist_ok=True)
    existing_rows: list[dict[str, str]] = []
    if args.csv.exists():
        with args.csv.open(newline="", encoding="utf-8-sig") as f:
            existing_rows = list(csv.DictReader(f))
    done = {Path(r.get("image", "")).as_posix() for r in existing_rows}
    colors = [(0, 220, 0), (255, 180, 0), (220, 0, 220), (0, 220, 220), (255, 120, 80)]
    state: dict = {"points": [], "polygons": [], "image": None, "scale": 1.0, "offset": (0, HEADER)}

    def on_mouse(event, x, y, _flags, _param):
        if event != cv2.EVENT_LBUTTONDOWN or state["image"] is None:
            return
        ox, oy = state["offset"]
        scale = state["scale"]
        px, py = (x - ox) / scale, (y - oy) / scale
        h, w = state["image"].shape[:2]
        if 0 <= px <= w - 1 and 0 <= py <= h - 1 and len(state["points"]) < 4:
            state["points"].append((px, py))

    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(WINDOW, on_mouse)
    skipped: list[str] = []

    for path in files:
        rel = path.relative_to(args.image_dir).as_posix()
        if rel in done:
            print(f"Already labeled, skipping: {rel}")
            continue
        img = read_image(path)
        h, w = img.shape[:2]
        scale = min(1.0, 1400 / w, 850 / h)
        state.update(points=[], polygons=[], image=img, scale=scale, offset=(0, HEADER))
        while True:
            display = cv2.resize(img, None, fx=scale, fy=scale) if scale != 1 else img.copy()
            shown = np.full((display.shape[0] + HEADER, display.shape[1], 3), 24, dtype=np.uint8)
            shown[HEADER:] = display
            for i, line in enumerate(GUIDE):
                cv2.putText(shown, line, (8, 19 + i * 19), cv2.FONT_HERSHEY_SIMPLEX, .43,
                            (245, 245, 245), 1, cv2.LINE_AA)
            cv2.putText(shown, f"{rel} | committed keyboards: {len(state['polygons'])} | current points: {len(state['points'])}/4",
                        (8, 133), cv2.FONT_HERSHEY_SIMPLEX, .45, (0, 220, 255), 1, cv2.LINE_AA)

            for idx, poly in enumerate(state["polygons"]):
                color = colors[idx % len(colors)]
                pts = np.round(np.asarray(poly) * scale).astype(np.int32)
                pts[:, 1] += HEADER
                cv2.polylines(shown, [pts.reshape(-1, 1, 2)], True, color, 2, cv2.LINE_AA)
                center = tuple(np.mean(pts, axis=0).astype(int))
                cv2.putText(shown, str(idx + 1), center, cv2.FONT_HERSHEY_SIMPLEX, .8, color, 2, cv2.LINE_AA)

            pts = state["points"]
            for i, (x, y) in enumerate(pts):
                q = (round(x * scale), round(y * scale + HEADER))
                cv2.circle(shown, q, 6, (0, 255, 255), -1)
                cv2.putText(shown, str(i + 1), (q[0] + 7, q[1] - 7), cv2.FONT_HERSHEY_SIMPLEX,
                            .7, (0, 255, 255), 2, cv2.LINE_AA)
            if len(pts) >= 2:
                pp = np.round(np.asarray(pts) * scale).astype(np.int32)
                pp[:, 1] += HEADER
                cv2.polylines(shown, [pp.reshape(-1, 1, 2)], False, (0, 255, 255), 2, cv2.LINE_AA)
            cv2.imshow(WINDOW, shown)
            key = cv2.waitKey(20) & 0xFF
            try:
                if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                    cv2.destroyAllWindows()
                    return
            except cv2.error:
                cv2.destroyAllWindows()
                return

            if key in (ord("a"), ord("A")):
                if len(pts) != 4:
                    print("Select exactly four corners before pressing A.")
                    continue
                try:
                    ordered = order_corners(pts)
                except PerspectiveCorrectionError as exc:
                    print(f"Invalid quad: {exc}")
                    continue
                if not cv2.isContourConvex(ordered.astype(np.float32).reshape(-1, 1, 2)):
                    print("Quad is concave/crossed; reset or adjust the corners.")
                    continue
                state["polygons"].append(ordered.tolist())
                state["points"] = []
            elif key in (ord("u"), ord("U")):
                if pts:
                    pts.pop()
                elif state["polygons"]:
                    state["polygons"].pop()
            elif key in (ord("r"), ord("R")):
                state["points"] = []
            elif key in (ord("d"), ord("D")):
                if state["polygons"]:
                    state["polygons"].pop()
            elif key in (ord("s"), ord("S")):
                skipped.append(rel)
                print(f"Skipped for review: {rel}")
                break
            elif key in (ord("q"), ord("Q"), 27):
                cv2.destroyAllWindows()
                return
            elif key in (10, 13):
                if pts:
                    print("Press A to commit the current four corners before saving.")
                    continue
                if not state["polygons"]:
                    print("Add at least one keyboard quad or press S to skip.")
                    continue
                label_path = args.label_dir / Path(rel).with_suffix(".txt")
                label_path.parent.mkdir(parents=True, exist_ok=True)
                gt_rows = []
                label_lines = []
                for idx, polygon in enumerate(state["polygons"], start=1):
                    points = np.asarray(polygon, dtype=np.float64)
                    normalized = pixel_to_normalized(points, w, h)
                    label_lines.append("0 " + " ".join(f"{v:.6f}" for v in normalized.reshape(-1)))
                    row = {"image": rel, "instance_index": str(idx), "notes": "", "group_id": ""}
                    for name, (x, y) in zip(("tl", "tr", "br", "bl"), points):
                        row[name + "_x"] = f"{x:.2f}"
                        row[name + "_y"] = f"{y:.2f}"
                    gt_rows.append(row)
                label_path.write_text("\n".join(label_lines) + "\n", encoding="utf-8")
                existing_rows.extend(gt_rows)
                with args.csv.open("w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.DictWriter(f, fieldnames=FIELDS)
                    writer.writeheader()
                    writer.writerows(existing_rows)
                done.add(rel)
                print(f"Saved {len(gt_rows)} keyboard(s): {rel} -> {label_path}")
                break

    cv2.destroyAllWindows()
    if skipped:
        skip_path = args.csv.with_name(args.csv.stem + "_skipped.csv")
        with skip_path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=("image", "status"))
            writer.writeheader()
            writer.writerows({"image": item, "status": "skipped_for_manual_review"} for item in skipped)
        print(f"Skipped-image list: {skip_path}")


if __name__ == "__main__":
    main()
