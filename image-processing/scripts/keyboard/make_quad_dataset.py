"""Build a grouped YOLO-seg dataset from human-confirmed keyboard quads.

By default, ``hold`` images are omitted. ``--include-hold`` admits labeled hold
images into train only. Roboflow ``train_only`` rows never enter val or test;
``val_test_candidate`` rows must be self-captured and are split by group_id.
Synthetic examples are training-only.
"""
from __future__ import annotations

import argparse
import csv
import random
import re
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.eval_keyboard_quad import crop_nonblack, synth_scene  # noqa: E402

IMG = {".jpg", ".jpeg", ".png"}
PROVENANCE_FIELDS = {"image", "source", "group_id", "decision", "label_status"}


def decision_split(decision: str, include_hold: bool) -> str | None:
    """Return a fixed split, an eligible real-image category, or None to omit."""
    if decision == "hold":
        return "train" if include_hold else None
    if decision == "train_only":
        return "train"
    if decision == "val_test_candidate":
        return "grouped_self"
    return None


def assign_group_splits(groups, val_fraction=0.15, test_fraction=0.15, seed=0):
    """Assign whole self-captured groups to train/val/test; require val and test."""
    groups = sorted(set(groups))
    if len(groups) < 2:
        raise ValueError(
            "At least two labeled, independent self-captured group_id values are "
            "required to create separate validation and test sets."
        )
    rng = random.Random(seed)
    rng.shuffle(groups)
    n = len(groups)
    n_val = max(1, round(n * val_fraction))
    n_test = max(1, round(n * test_fraction))
    while n_val + n_test > n:
        if n_val > n_test and n_val > 1:
            n_val -= 1
        elif n_test > 1:
            n_test -= 1
        elif n_val > 1:
            n_val -= 1
        else:
            break
    result = {}
    for group in groups[:n_val]:
        result[group] = "val"
    for group in groups[n_val:n_val + n_test]:
        result[group] = "test"
    for group in groups[n_val + n_test:]:
        result[group] = "train"
    return result


def read_provenance(path: Path):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = PROVENANCE_FIELDS - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"provenance.csv is missing columns: {sorted(missing)}")
        rows = list(reader)
    by_image = {}
    for row in rows:
        key = Path(row["image"]).as_posix()
        if key in by_image:
            raise ValueError(f"Duplicate provenance image path: {key}")
        by_image[key] = row
    return by_image


def collect_real_items(real_dir: Path, provenance_path: Path, include_hold=False,
                       val_fraction=0.15, test_fraction=0.15, seed=0):
    """Collect labeled items allowed by provenance, before assigning self groups."""
    rows = read_provenance(provenance_path)
    items, counts = [], {"hold_skipped": 0, "unlabeled_skipped": 0, "excluded": 0, "missing": 0}
    self_groups, fixed_train_groups = set(), set()
    for rel, row in rows.items():
        decision = row["decision"].strip()
        status = row["label_status"].strip().lower()
        if decision == "hold" and not include_hold:
            counts["hold_skipped"] += 1
            continue
        fixed = decision_split(decision, include_hold)
        if fixed is None and decision != "val_test_candidate":
            counts["excluded"] += 1
            continue
        if status != "labeled":
            counts["unlabeled_skipped"] += 1
            continue
        image = (real_dir / Path(rel)).resolve()
        try:
            image.relative_to(real_dir.resolve())
        except ValueError:
            raise ValueError(f"Provenance path escapes --real directory: {rel}")
        label = image.with_suffix(".txt")
        if not image.is_file() or not label.is_file():
            counts["missing"] += 1
            continue
        if fixed == "grouped_self":
            source = row["source"].strip().lower()
            if "self-captured" not in source:
                raise ValueError(f"val_test_candidate must be self-captured: {rel}")
            group = row["group_id"].strip()
            if not group:
                raise ValueError(f"Missing group_id for self-captured image: {rel}")
            self_groups.add(group)
            split = None
        else:
            group = row["group_id"].strip()
            split = "train"
            if group:
                fixed_train_groups.add(group)
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", rel.replace("/", "__"))
        items.append({"name": f"real_{safe_name}", "image": image, "label": label,
                      "group_id": group, "split": split, "decision": decision})
    conflicts = self_groups & fixed_train_groups
    if conflicts:
        raise ValueError(
            "A group_id is marked both train-only/hold and val-test eligible: "
            + ", ".join(sorted(conflicts))
        )
    if not self_groups:
        raise ValueError("No labeled self-captured groups are available for validation/test.")
    assignments = assign_group_splits(
        self_groups, val_fraction=val_fraction, test_fraction=test_fraction, seed=seed
    )
    for item in items:
        if item["decision"] == "val_test_candidate":
            item["split"] = assignments[item["group_id"]]
    return items, counts


def write_label(path: Path, gt: np.ndarray, shape):
    h, w = shape[:2]
    vals = " ".join(f"{x / w:.6f} {y / h:.6f}" for x, y in gt)
    path.write_text(f"0 {vals}\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--synthetic")
    ap.add_argument("--n", type=int, default=600)
    ap.add_argument("--real")
    ap.add_argument("--provenance", type=Path, help="Required with --real; includes decision, group_id, and label_status.")
    ap.add_argument("--include-hold", action="store_true", help="Include labeled hold images in train only.")
    ap.add_argument("--val", type=float, default=0.15, help="Fraction of self-captured groups for val.")
    ap.add_argument("--test", type=float, default=0.15, help="Fraction of self-captured groups for test.")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if not 0 < a.val < 1 or not 0 < a.test < 1 or a.val + a.test >= 1:
        ap.error("--val and --test must be positive and sum to less than 1")
    if a.real and not a.provenance:
        ap.error("--provenance is required with --real so hold images are excluded by default")
    if not a.real and a.provenance:
        ap.error("--provenance requires --real")

    out = Path(a.out)
    if any((out / "images" / s).exists() and any((out / "images" / s).iterdir()) for s in ("train", "val", "test")):
        ap.error(f"Output contains existing images; choose a fresh --out directory: {out}")

    rng = np.random.default_rng(a.seed)
    random.seed(a.seed)
    items = []
    counts = {"hold_skipped": 0, "unlabeled_skipped": 0, "excluded": 0, "missing": 0}
    if a.synthetic:
        files = sorted(p for p in Path(a.synthetic).iterdir() if p.suffix.lower() in IMG)
        if not files:
            ap.error("--synthetic contains no supported images")
        if a.n < 1:
            ap.error("--n must be at least 1 when using --synthetic")
        for i in range(a.n):
            crop = crop_nonblack(cv2.imread(str(random.choice(files))))
            scene, gt = synth_scene(crop, rng)
            items.append({"name": f"syn_{i:05d}", "array": scene, "gt": gt, "split": "train"})
    if a.real:
        try:
            real_items, counts = collect_real_items(
                Path(a.real), a.provenance, a.include_hold,
                val_fraction=a.val, test_fraction=a.test, seed=a.seed,
            )
        except ValueError as exc:
            ap.error(str(exc))
        items.extend(real_items)

    if not items:
        ap.error("No labeled images were eligible for this dataset")
    if not any(item["split"] == "train" for item in items):
        ap.error("No training images remain after provenance filtering")

    for split in ("train", "val", "test"):
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)
    split_counts = {split: 0 for split in ("train", "val", "test")}
    for item in items:
        split = item["split"]
        if "array" in item:
            image_path = out / "images" / split / f"{item['name']}.jpg"
            label_path = out / "labels" / split / f"{item['name']}.txt"
            cv2.imwrite(str(image_path), item["array"])
            write_label(label_path, item["gt"], item["array"].shape)
        else:
            shutil.copy2(item["image"], out / "images" / split / f"{item['name']}{item['image'].suffix.lower()}")
            shutil.copy2(item["label"], out / "labels" / split / f"{item['name']}.txt")
        split_counts[split] += 1
    (out / "data.yaml").write_text(
        f"path: {out.resolve().as_posix()}\ntrain: images/train\nval: images/val\ntest: images/test\nnames:\n  0: keyboard\n",
        encoding="utf-8",
    )
    print(f"{sum(split_counts.values())} images -> {out}; splits={split_counts}; filtering={counts}")
    if a.include_hold:
        print("--include-hold active: labeled hold images were added to TRAIN only.")


if __name__ == "__main__":
    main()
