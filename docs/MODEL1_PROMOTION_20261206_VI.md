# Bàn giao Model 1 — promote checkpoint A+B+C (2026-12-06)

## Cấu hình runtime

- Checkpoint mặc định: `image-processing/keyboard_vision/weights/model1_keyboard_rectification.pt` (trước đây đặt tên tạm là `keyboard_quad_seg_yolo11n_abc_run800_20261206.pt`; đảm nhiệm bước YOLO-seg detect bàn phím và trích xuất 4 góc phục vụ nắn phối cảnh OpenCV)
- Nguồn: `outputs/keyboard-training/part_b_prep_20261204/combined_abc_yolo_package/colab_runs/combined_ab_weights_20261206_153950/run_800/weights/best.pt`
- SHA-256: `b060c00d7f3832eb1335ac035de6f35ef98f520f097be08663a5b2c17149c2d9`
- Profile mặc định: `ab_run800_staging`
- Inference image size: `640`; primary confidence: `0.70`; prediction floor: `0.25`.
- OpenCV fallback: tắt trong profile mặc định. Thiếu checkpoint, lỗi khởi tạo hoặc guard từ chối thì fail-closed; API trả `insufficient_evidence`.
- Có thể đổi checkpoint qua `KEYBOARD_QUAD_WEIGHTS`. Profile legacy `runtime` chỉ bật khi đặt rõ `KEYBOARD_QUAD_PROFILE=runtime`.

## Căn cứ promote

Người dùng yêu cầu promote checkpoint này thành mặc định runtime vào ngày 2026-12-06. Runtime dùng chính xác profile đã đánh giá, không thay ngưỡng guard.

Đánh giá staging trên `val_b` gộp gồm 27 ảnh / 22 group (21 ảnh Part B và 6 ảnh `dev_c`):

| Nguồn | Single đạt / sai | Multi bị chặn | Multi false accept | Negative false positive |
|---|---:|---:|---:|---:|
| Part B `val_b` | 4/8 / 0 | 6/7 | 0/7 | 0/6 |
| Batch C `dev_c` | 2/2 / 0 | 2/2 | 0/2 | 0/2 |
| Gộp | 6/10 / 0 | 8/9 | 0/9 | 0/8 |

Bốn ảnh single còn lại trả abstain: `pb_s5`, `pb_s21`, `pb_s22`, `pb_s24`. Báo cáo từng ảnh và overlay nằm trong `outputs/keyboard-training/part_b_prep_20261204/combined_abc_yolo_package/colab_runs/combined_ab_weights_20261206_153950/offline_staging_profile_val_b_20261206/`.

Kiểm tra Part A `split=train` (88 ảnh / 65 group đã tham gia train) đạt 74/80 single E2E, 1 warp sai và 0/8 negative false positive. Đây là kiểm tra in-sample, không phải validation độc lập.

## Giới hạn đã biết

- Validation `val_b + dev_c` nhỏ và đã được dùng để phát triển/chọn checkpoint; các số trên không phải ước lượng tổng quát hóa độc lập.
- `holdout_b` đã được mở một lần trước đó cho candidate A+B (không phải checkpoint A+B+C hiện tại). Lượt đó **không đạt**: chỉ 1/4 single có warp usable so với gate `>=3/4`; 1 warp sai, cùng 0/2 multi false accept và 0/3 negative false positive. Holdout đã tiêu thụ; không chạy lại hoặc tinh chỉnh theo kết quả này.
- Checkpoint A+B+C được promote theo yêu cầu rõ ràng của người dùng dù chưa có blind holdout mới. Không báo cáo checkpoint này là đã vượt final holdout.

## Mốc liên quan

- ZIP train A+B+C SHA-256: `5f3fdbfc7d286c06f62ee71bb5d28bbcaa725375bb8be8cfda69454485b4f4f2`.
- Mask mAP50–95 tốt nhất trong log validation Colab: `0.77286` tại epoch 65; run dừng ở epoch 90. Chỉ số này không thay thế kiểm tra pipeline E2E.
- Báo cáo staging: `outputs/keyboard-training/part_b_prep_20261204/combined_abc_yolo_package/colab_runs/combined_ab_weights_20261206_153950/offline_staging_profile_val_b_20261206/report.md`.
- So sánh ngưỡng và ảnh rà: `outputs/keyboard-training/part_b_prep_20261204/combined_abc_yolo_package/colab_runs/combined_ab_weights_20261206_153950/offline_staging_threshold_sweep_val_b_20261206/`.
