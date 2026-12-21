"""Versioned thresholds for keyboard inspection; deliberately separate from phone damage."""
CONFIG = {
    "version": "keyboard-quad-stage1-v1",
    "max_upload_bytes": 25 * 1024 * 1024,
    "quality": {"min_blur": 45.0, "min_brightness": 28.0, "max_brightness": 230.0,
                "max_clipping_ratio": 0.20},
    "quad": {"work_max_side": 800, "canny_low": 50, "canny_high": 150, "close_kernel": 15,
             "min_area_frac": 0.06, "max_area_frac": 0.97, "frame_area_frac": 0.93,
             "border_margin": 3, "min_angle": 55.0, "max_angle": 125.0,
             "min_aspect": 1.0, "max_aspect": 4.5, "min_edge_density": 0.02,
             "min_confidence": 0.45},
    "grid": {"min_keys": 10, "min_rows": 2, "max_rows": 7,
             "min_keys_per_supported_row": 4, "min_supported_rows": 2,
             "max_dimension_cv": 0.60, "max_row_dimension_cv": 0.38,
             "min_gap_factor": 0.25, "max_gap_factor": 2.5},
    "keys": {"min_area": 350, "max_area_fraction": 0.08, "row_tolerance_factor": 0.65},
}

# Training data roles for the keyboard models.
DATASET_ROLES = {
    "key_detector": "datasets/keyboard/external/keyboard-key-detection/dataset_final",
    "keyboard_defect": "datasets/keyboard/derived/bsx-keyboard-defect",
    "keyboard_defect_label": "keyboard_defect",
    "unsupported_specific_labels": ("missing_key", "shifted_key", "tilted_key"),
}
