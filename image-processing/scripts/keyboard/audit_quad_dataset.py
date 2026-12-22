"""Audit a quad GT CSV and optional provenance before dataset generation."""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path


def read_rows(path: Path):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        return list(reader), list(reader.fieldnames or [])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, type=Path, help="GT CSV with image and group_id columns")
    parser.add_argument("--images", required=True, type=Path)
    parser.add_argument("--provenance", type=Path)
    parser.add_argument("--min-per-group", type=int, default=1)
    args = parser.parse_args()
    rows, fields = read_rows(args.csv)
    issues = []
    if not {"image", "group_id"}.issubset(fields):
        parser.error("CSV must include image and group_id columns")
    names = [Path(row["image"]).as_posix() for row in rows]
    for name, count in Counter(names).items():
        if count > 1:
            issues.append(f"duplicate image name ({count} rows): {name}")
    groups = Counter()
    for row in rows:
        name = Path(row["image"]).as_posix()
        group = (row.get("group_id") or "").strip()
        if not group:
            issues.append(f"missing group_id: {name}")
        else:
            groups[group] += 1
        image = args.images / Path(name)
        if not image.is_file():
            issues.append(f"missing image: {name}")
        if any(token in Path(name).stem.lower() for token in ("overlay", "smoke", "debug", "rectified")):
            issues.append(f"suspicious derived-image filename; confirm clean original: {name}")
    for group, count in sorted(groups.items()):
        if count < args.min_per_group:
            issues.append(f"group below --min-per-group ({count}): {group}")
    if args.provenance:
        prov_rows, prov_fields = read_rows(args.provenance)
        if not {"image", "group_id"}.issubset(prov_fields):
            issues.append("provenance missing image/group_id columns")
        else:
            prov = {Path(r["image"]).as_posix(): (r.get("group_id") or "").strip() for r in prov_rows}
            for row in rows:
                name = Path(row["image"]).as_posix()
                if name not in prov:
                    issues.append(f"no provenance row: {name}")
                elif (row.get("group_id") or "").strip() != prov[name]:
                    issues.append(f"GT/provenance group_id mismatch: {name}")
    print(f"images={len(rows)} groups={len(groups)} per_group={dict(sorted(groups.items()))}")
    for issue in issues:
        print("ISSUE", issue)
    print(f"audit complete: {len(issues)} issue(s)")
    raise SystemExit(1 if issues else 0)


if __name__ == "__main__":
    main()
