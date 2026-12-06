"""Report SHA-256-identical images in the keyboard YOLO splits.

This only finds byte-identical files. Augmented variants (rotation, crop, or
brightness changes) do not have identical bytes and are not detected. No images
are changed or removed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
from collections import defaultdict
from pathlib import Path


SPLITS = ("train", "valid", "test2")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as image:
        for chunk in iter(lambda: image.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("data/keyboard_yolo"))
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("outputs/keyboard-training/exact-dup-check.csv"),
    )
    args = parser.parse_args()

    grouped = defaultdict(list)
    image_count = 0
    for split in SPLITS:
        folder = args.dataset / "images" / split
        for image in sorted(folder.iterdir()):
            if image.is_file() and image.suffix.lower() in IMAGE_SUFFIXES:
                digest = sha256_file(image)
                grouped[digest].append((split, image.relative_to(args.dataset).as_posix()))
                image_count += 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "sha256",
        "paths",
        "splits",
        "n_images",
        "duplicate_within_split",
        "duplicate_across_splits",
    ]
    within_groups = 0
    across_groups = 0
    with args.out.open("w", newline="", encoding="utf-8-sig") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for digest, entries in sorted(grouped.items()):
            split_counts = defaultdict(int)
            for split, _ in entries:
                split_counts[split] += 1
            within = any(count > 1 for count in split_counts.values())
            across = len(split_counts) > 1
            within_groups += within
            across_groups += across
            writer.writerow(
                {
                    "sha256": digest,
                    "paths": "|".join(path for _, path in entries),
                    "splits": "|".join(sorted(split_counts)),
                    "n_images": len(entries),
                    "duplicate_within_split": str(within).lower(),
                    "duplicate_across_splits": str(across).lower(),
                }
            )

    print(f"images_hashed={image_count}")
    print(f"unique_sha256_groups={len(grouped)}")
    print(f"exact_duplicate_groups_within_split={within_groups}")
    print(f"exact_duplicate_groups_across_splits={across_groups}")
    print(f"csv={args.out}")
    print(
        "Note: byte-identical SHA-256 checks do not detect augmented variants "
        "such as rotations, crops, or brightness changes."
    )


if __name__ == "__main__":
    main()
