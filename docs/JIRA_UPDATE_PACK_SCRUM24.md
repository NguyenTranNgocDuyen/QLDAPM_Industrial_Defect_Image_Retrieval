# Jira update pack — SCRUM-24 Model 1

Prepared: 2026-12-07

Branch: `thuy-model1-rectification`

Latest pushed commit: `aa2c8ad`

Pull request: [#3 — feat: add keyboard Model 1 rectification integration](https://github.com/NguyenTranNgocDuyen/QLDAPM_Industrial_Defect_Image_Retrieval/pull/3)
PR state: open, base `main`, mergeability is pending GitHub recalculation after the latest push. The project owner asked to leave it unmerged for now.

## Shared verification evidence

- Quad labeling/dataset tests: 10 passed (`image-processing/tests/test_label_quad.py`, `test_make_quad_dataset.py`).
- Dataset conversion/evaluation utility tests: 7 passed (`scripts/test_apply_exclude_list.py`, `test_eval_bbox_vs_quad.py`).
- Worker/API smoke on an owner-provided dev sample: `/health` reported `yolo_seg_ab_run800_staging_imgsz640_without_opencv_fallback`; `/analyze` returned HTTP 200, localization `detected`, and API status `completed`. Source, annotated, localization-debug, and rectified assets each returned HTTP 200.
- Runtime checkpoint SHA-256: `b060c00d7f3832eb1335ac035de6f35ef98f520f097be08663a5b2c17149c2d9`. The `.pt` file remains excluded from Git by repository policy and must be provisioned separately in a deployed environment.
- No dataset photos or generated `outputs/` artifacts were committed.

## SCRUM-25 — Chuẩn bị dataset bàn phím (VOC → YOLO)

**Suggested status:** Done, after confirming the existing output set is available to the team.

**Comment to paste:**

> Đã bổ sung công cụ chuyển VOC sang YOLO, danh sách quyết định loại ảnh/trùng, hướng dẫn tái tạo và cập nhật dataset card. Dataset sau xử lý được ghi nhận là 644 train / 198 valid / 100 test2 ảnh; các split Roboflow chỉ phục vụ giám sát huấn luyện, không dùng làm đánh giá cuối do giới hạn provenance/overlap. Kiểm tra công cụ liên quan đạt 7/7 tests. Script, tài liệu và CSV quyết định đã push trong commit `aa2c8ad`; ảnh và outputs không đưa vào Git.

## SCRUM-30 — Baseline định vị tứ giác và nắn phối cảnh

**Suggested status:** Done for the implemented baseline and staging evaluation; retain the evaluation caveat below.

**Comment to paste:**

> Đã tích hợp YOLO-seg localizer, kiểm tra phạm vi/guard và nắn phối cảnh OpenCV vào worker. Runtime dùng profile `ab_run800_staging`, `imgsz=640`, fallback OpenCV tắt. Staging `val_b + dev_c` (27 ảnh / 22 group): 6/10 ảnh single đạt, 0 warp sai được chấp nhận, 8/9 trường hợp multi bị từ chối đúng phạm vi, 0/8 negative false positive. Đây là tập staging đã dùng trong phát triển, không phải đánh giá độc lập mù. Chi tiết tại `docs/MODEL1_PROMOTION_20261206_VI.md`.

## SCRUM-31 — Công cụ và quy ước gán nhãn bốn góc

**Suggested status:** Done for the labeling workflow/tooling deliverable.

**Comment to paste:**

> Đã bổ sung hướng dẫn chụp và gán nhãn TL → TR → BR → BL, CLI gán nhãn, công cụ kiểm tra nhãn, tạo dataset và kiểm tra chia nhóm. Có manifest/counts được ghi nhận trong model card và các intake local. Bộ ảnh capture không được commit; kiểm tra công cụ gán nhãn/tạo dataset đạt 10/10 tests. Mã và hướng dẫn đã push trong commit `aa2c8ad`.

## SCRUM-32 — Đánh giá baseline trên ảnh tự chụp

**Suggested status:** Done under the staging/dev acceptance criterion approved by the project owner. Do not describe this as an independent blind evaluation.

**Comment to paste:**

> Theo tiêu chí staging/dev đã thống nhất, đã đánh giá checkpoint A+B+C trên `val_b + dev_c`: 27 ảnh / 22 group; 6/10 ảnh single đạt, 0 wrong single warp được chấp nhận, 8/9 trường hợp multi bị từ chối và 0/8 negative false positive. Tập này đã được dùng trong quá trình phát triển nên không chứng minh tổng quát hóa độc lập. Holdout một lần trước đó thuộc candidate A+B, thất bại và đã tiêu thụ; không áp dụng kết quả đó cho checkpoint A+B+C. Báo cáo: `docs/MODEL1_PROMOTION_20261206_VI.md`.

## SCRUM-33 — Tích hợp kết quả nắn vào keyboard worker/API

**Suggested status:** Done for the worker/API integration and sample E2E smoke.

**Comment to paste:**

> Đã xác minh worker/API trên ảnh mẫu với checkpoint được promote: `/health` báo đúng profile YOLO-seg; `/analyze` trả HTTP 200, localization `detected`, response `completed`; các asset source, annotated, localization-debug và rectified tải được với HTTP 200. Đây là smoke tích hợp trên ảnh mẫu, không thay thế đánh giá độc lập. Checkpoint `.pt` bị loại khỏi Git theo quy ước repo và cần được cấp riêng khi triển khai.

## SCRUM-24 — Epic

**Suggested status:** Keep In Progress until PR #3 is merged into `main`, then transition to Done if the team accepts the above child-task scope.

PR #3 is open and remains intentionally unmerged at the project owner's request. Recheck its mergeability after GitHub processes the latest push.
