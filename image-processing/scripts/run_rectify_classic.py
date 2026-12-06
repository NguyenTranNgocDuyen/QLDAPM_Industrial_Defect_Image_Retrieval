"""Run the classical keyboard-quad baseline on images in a folder tree."""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from keyboard_vision.rectify import find_corners, make_compare, warp


EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
REPO_ROOT = Path(__file__).resolve().parents[2]


def read_image(path: Path) -> np.ndarray:
    """Read an image with EXIF orientation applied, returning OpenCV BGR."""
    with Image.open(path) as image:
        rgb = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Folder of images; subfolders are included.")
    parser.add_argument(
        "--output", type=Path,
        default=REPO_ROOT / "outputs" / "keyboard-classic",
        help="Output folder (default: repo outputs/keyboard-classic).",
    )
    parser.add_argument("--max-side", type=int, default=800)
    parser.add_argument("--min-area-ratio", type=float, default=0.2)
    args = parser.parse_args()

    if not args.input.is_dir():
        parser.error(f"Input folder does not exist: {args.input}")
    if args.max_side < 1 or not 0 <= args.min_area_ratio <= 1:
        parser.error("--max-side must be positive and --min-area-ratio must be between 0 and 1")

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    paths = sorted(
        path for path in args.input.rglob("*")
        if path.is_file() and path.suffix.lower() in EXTENSIONS
    )
    counts = {"approx4": 0, "minarearect": 0, "fail": 0}
    rows = []

    for path in paths:
        relative = path.relative_to(args.input)
        try:
            image = read_image(path)
            corners, method = find_corners(
                image, max_side=args.max_side, min_area_ratio=args.min_area_ratio
            )
        except Exception as exc:
            corners, method = None, "fail"
            detail = f"{type(exc).__name__}: {exc}"
        else:
            detail = ""

        counts[method] += 1
        rows.append((relative.as_posix(), method, detail))
        if corners is None:
            continue

        warped = warp(image, corners)
        destination = output / relative.parent
        destination.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(destination / f"{relative.stem}_warped.jpg"), warped)
        cv2.imwrite(
            str(destination / f"{relative.stem}_compare.jpg"),
            make_compare(image, corners, warped),
        )

    with (output / "summary.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(("file", "method", "error"))
        writer.writerows(rows)

    total = len(paths)
    approx_rate = counts["approx4"] / total if total else 0.0
    print(f"Processed {total} images: {counts}")
    print(f"approx4 candidate rate: {approx_rate:.0%} (not a correctness score)")
    print(f"Review compare images and summary here: {output}")


if __name__ == "__main__":
    main()
