# Model 1 checkpoint cleanup — 2026-12-06

Removed three verified, unused checkpoint files after checking their SHA-256 hashes:

| Removed file | SHA-256 | Reason |
| --- | --- | --- |
| `outputs/keyboard-training/part_b_prep_20261204/combined_ab_yolo_package/colab_runs/combined_ab_weights_20261205_162450/run_640/weights/last.pt` | `6e5295bc57ff448165c468f7f2072512375b75a46d32b37cc095ef3cfb24ee79` | The run's evaluated and retained checkpoint is `best.pt`; this terminal snapshot was not used by the offline comparisons. |
| `outputs/keyboard-training/part_b_prep_20261204/combined_ab_yolo_package/colab_runs/combined_ab_weights_20261205_162450/run_800/weights/last.pt` | `25dd4c0b05b995bf1fb711db4c6cd934bba4a0cf26a181fc72b9c1984b6ee8b0` | The run's evaluated and retained checkpoint is `best.pt`; this terminal snapshot was not used by the offline comparisons. |
| `image-processing/keyboard_vision/weights/keyboard_quad_seg_yolo11n_v3.pt` | `cfd7c2c421139fdd88e1c59edb799f4eae464874a5f570561e78c4e65b4931b9` | Misnamed duplicate; exact bytes are retained under the documented v11 and dated Colab best-candidate names. |

Retained the A+B `run_640/weights/best.pt` and `run_800/weights/best.pt` checkpoints because both are used in the comparative diagnostics, as well as runtime/default and prior candidate checkpoints. No Runtime A1, manifest, dataset split, or inference code was changed. No holdout, DEV v2, or TEST split was opened.


## Follow-up local cleanup (2026-12-07)

At the user's request, removed 75 obsolete Model 1 checkpoint files (about 914.5 MiB) from this machine. This supersedes the earlier note above that retained prior candidates. The removed files covered rejected/older segmentation and pose candidates, training `last.pt`/epoch snapshots, cross-validation fold weights, old A+B candidates, and the failed one-time-holdout A+B copy at `outputs/model1_handoff_20261206/model1.pt` (SHA-256 `6f842865769221b732a08b9ff6116c22c0eea71b657d3367dfa4bca4fd761ed8`).

Retained the promoted A+B+Batch C `run_800/weights/best.pt` source and its runtime copy at `image-processing/keyboard_vision/weights/model1_keyboard_rectification.pt` (renamed from `keyboard_quad_seg_yolo11n_abc_run800_20261206.pt`). Both still match SHA-256 `b060c00d7f3832eb1335ac035de6f35ef98f520f097be08663a5b2c17149c2d9`. Other model families (phone damage, defect classifier, and keyboard bbox) were left untouched. Reports and evaluation outputs remain, but the removed historical checkpoints can no longer be used to rerun those old comparisons.
