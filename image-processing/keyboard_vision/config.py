"""Versioned thresholds for keyboard inspection; deliberately separate from phone damage."""
CONFIG = {
    "version": "keyboard-baseline-v1",
    "max_upload_bytes": 25 * 1024 * 1024,
    "quality": {"min_blur": 45.0, "min_brightness": 28.0, "max_brightness": 230.0,
                "max_clipping_ratio": 0.20},
    "keys": {"min_area": 350, "max_area_fraction": 0.08, "row_tolerance_factor": 0.65,
             "shift_factor": 0.38, "tilt_degrees": 12.0, "missing_gap_factor": 1.85,
             "min_width_factor": 0.35, "max_width_factor": 3.8,
             "min_height_factor": 0.45, "max_height_factor": 2.4,
             "min_area_factor": 0.25, "max_area_factor": 8.0},
    "grid": {"min_keys": 10, "min_rows": 2, "max_rows": 7,
             "min_keys_per_supported_row": 4, "min_supported_rows": 2,
             "max_dimension_cv": 0.60, "max_row_dimension_cv": 0.38,
             "min_gap_factor": 0.25, "max_gap_factor": 2.5,
             "max_angle_spread_degrees": 18.0,
             "bright_key_threshold": 180},
    "roi_fallback": {"min_cluster_keys": 10, "cluster_dilation_factor": 4.0,
                     "min_dilation_px": 24, "max_dilation_px": 120},
}

# Dataset roles are declarative only. Runtime remains the OpenCV baseline until a
# separately trained model is explicitly configured; phone-damage data is never used.
DATASET_ROLES = {
    "key_detector": "datasets/keyboard/external/keyboard-key-detection/dataset_final",
    "keyboard_defect": "datasets/keyboard/derived/bsx-keyboard-defect",
    "keyboard_defect_label": "keyboard_defect",
    "unsupported_specific_labels": ("missing_key", "shifted_key", "tilted_key"),
}
