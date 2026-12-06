import numpy as np

import csv
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from scripts.keyboard.label_quad import (
    mark_provenance_labeled,
    list_images,
    normalized_to_pixel,
    pixel_to_normalized,
)
from scripts.keyboard.check_quad_labels import validate


@contextmanager
def workspace_tempdir():
    base = Path(__file__).resolve().parents[2] / "outputs" / "pytest-local"
    base.mkdir(parents=True, exist_ok=True)
    directory = base / f"test-label-{uuid4().hex}"
    directory.mkdir()
    try:
        yield directory
    finally:
        for child in sorted(directory.rglob("*"), reverse=True):
            child.unlink() if child.is_file() else child.rmdir()
        directory.rmdir()


def test_pixel_to_normalized_orders_arbitrary_points():
    points = [(90, 80), (10, 10), (10, 80), (90, 10)]

    result = pixel_to_normalized(points, width=100, height=100)

    np.testing.assert_allclose(
        result,
        [[0.1, 0.1], [0.9, 0.1], [0.9, 0.8], [0.1, 0.8]],
        atol=1e-6,
    )


def test_pixel_normalized_round_trip_and_image_edge_clipping():
    points = np.array([[0, 0], [639, 0], [639, 479], [0, 479]], dtype=np.float32)

    normalized = pixel_to_normalized(points, width=640, height=480)
    restored = normalized_to_pixel(normalized, width=640, height=480)

    np.testing.assert_allclose(restored, points, atol=1e-4)


def test_normalized_to_pixel_orders_arbitrary_points():
    points = [(0.8, 0.9), (0.1, 0.1), (0.1, 0.9), (0.8, 0.1)]

    result = normalized_to_pixel(points, width=200, height=100)

    np.testing.assert_allclose(
        result,
        [[20, 10], [160, 10], [160, 90], [20, 90]],
        atol=1e-5,
    )


def test_overlay_validator_accepts_canonical_quad():
    points = np.array([[10, 10], [90, 10], [90, 70], [10, 70]], dtype=np.float32)

    assert validate(points, width=100, height=80) == []


def test_overlay_validator_flags_bounds_concavity_and_flip():
    outside = np.array([[-1, 10], [90, 10], [90, 70], [10, 70]], dtype=np.float32)
    assert "corner outside image" in validate(outside, 100, 80)

    concave = np.array([[10, 10], [90, 10], [50, 30], [10, 70]], dtype=np.float32)
    assert "concave or crossed point order" in validate(concave, 100, 80)

    flipped = np.array([[10, 10], [10, 70], [90, 70], [90, 10]], dtype=np.float32)
    assert "flipped corner order" in validate(flipped, 100, 80)


def test_confirmed_label_updates_status_without_changing_hold_decision():
    with workspace_tempdir() as tmp_path:
        path = tmp_path / "provenance.csv"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=("image", "decision", "label_status"))
            writer.writeheader()
            writer.writerow({"image": "hold/photo.jpg", "decision": "hold", "label_status": "unlabeled"})

        assert mark_provenance_labeled(path, "hold/photo.jpg") is True

        with path.open(newline="", encoding="utf-8-sig") as handle:
            row = next(csv.DictReader(handle))
        assert row["decision"] == "hold"
        assert row["label_status"] == "labeled"


def test_list_file_accepts_explicit_hold_image():
    with workspace_tempdir() as tmp_path:
        image = tmp_path / "web" / "held.jpg"
        image.parent.mkdir()
        image.write_bytes(b"image")
        listing = tmp_path / "hold24.txt"
        listing.write_text("web/held.jpg\n", encoding="utf-8")

        assert list_images(tmp_path, listing) == [image]
