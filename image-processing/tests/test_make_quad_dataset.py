import csv
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from scripts.keyboard.make_quad_dataset import (
    assign_group_splits,
    collect_real_items,
    decision_split,
)


@contextmanager
def workspace_tempdir():
    base = Path(__file__).resolve().parents[2] / "outputs" / "pytest-local"
    base.mkdir(parents=True, exist_ok=True)
    directory = base / f"test-make-{uuid4().hex}"
    directory.mkdir()
    try:
        yield directory
    finally:
        for child in sorted(directory.rglob("*"), reverse=True):
            child.unlink() if child.is_file() else child.rmdir()
        directory.rmdir()


def _write_item(root, rel, decision, group, source, status="labeled"):
    image = root / rel
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b"image")
    image.with_suffix(".txt").write_text("0 0.1 0.1 0.9 0.1 0.9 0.9 0.1 0.9\n")
    return {
        "image": rel,
        "source": source,
        "license": "test",
        "group_id": group,
        "decision": decision,
        "note": "",
        "label_status": status,
    }


def test_hold_images_are_excluded_by_default_and_train_only_when_enabled():
    assert decision_split("hold", include_hold=False) is None
    assert decision_split("hold", include_hold=True) == "train"
    assert decision_split("train_only", include_hold=False) == "train"

    with workspace_tempdir() as tmp_path:
        rows = [
            _write_item(tmp_path, "hold/a.jpg", "hold", "web_a", "unknown"),
            _write_item(tmp_path, "rf/a.jpg", "train_only", "rf_a", "Roboflow"),
            _write_item(tmp_path, "self/a.jpg", "val_test_candidate", "self_a", "self-captured"),
            _write_item(tmp_path, "self/b.jpg", "val_test_candidate", "self_b", "self-captured"),
        ]
        provenance = tmp_path / "provenance.csv"
        with provenance.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

        default_items, default_counts = collect_real_items(tmp_path, provenance)
        hold_items, hold_counts = collect_real_items(tmp_path, provenance, include_hold=True)

        assert all(item["decision"] != "hold" for item in default_items)
        assert default_counts["hold_skipped"] == 1
        included = [item for item in hold_items if item["decision"] == "hold"]
        assert len(included) == 1 and included[0]["split"] == "train"
        assert hold_counts["hold_skipped"] == 0
        assert {item["split"] for item in default_items if item["decision"] == "val_test_candidate"} == {"val", "test"}


def test_group_assignment_is_deterministic_and_keeps_every_group_once():
    groups = [f"scene_{i}" for i in range(10)]

    first = assign_group_splits(groups, seed=23)
    second = assign_group_splits(reversed(groups), seed=23)

    assert first == second
    assert set(first.values()) == {"train", "val", "test"}
    assert len(first) == len(groups)


def test_hold_group_cannot_overlap_a_held_out_self_capture_group():
    with workspace_tempdir() as root:
        rows = [
            _write_item(root, "hold/a.jpg", "hold", "shared_scene", "unknown"),
            _write_item(root, "self/a.jpg", "val_test_candidate", "shared_scene", "self-captured"),
            _write_item(root, "self/b.jpg", "val_test_candidate", "self_other", "self-captured"),
        ]
        provenance = root / "provenance.csv"
        with provenance.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

        try:
            collect_real_items(root, provenance, include_hold=True)
        except ValueError as exc:
            assert "group_id is marked both train-only/hold" in str(exc)
        else:
            raise AssertionError("expected a group split conflict")
