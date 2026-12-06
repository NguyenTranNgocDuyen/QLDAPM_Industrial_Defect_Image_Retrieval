"""Build and check a group-separated Model 1 manifest (no training/inference).

Default source is the 82-row GPU package manifest. `--check-only` validates the
generated manifest without rebuilding it. Test assignment uses a fixed SHA-256
ranking seed and never reads model predictions.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np


REPO = Path(__file__).resolve().parents[2]
SOURCE_ROOT = Path("outputs/keyboard-training/phase5_gpu_upload_2026-11-29/keyboard_quad_phase5_dataset_2026-11-29")
SOURCE_MANIFEST = SOURCE_ROOT / "dataset_manifest.csv"
OUTPUT_ROOT = Path("datasets/keyboard/model1_group_split_20261201")
MANIFEST = OUTPUT_ROOT / "manifest.csv"
COUNTS = OUTPUT_ROOT / "split_counts.csv"
SOURCE_COUNTS = OUTPUT_ROOT / "source_counts.csv"
SEED = "model1-split-seed-20261201:"
NEGATIVE_SEED = "model1-negative-split-seed-20261201:"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
FIELDS = ["image", "group_id", "source", "split", "negative", "label", "sha256", "label_sha256", "split_rule", "label_status"]


def classify_source(row: dict[str, str]) -> str:
    source = (row.get("source") or "").strip().lower().replace("-", "_")
    paths = " ".join((row.get("source_path") or "", row.get("image") or "")).lower()
    if "roboflow" in source or "roboflow" in paths or ".rf." in paths:
        return "roboflow"
    if "self_capture" in source or "self-capture" in paths or "self_capture" in paths:
        return "self_capture"
    return "unknown"


def deterministic_group_order(groups: set[str]) -> list[str]:
    return sorted(groups, key=lambda g: hashlib.sha256((SEED + g).encode("utf-8")).hexdigest())


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_exclusions(root: Path) -> dict[str, dict[str, str]]:
    path = root / "excluded.csv"
    if not path.is_file():
        return {}
    rows = read_csv(path)
    exclusions = {}
    for row in rows:
        image = (row.get("image") or "").replace("\\", "/").strip()
        if image:
            exclusions[image] = row
    return exclusions


def build_rows(source_rows: list[dict[str, str]], previous: list[dict[str, str]]) -> list[dict[str, str]]:
    positive = []
    sources_by_group: dict[str, str] = {}
    source_split_by_group: dict[str, set[str]] = defaultdict(set)
    for row in source_rows:
        source = classify_source(row)
        group = (row.get("group_id") or "").strip()
        if not group:
            raise ValueError(f"Missing group_id in source manifest row: {row.get('image')}")
        prior_source = sources_by_group.setdefault(group, source)
        if prior_source != source:
            raise ValueError(f"Conflicting source labels within group {group}: {prior_source}/{source}")
        source_split_by_group[group].add((row.get("split") or "").strip().lower())
        positive.append({
            "image": str((SOURCE_ROOT / row["image"]).as_posix()),
            "group_id": group,
            "source": source,
            "split": "train",  # filled at group level below
            "negative": "false",
            "label": str((SOURCE_ROOT / row["label"]).as_posix()),
            "sha256": (row.get("sha256") or "").strip().lower(),
            "label_sha256": (row.get("label_sha256") or "").strip().lower(),
            "split_rule": "group_hash_seed_20261201_frozen",
            "label_status": "labeled",
        })

    self_groups = {g for g, s in sources_by_group.items() if s == "self_capture"}
    # Historical Phase 3 val/test groups are train-only under the requested policy.
    reserved_train = {
        g for g in self_groups
        if source_split_by_group[g] & {"val", "valid", "validation", "test"}
    }
    eligible = self_groups - reserved_train
    ordered = deterministic_group_order(eligible)
    if len(eligible) < 9 or len(reserved_train) + max(0, len(eligible) - 9) < 1:
        raise ValueError(
            f"Not enough self_capture groups: total={len(self_groups)}, reserved_train={len(reserved_train)}, "
            f"eligible_for_dev_test={len(eligible)}; need 6 test + 3 dev + at least 1 train group."
        )
    test_groups, dev_groups = set(ordered[:6]), set(ordered[6:9])
    train_groups = (set(sources_by_group) - test_groups - dev_groups)
    if not train_groups:
        raise ValueError("No group remains for train after dev/test assignment.")

    for row in positive:
        if row["source"] != "self_capture":
            row["split"] = "train"
        elif row["group_id"] in test_groups:
            row["split"] = "test"
        elif row["group_id"] in dev_groups:
            row["split"] = "dev"
        else:
            row["split"] = "train"

    # Keep appended intake rows if the original 82-row source manifest is rebuilt later.
    source_images = {r["image"] for r in positive}
    extras = [dict(r) for r in previous if r.get("image") not in source_images]
    for row in extras:
        if not row.get("source"):
            row["source"] = "unknown"
    return positive + extras


def ensure_negative_scaffold(root: Path) -> None:
    for split in ("train", "dev", "test"):
        for tree in ("images", "labels"):
            d = root / tree / f"negative_{split}"
            d.mkdir(parents=True, exist_ok=True)
            keep = d / ".gitkeep"
            if not keep.exists():
                keep.write_text("", encoding="utf-8")


def validate(rows: list[dict[str, str]], root: Path) -> tuple[list[str], dict[tuple[str, str], dict[str, int]]]:
    issues: list[str] = []
    groups: dict[str, set[str]] = defaultdict(set)
    hashes: dict[str, set[str]] = defaultdict(set)
    counts: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: {"images": 0, "groups": 0, "negative": 0})
    seen_group_pairs: set[tuple[str, str, str]] = set()
    registered_images: set[str] = set()
    registered_labels: set[str] = set()
    exclusions = read_exclusions(root)
    manifest_images = {(r.get("image") or "").replace("\\", "/") for r in rows}
    for image, record in exclusions.items():
        if image not in manifest_images:
            issues.append(f"excluded image is not in manifest: {image}")
        if not (record.get("reason") or "").strip():
            issues.append(f"excluded image has no reason: {image}")

    for row in rows:
        image_rel = (row.get("image") or "").replace("\\", "/")
        if image_rel in exclusions:
            registered_images.add(image_rel)
            continue
        label_rel = (row.get("label") or "").replace("\\", "/")
        group = (row.get("group_id") or "").strip()
        source = (row.get("source") or "unknown").strip()
        split = (row.get("split") or "").strip()
        is_negative = str(row.get("negative", "")).lower() == "true"
        if not image_rel or not label_rel or not group or split not in {"train", "dev", "test"}:
            issues.append(f"incomplete row: {image_rel or row}")
            continue
        if image_rel in registered_images:
            issues.append(f"duplicate manifest image path: {image_rel}")
        registered_images.add(image_rel)
        if label_rel in registered_labels:
            issues.append(f"label is assigned to more than one image: {label_rel}")
        registered_labels.add(label_rel)
        if str(row.get("negative", "")).lower() not in {"true", "false"}:
            issues.append(f"negative must be true/false: {image_rel}")
        groups[split].add(group)
        counts[(split, source)]["images"] += 1
        counts[(split, source)]["negative"] += int(is_negative)
        if (source, split, group) not in seen_group_pairs:
            counts[(split, source)]["groups"] += 1
            seen_group_pairs.add((source, split, group))
        if not is_negative and source in {"roboflow", "unknown"} and split != "train":
            issues.append(f"{source} row outside train: {image_rel}")
        if not is_negative and group.startswith("T") and split != "train":
            issues.append(f"new T-prefix positive outside train: {image_rel}")
        img_path, label_path = REPO / image_rel, REPO / label_rel
        if not img_path.is_file():
            issues.append(f"missing image: {image_rel}")
            continue
        digest = hashlib.sha256(img_path.read_bytes()).hexdigest()
        expected = (row.get("sha256") or "").strip().lower()
        if expected and digest != expected:
            issues.append(f"image hash differs from manifest: {image_rel}")
        hashes[split].add(digest)
        if not label_path.is_file():
            issues.append(f"missing label: {label_rel}")
            continue
        label_digest = hashlib.sha256(label_path.read_bytes()).hexdigest()
        expected_label = (row.get("label_sha256") or "").strip().lower()
        if expected_label and label_digest != expected_label:
            issues.append(f"label hash differs from manifest: {label_rel}")
        label_lines = label_path.read_text(encoding="utf-8-sig").splitlines()
        if is_negative:
            if label_path.stat().st_size != 0:
                issues.append(f"negative label is not empty: {label_rel}")
            continue
        image = cv2.imread(str(img_path))
        if image is None:
            issues.append(f"unreadable image: {image_rel}")
            continue
        if len(label_lines) != 1:
            issues.append(f"expected one quad label line: {label_rel}")
            continue
        try:
            values = np.asarray([float(x) for x in label_lines[0].split()], dtype=np.float32)
        except ValueError:
            issues.append(f"non-numeric label: {label_rel}")
            continue
        if len(values) != 9 or int(values[0]) != 0:
            issues.append(f"expected class 0 and four corners: {label_rel}")
            continue
        q = values[1:].reshape(4, 2)
        if not np.isfinite(q).all() or np.any(q < 0) or np.any(q > 1):
            issues.append(f"quad coordinate outside image: {label_rel}")
            continue
        contour = q.reshape(-1, 1, 2)
        if not cv2.isContourConvex(contour) or cv2.contourArea(contour) <= 1e-8:
            issues.append(f"quad not convex: {label_rel}")
        if cv2.contourArea(contour, oriented=True) <= 0 or int(np.argmin(q[:, 0] + q[:, 1])) != 0:
            issues.append(f"quad order is not TL,TR,BR,BL: {label_rel}")

    for a, b in (("train", "dev"), ("train", "test"), ("dev", "test")):
        overlap = groups[a] & groups[b]
        if overlap:
            issues.append(f"group overlap {a}/{b}: {sorted(overlap)}")
        repeated = hashes[a] & hashes[b]
        if repeated:
            issues.append(f"image hash overlap {a}/{b}: {len(repeated)} hash(es)")

    negative_groups = {r.get("group_id", ""): r.get("split", "") for r in rows
                       if str(r.get("negative", "")).lower() == "true"
                       and (r.get("image", "").replace("\\", "/") not in exclusions)}
    if len(negative_groups) >= 10:
        ranked = sorted(negative_groups, key=lambda g: hashlib.sha256((NEGATIVE_SEED + g).encode("utf-8")).hexdigest())
        expected = {g: ("dev" if i < 4 else "test" if i < 10 else "train") for i, g in enumerate(ranked)}
        for group, split in expected.items():
            if negative_groups[group] != split:
                issues.append(f"negative seed assignment mismatch for {group}: expected {split}, got {negative_groups[group]}")

    # Any negative image added to a scaffold folder must be registered in the manifest.
    for split in ("train", "dev", "test"):
        folder = root / "images" / f"negative_{split}"
        if folder.is_dir():
            for p in folder.rglob("*"):
                if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS:
                    rel = p.relative_to(REPO).as_posix()
                    if rel not in registered_images:
                        issues.append(f"unregistered negative image: {rel}")
    return issues, counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source-manifest", type=Path, default=REPO / SOURCE_MANIFEST)
    ap.add_argument("--output-dir", type=Path, default=REPO / OUTPUT_ROOT)
    ap.add_argument("--check-only", action="store_true", help="Validate existing manifest; do not rebuild it.")
    ap.add_argument("--require-negative-targets", action="store_true", help="Require dev=4 and test=6..8 negative rows.")
    args = ap.parse_args()
    manifest = args.output_dir / "manifest.csv"
    if args.check_only:
        if not manifest.is_file():
            ap.error(f"manifest not found: {manifest}")
        rows = read_csv(manifest)
    else:
        if not args.source_manifest.is_file():
            ap.error(f"source manifest not found: {args.source_manifest}")
        old_rows = read_csv(manifest) if manifest.is_file() else []
        rows = build_rows(read_csv(args.source_manifest), old_rows)
        ensure_negative_scaffold(args.output_dir)
        write_csv(manifest, rows, FIELDS)

    issues, counts = validate(rows, args.output_dir)
    split_groups: dict[str, set[str]] = defaultdict(set)
    split_images: Counter[str] = Counter()
    split_negatives: Counter[str] = Counter()
    exclusions = read_exclusions(args.output_dir)
    active_rows = [r for r in rows if (r.get("image") or "").replace("\\", "/") not in exclusions]
    for row in active_rows:
        split = row.get("split", "")
        split_images[split] += 1
        split_negatives[split] += int(str(row.get("negative", "")).lower() == "true")
        split_groups[split].add(row.get("group_id", ""))
    split_source: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    source_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in active_rows:
        split_source[(row.get("split", ""), row.get("source", "unknown"))].append(row)
        source_rows[row.get("source", "unknown")].append(row)
    count_rows = []
    for split in ("train", "dev", "test"):
        split_rows = [r for r in active_rows if r.get("split") == split]
        count_rows.append({"split": split, "source": "all", "images": len(split_rows),
                           "groups": len({r.get("group_id", "") for r in split_rows}),
                           "negative": sum(str(r.get("negative", "")).lower() == "true" for r in split_rows),
                           "positive": sum(str(r.get("negative", "")).lower() != "true" for r in split_rows)})
        for source in ("self_capture", "roboflow", "unknown"):
            sr = split_source[(split, source)]
            count_rows.append({"split": split, "source": source, "images": len(sr),
                               "groups": len({r.get("group_id", "") for r in sr}),
                               "negative": sum(str(r.get("negative", "")).lower() == "true" for r in sr),
                               "positive": sum(str(r.get("negative", "")).lower() != "true" for r in sr)})
    source_count_rows = []
    for source in ("self_capture", "roboflow", "unknown"):
        sr = source_rows[source]
        source_count_rows.append({"source": source, "images": len(sr),
                                  "groups": len({r.get("group_id", "") for r in sr})})
    source_count_rows.append({"source": "all", "images": len(active_rows),
                              "groups": len({r.get("group_id", "") for r in active_rows})})
    if not args.check_only:
        write_csv(args.output_dir / "split_counts.csv", count_rows,
                  ["split", "source", "images", "groups", "negative", "positive"])
        write_csv(args.output_dir / "source_counts.csv", source_count_rows, ["source", "images", "groups"])
    if args.require_negative_targets:
        if split_negatives["dev"] != 4:
            issues.append(f"negative target dev=4 unmet: {split_negatives['dev']}")
        if not 6 <= split_negatives["test"] <= 8:
            issues.append(f"negative target test=6..8 unmet: {split_negatives['test']}")
    print("source,images,groups")
    for r in source_count_rows:
        print(f"{r['source']},{r['images']},{r['groups']}")
    print("split,source,images,groups,negative,positive")
    for r in count_rows:
        print(f"{r['split']},{r['source']},{r['images']},{r['groups']},{r['negative']},{r['positive']}")
    if not any(split_negatives.values()):
        print("NEGATIVE_PENDING: no negative images yet; scaffold created; targets dev=4, test=6..8, train=remaining")
    if exclusions:
        print(f"EXCLUDED: {len(exclusions)} manifest image(s) excluded from label checks and split counts")
    for issue in issues:
        print("FAIL:", issue)
    print(f"manifest={manifest}")
    print(f"checker={'PASS' if not issues else 'FAIL'}")
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
