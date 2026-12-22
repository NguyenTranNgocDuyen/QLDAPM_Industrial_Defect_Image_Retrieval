import csv
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

SCRIPT = Path(__file__).with_name("apply_exclude_list.py")
ROOT = Path(__file__).resolve().parents[1] / "outputs" / "keyboard-training" / "_test_tmp"
ROOT.mkdir(parents=True, exist_ok=True)


def sandbox():
    p = ROOT / uuid.uuid4().hex
    p.mkdir()
    return p


def cleanup(p):
    shutil.rmtree(p, ignore_errors=False)


def run(dst, rules, source_map=None, *extra):
    rule = dst / "rules.csv"
    rule.write_text(rules, encoding="utf-8")
    cmd = [sys.executable, str(SCRIPT), "--dst", str(dst), "--list", str(rule)]
    if source_map:
        cmd += ["--source-map", str(source_map)]
    cmd += list(extra)
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env)


def setup(dst, names):
    for sub in ("images", "labels"):
        (dst / sub / "train").mkdir(parents=True, exist_ok=True)
    for name in names:
        (dst / "images/train" / name).write_bytes(b"image")
        (dst / "labels/train" / (Path(name).stem + ".txt")).write_text(
            "0 0.5 0.5 0.5 0.5\n"
        )


def test_old_mode_dry_run_and_repeat():
    t = sandbox()
    try:
        d = t / "data"
        setup(d, ["a.jpg"])
        rules = "split,pattern,reason\ntrain,a,review\n"
        result = run(d, rules)
        assert "DRY-RUN" in result.stdout and (d / "images/train/a.jpg").exists()
        assert run(d, rules, None, "--apply").returncode == 0
        repeated = run(d, rules, None, "--apply")
        assert "0 " in repeated.stdout and "train/a" in repeated.stdout
    finally:
        cleanup(t)


def test_source_map_patterns_and_allow_multiple():
    t = sandbox()
    try:
        d = t / "data"
        setup(d, ["one.jpg", "two.jpg"])
        source_map = t / "map.csv"
        source_map.write_text(
            "split,source_image,output_image\n"
            "train,orig_jpg.rf.a.jpg,one.jpg\n"
            "train,orig_jpg.rf.b.jpg,two.jpg\n",
            encoding="utf-8",
        )
        rules = "split,pattern,reason\ntrain,absent,no\ntrain,orig,dup\n"
        result = run(d, rules, source_map)
        assert "0 " in result.stdout and "one.jpg" in result.stdout and "two.jpg" in result.stdout
        assert len(list((d / "images/train").glob("*.jpg"))) == 2
        result = run(d, rules, source_map, "--apply", "--allow-multiple")
        assert "2 " in result.stdout and not list((d / "images/train").glob("*.jpg"))
    finally:
        cleanup(t)


def test_suffix_pattern_is_split_scoped_and_disambiguates_prefix():
    t = sandbox()
    try:
        d = t / "data"
        setup(d, ["one.jpg", "other.jpg"])
        (d / "images/valid").mkdir(parents=True)
        (d / "labels/valid").mkdir(parents=True)
        (d / "images/valid/val.jpg").write_bytes(b"image")
        (d / "labels/valid/val.txt").write_text("0 0.5 0.5 0.5 0.5\n")
        source_map = t / "map.csv"
        source_map.write_text(
            "split,source_image,output_image\n"
            "train,keyboard-1_jpg.rf.a.jpg,one.jpg\n"
            "train,keyboard-12_jpg.rf.b.jpg,other.jpg\n"
            "valid,keyboard-1_jpg.rf.c.jpg,val.jpg\n",
            encoding="utf-8",
        )
        rules = "split,pattern,reason\ntrain,keyboard-1_jpg.rf.,leak\n"
        result = run(d, rules, source_map, "--apply")
        assert "ÁP DỤNG: 1 ảnh" in result.stdout
        assert not (d / "images/train/one.jpg").exists()
        assert not (d / "labels/train/one.txt").exists()
        assert (d / "excluded/train/images/one.jpg").exists()
        assert (d / "excluded/train/labels/one.txt").exists()
        assert (d / "images/train/other.jpg").exists()
        assert (d / "labels/train/other.txt").exists()
        assert (d / "images/valid/val.jpg").exists()
        assert (d / "labels/valid/val.txt").exists()
    finally:
        cleanup(t)


def test_prefix_without_suffix_is_ambiguous_and_skipped():
    t = sandbox()
    try:
        d = t / "data"
        setup(d, ["one.jpg", "other.jpg"])
        source_map = t / "map.csv"
        source_map.write_text(
            "split,source_image,output_image\n"
            "train,keyboard-1_jpg.rf.a.jpg,one.jpg\n"
            "train,keyboard-12_jpg.rf.b.jpg,other.jpg\n",
            encoding="utf-8",
        )
        rules = "split,pattern,reason\ntrain,keyboard-1,review\n"
        result = run(d, rules, source_map)
        assert "[mơ hồ - BỎ QUA] train/keyboard-1 khớp 2 ảnh" in result.stdout
        assert (d / "images/train/one.jpg").exists()
        assert (d / "images/train/other.jpg").exists()
        assert (d / "labels/train/one.txt").exists()
        assert (d / "labels/train/other.txt").exists()
    finally:
        cleanup(t)
