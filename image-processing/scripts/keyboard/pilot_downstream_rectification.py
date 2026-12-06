"""Pilot: rectification giúp bước downstream (ContourKeyDetector -> gom hàng -> heuristic) được bao nhiêu?

Đặt file này ở image-processing/scripts/keyboard/ và chạy từ thư mục image-processing:

  python -m scripts.keyboard.pilot_downstream_rectification \
      --dataset ../datasets/keyboard/quad_phase3_2026-11-27 --splits train val \
      --groups ../outputs/keyboard-training/self-capture/phase3_split_manifest_2026-11-27.csv \
      --weights keyboard_vision/weights/keyboard_quad_seg_yolo11n_v1b.pt --out /tmp/pilot

Thiết kế
  R  = ảnh nguồn nắn bằng quad GROUND TRUTH (khung "chính diện" tham chiếu).
  Ref = ContourKeyDetector + gom hàng + heuristic chạy trên R.
  Q  = R bị nghiêng bằng homography ĐÃ BIẾT (pitch/yaw) đặt trên nền ngẫu nhiên.
  Nhánh trên Q (mọi kết quả được đưa về khung Q và so bằng IoU đa giác với Ref):
    A_crop     : không nắn; cắt hình chữ nhật bao quanh quad GT (giống pipeline không có rectification)
    B_gt_warp  : nắn bằng quad GT (cận trên của Model 1)
    C_model    : nắn bằng quad do YOLO-seg dự đoán trên Q (phụ: phân phối ảnh tổng hợp khác ảnh thật)
    D_opencv   : nắn bằng quad của OpenCV baseline (tùy chọn)

Giới hạn (ghi vào báo cáo):
  * Nền mặc định là clutter tổng hợp (hoặc --bg-dir); canvas co theo hộp bao quad để kích thước bàn phím trong khung không đổi theo góc.
  * Ref là kết quả của chính detector trên R, nên đây đo mức NHẤT QUÁN so với khung chính diện, không phải độ đúng tuyệt đối.
  * Ảnh tổng hợp sạch hơn ảnh thật; nhánh B nội suy hai lần nên hơi mờ (bất lợi nhẹ cho B).
  * Không đo retrieval, không đo độ chính xác phát hiện lỗi thật (nguồn không có nhãn từng phím).
Không bao giờ chạy trên split test: script từ chối.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from keyboard_vision.pipeline import ContourKeyDetector, cluster_rows, geometry_defects
from shared_vision.perspective import PerspectiveCorrectionError, correct_perspective, order_corners

IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


# ---------- hình học ----------
def box_poly(k) -> np.ndarray:
    return np.array([[k.x, k.y], [k.x + k.w, k.y], [k.x + k.w, k.y + k.h], [k.x, k.y + k.h]], np.float32)


def map_poly(poly: np.ndarray, M: np.ndarray) -> np.ndarray:
    return cv2.perspectiveTransform(poly.reshape(-1, 1, 2).astype(np.float32), M.astype(np.float64)).reshape(-1, 2)


def _ccw(p: np.ndarray) -> np.ndarray:
    return p if cv2.contourArea(p.astype(np.float32), oriented=True) >= 0 else p[::-1].copy()


def poly_iou(p: np.ndarray, q: np.ndarray) -> float:
    p, q = _ccw(p.astype(np.float32)), _ccw(q.astype(np.float32))
    inter, _ = cv2.intersectConvexConvex(p, q)
    if inter <= 0:
        return 0.0
    union = cv2.contourArea(p) + cv2.contourArea(q) - inter
    return float(inter / union) if union > 0 else 0.0


def match(ref_polys, det_polys, thr: float) -> list[tuple[int, int]]:
    """Ghép tham lam theo IoU giảm dần; chỉ tính IoU khi hộp bao chồng nhau."""
    if not ref_polys or not det_polys:
        return []
    rb = np.array([[p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()] for p in ref_polys])
    db = np.array([[p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()] for p in det_polys])
    pairs = []
    for i, r in enumerate(rb):
        ok = np.where((db[:, 0] < r[2]) & (db[:, 2] > r[0]) & (db[:, 1] < r[3]) & (db[:, 3] > r[1]))[0]
        for j in ok:
            v = poly_iou(ref_polys[i], det_polys[j])
            if v >= thr:
                pairs.append((v, i, int(j)))
    pairs.sort(reverse=True)
    used_i, used_j, out = set(), set(), []
    for _, i, j in pairs:
        if i not in used_i and j not in used_j:
            used_i.add(i); used_j.add(j); out.append((i, j))
    return out


def ari(a: list[int], b: list[int]) -> float:
    """Adjusted Rand Index (không cần sklearn)."""
    n = len(a)
    if n < 2:
        return float("nan")
    ua, ia = np.unique(a, return_inverse=True)
    ub, ib = np.unique(b, return_inverse=True)
    cont = np.zeros((len(ua), len(ub)))
    for x, y in zip(ia, ib):
        cont[x, y] += 1
    c2 = lambda v: v * (v - 1) / 2.0
    sum_ij = c2(cont).sum(); sum_a = c2(cont.sum(1)).sum(); sum_b = c2(cont.sum(0)).sum()
    expected = sum_a * sum_b / c2(n)
    maxi = 0.5 * (sum_a + sum_b)
    return float((sum_ij - expected) / (maxi - expected)) if maxi != expected else 1.0


def clutter_background(h: int, w: int, rng: np.random.Generator, bg_images: list | None = None) -> np.ndarray:
    """Nền không phẳng: ảnh thật nếu có --bg-dir, nếu không thì nhiễu đa tỉ lệ + gradient + hình chữ nhật lộn xộn."""
    if bg_images:
        img = cv2.imread(str(bg_images[int(rng.integers(len(bg_images)))]))
        if img is not None:
            ih, iw = img.shape[:2]
            s = max(h / ih, w / iw)
            img = cv2.resize(img, (max(w, int(iw * s) + 1), max(h, int(ih * s) + 1)))
            y0 = int(rng.integers(0, img.shape[0] - h + 1)); x0 = int(rng.integers(0, img.shape[1] - w + 1))
            return img[y0:y0 + h, x0:x0 + w].copy()
    bg = np.zeros((h, w, 3), np.float32)
    for sigma, amp in ((60, 22), (15, 12), (4, 6)):      # độ lệch chuẩn từng tầng (mức xám)
        layer = cv2.GaussianBlur(rng.normal(0, 1, (h, w, 3)).astype(np.float32), (0, 0), sigma)
        bg += amp * layer / (float(layer.std()) + 1e-6)
    gx = np.linspace(rng.uniform(-30, 30), rng.uniform(-30, 30), w, dtype=np.float32)[None, :, None]
    bg += gx + float(rng.uniform(80, 170))
    out = np.clip(bg, 0, 255).astype(np.uint8)
    for _ in range(int(rng.integers(6, 14))):          # vật thể gây nhiễu
        x0, y0 = int(rng.integers(0, w)), int(rng.integers(0, h))
        x1, y1 = min(w, x0 + int(rng.integers(w // 12, w // 4))), min(h, y0 + int(rng.integers(h // 12, h // 4)))
        out[y0:y1, x0:x1] = rng.integers(30, 220, 3)
    return cv2.GaussianBlur(out, (0, 0), 1.2)


def tilt_plane(R: np.ndarray, pitch: float, yaw: float, rng: np.random.Generator,
               margin: float = 1.25, bg_images: list | None = None):
    """Đặt ảnh phẳng R lên nền với pitch/yaw đã biết; canvas tự co theo hộp bao của quad nên
    bàn phím luôn chiếm tỷ lệ khung tương đương ở mọi góc (tránh nhiễu do kích thước vật thể).
    Trả (Q, H, dst_corners)."""
    h, w = R.shape[:2]
    f = 1.2 * max(w, h)
    th, ph = np.deg2rad(pitch), np.deg2rad(yaw)
    rx = np.array([[1, 0, 0], [0, np.cos(th), -np.sin(th)], [0, np.sin(th), np.cos(th)]])
    ry = np.array([[np.cos(ph), 0, np.sin(ph)], [0, 1, 0], [-np.sin(ph), 0, np.cos(ph)]])
    c3 = np.array([[-w / 2, -h / 2, 0], [w / 2, -h / 2, 0], [w / 2, h / 2, 0], [-w / 2, h / 2, 0]])
    pts = c3 @ (ry @ rx).T
    z = pts[:, 2] + f
    uv = np.stack([f * pts[:, 0] / z, f * pts[:, 1] / z], 1)
    lo, hi = uv.min(0), uv.max(0)
    size = (hi - lo) * margin
    cw, ch = int(np.ceil(size[0])), int(np.ceil(size[1]))
    uv = (uv - (lo + hi) / 2 + [cw / 2, ch / 2]).astype(np.float32)
    src = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float32)
    H = cv2.getPerspectiveTransform(src, uv)
    bg = clutter_background(ch, cw, rng, bg_images)
    warped = cv2.warpPerspective(R, H, (cw, ch), flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), H, (cw, ch), flags=cv2.INTER_NEAREST) > 0
    Q = bg.copy(); Q[mask] = warped[mask]
    return Q, H, uv


# ---------- downstream ----------
def run_downstream(img: np.ndarray):
    keys = ContourKeyDetector().detect(img)
    rows = cluster_rows(keys)
    defects = geometry_defects(rows)
    return keys, rows, defects


def read_quad(label_path: Path, w: int, h: int) -> np.ndarray | None:
    for line in label_path.read_text().splitlines():
        t = line.split()
        if len(t) == 9:
            v = np.array(t[1:], np.float32).reshape(4, 2) * [w, h]
            v[:, 0] = v[:, 0].clip(0, w - 1); v[:, 1] = v[:, 1].clip(0, h - 1)
            return order_corners(v)
    return None


def evaluate_branch(name, Q, ref_polys_Q, ref_rows, quad_Q, quad_fn, H_unused, args):
    """Trả dict kết quả cho một nhánh. quad_fn(Q) -> corners hoặc None (chỉ dùng cho C/D)."""
    out = {"branch": name, "status": "ok", "n_det": 0, "matched": 0, "recall": 0.0, "precision": 0.0,
           "ari": float("nan"), "defects": 0}
    try:
        if name == "A_crop":
            x0, y0 = np.floor(quad_Q.min(0)).astype(int); x1, y1 = np.ceil(quad_Q.max(0)).astype(int)
            x0, y0 = max(x0, 0), max(y0, 0)
            crop = Q[y0:y1, x0:x1]
            keys, rows, defects = run_downstream(crop)
            polys = [box_poly(k) + [x0, y0] for k in keys]
        else:
            corners = quad_Q if name == "B_gt_warp" else quad_fn(Q)
            if corners is None:
                out["status"] = "abstain"; return out
            rect = correct_perspective(Q, corners)
            keys, rows, defects = run_downstream(rect.image)
            inv = np.linalg.inv(rect.transform_matrix)
            polys = [map_poly(box_poly(k), inv) for k in keys]
    except PerspectiveCorrectionError:
        out["status"] = "abstain"; return out
    if len(keys) < 8 or len(rows) < 2:           # cùng ngưỡng với keyboard_api: không đủ lưới thì không kết luận
        out["status"] = "insufficient_grid"; out["n_det"] = len(keys); return out
    pairs = match(ref_polys_Q, polys, args.iou)
    out.update(n_det=len(keys), matched=len(pairs), defects=len(defects),
               recall=len(pairs) / max(len(ref_polys_Q), 1), precision=len(pairs) / max(len(keys), 1))
    if len(pairs) >= 2:
        out["ari"] = ari([ref_rows[i] for i, _ in pairs], [keys[j].row for _, j in pairs])
    return out


# ---------- tổng hợp ----------
def bootstrap_ci(group_vals: list[float], rng, n=1000):
    v = np.array([x for x in group_vals if x == x])
    if len(v) == 0:
        return float("nan"), float("nan"), float("nan")
    means = [rng.choice(v, len(v), replace=True).mean() for _ in range(n)]
    return float(v.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def summarize(rows: list[dict], seed: int) -> list[dict]:
    rng = np.random.default_rng(seed)
    cells = defaultdict(lambda: defaultdict(list))
    for r in rows:
        cells[(r["tilt"], r["branch"])][r["group"]].append(r)
    out = []
    for (tilt, branch), groups in sorted(cells.items()):
        allr = [r for g in groups.values() for r in g]
        rec = bootstrap_ci([np.mean([r["recall"] for r in g]) for g in groups.values()], rng)
        pre = bootstrap_ci([np.mean([r["precision"] for r in g]) for g in groups.values()], rng)
        ok = [r for r in allr if r["status"] == "ok"]
        out.append({"tilt": tilt, "branch": branch, "images": len(allr), "groups": len(groups),
                    "grid_ok_rate": round(len(ok) / len(allr), 3),
                    "abstain_rate": round(sum(r["status"] == "abstain" for r in allr) / len(allr), 3),
                    "recall_mean": round(rec[0], 3), "recall_ci95": [round(rec[1], 3), round(rec[2], 3)],
                    "precision_mean": round(pre[0], 3), "precision_ci95": [round(pre[1], 3), round(pre[2], 3)],
                    "ari_rows_mean_when_ok": round(float(np.nanmean([r["ari"] for r in ok])), 3) if ok and any(r["ari"] == r["ari"] for r in ok) else None,
                    "defects_per_image_when_ok": round(float(np.mean([r["defects"] for r in ok])), 2) if ok else None,
                    "ref_defects_per_image": round(float(np.mean([r["ref_defects"] for r in allr])), 2)})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", type=Path, required=True, help="YOLO-seg: <root>/images/<split>, <root>/labels/<split>")
    ap.add_argument("--splits", nargs="+", default=["train", "val"])
    ap.add_argument("--groups", type=Path, help="CSV ánh xạ ảnh -> group (cột --image-col, --group-col)")
    ap.add_argument("--image-col", default="image"); ap.add_argument("--group-col", default="group_id")
    ap.add_argument("--split-col", default="split", help="cột split trong --groups; chỉ nạp các dòng thuộc --splits")
    ap.add_argument("--tilts", default="0:0,20:0,40:0,55:0,0:30,35:30,45:-30", help="pitch:yaw độ, cách nhau dấu phẩy")
    ap.add_argument("--weights", type=Path, help="checkpoint YOLO-seg cho nhánh C (mặc định theo KEYBOARD_QUAD_WEIGHTS)")
    ap.add_argument("--no-model", action="store_true", help="bỏ nhánh C")
    ap.add_argument("--opencv-localizer", action="store_true", help="thêm nhánh D (quad OpenCV baseline)")
    ap.add_argument("--bg-dir", type=Path, help="thư mục ảnh nền (tùy chọn); mặc định nền nhiễu/clutter tổng hợp")
    ap.add_argument("--margin", type=float, default=1.25, help="canvas = hộp bao quad x margin (bàn phím chiếm tỷ lệ khung ổn định)")
    ap.add_argument("--iou", type=float, default=0.5); ap.add_argument("--min-ref-keys", type=int, default=20)
    ap.add_argument("--seed", type=int, default=0); ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    if any(s.lower().startswith("test") for s in args.splits):
        sys.exit("Từ chối: không chạy pilot trên split test. Dùng train/val (hoặc dev mới).")
    args.out.mkdir(parents=True, exist_ok=True)
    tilts = [tuple(float(x) for x in t.split(":")) for t in args.tilts.split(",")]

    gmap = {}
    if args.groups:
        allowed = {x.lower() for x in args.splits}
        with args.groups.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if args.split_col not in (reader.fieldnames or []):
                print(f"CẢNH BÁO: manifest không có cột '{args.split_col}'; không lọc theo split (dùng --split-col).", file=sys.stderr)
            for r in reader:
                sp = (r.get(args.split_col) or "").strip().lower()
                if sp and sp not in allowed:      # không nạp group của split không dùng (vd. test)
                    continue
                gmap[Path(r[args.image_col]).stem] = r[args.group_col]

    quad_fns = {}
    if not args.no_model:
        if args.weights:
            from keyboard_vision.yolo_quad_localizer import YoloKeyboardQuadLocalizer
            from keyboard_vision.quad_localizer import KeyboardQuadLocalizer
            loc = YoloKeyboardQuadLocalizer(weights=args.weights, fallback=None)
        else:
            from keyboard_vision.yolo_quad_localizer import make_localizer
            loc = make_localizer()
        def _c(img, loc=loc):
            q = loc.localize(img)
            return q.corners if q.detected else None
        quad_fns["C_model"] = _c
    if args.opencv_localizer:
        from keyboard_vision.quad_localizer import KeyboardQuadLocalizer
        cvloc = KeyboardQuadLocalizer()
        def _d(img):
            q = cvloc.localize(img)
            return q.corners if q.detected else None
        quad_fns["D_opencv"] = _d

    rng = np.random.default_rng(args.seed)
    bg_images = sorted(p for p in args.bg_dir.rglob("*") if p.suffix.lower() in IMG_EXT) if args.bg_dir else None
    rows_out, skipped = [], []
    for split in args.splits:
        for img_path in sorted(p for p in (args.dataset / "images" / split).iterdir() if p.suffix.lower() in IMG_EXT):
            lab = args.dataset / "labels" / split / (img_path.stem + ".txt")
            image = cv2.imread(str(img_path))
            if image is None or not lab.is_file():
                skipped.append((img_path.name, "thiếu ảnh/nhãn")); continue
            quad = read_quad(lab, image.shape[1], image.shape[0])
            try:
                R = correct_perspective(image, quad).image
            except PerspectiveCorrectionError as e:
                skipped.append((img_path.name, f"không nắn được bằng quad GT: {e}")); continue
            ref_keys, ref_rowlist, ref_def = run_downstream(R)
            if len(ref_keys) < args.min_ref_keys or len(ref_rowlist) < 3:
                skipped.append((img_path.name, f"tham chiếu yếu: {len(ref_keys)} phím, {len(ref_rowlist)} hàng")); continue
            ref_polys_R = [box_poly(k) for k in ref_keys]
            ref_row_ids = [k.row for k in ref_keys]
            group = gmap.get(img_path.stem, img_path.stem)
            for pitch, yaw in tilts:
                t = tilt_plane(R, pitch, yaw, rng, args.margin, bg_images)
                label = f"pitch{pitch:g}_yaw{yaw:g}"
                if t is None:
                    skipped.append((f"{img_path.name}@{label}", "homography ra ngoài khung")); continue
                Q, H, uv = t
                quad_area_frac = float(cv2.contourArea(np.asarray(uv, dtype=np.float32)) / (Q.shape[0] * Q.shape[1]))
                ref_polys_Q = [map_poly(p, H) for p in ref_polys_R]
                for name in ["A_crop", "B_gt_warp"] + list(quad_fns):
                    res = evaluate_branch(name, Q, ref_polys_Q, ref_row_ids, uv, quad_fns.get(name), H, args)
                    res.update(image=img_path.name, group=group, split=split, tilt=label,
                               n_ref=len(ref_keys), ref_defects=len(ref_def), quad_area_frac=quad_area_frac)
                    rows_out.append(res)
            print(f"[{split}] {img_path.name}: ref {len(ref_keys)} phím, {len(ref_rowlist)} hàng", flush=True)

    if not rows_out:
        sys.exit("Không có dòng kết quả nào; xem pilot_skipped.csv")
    keys = ["image", "group", "split", "tilt", "branch", "status", "n_ref", "n_det", "matched", "recall",
            "precision", "ari", "defects", "ref_defects", "quad_area_frac"]
    with (args.out / "pilot_rows.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore"); w.writeheader(); w.writerows(rows_out)
    with (args.out / "pilot_skipped.csv").open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([("item", "reason"), *skipped])
    summary = summarize(rows_out, args.seed)
    (args.out / "pilot_summary.json").write_text(json.dumps(
        {"config": {k: str(v) for k, v in vars(args).items()}, "n_source_images": len({r["image"] for r in rows_out}),
         "n_groups": len({r["group"] for r in rows_out}), "summary": summary}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1)[:4000])


if __name__ == "__main__":
    main()
