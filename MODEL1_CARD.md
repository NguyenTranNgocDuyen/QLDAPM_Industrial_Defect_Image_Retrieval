# Model card - Model 1: định vị bốn góc và nắn phối cảnh bàn phím

**Trạng thái cập nhật 2026-12-06:** checkpoint A+B+C `run_800` đã được promote làm runtime default theo quyết định của chủ dự án; profile `ab_run800_staging`, `imgsz=640`, OpenCV fallback tắt. Staging `val_b + dev_c` có 27 ảnh / 22 group, nhưng đây không phải đánh giá độc lập mù. Checkpoint hiện không được lưu trong Git do quy tắc ignore `*.pt`; môi trường chạy phải được cấp artifact đúng SHA-256 ghi ở mục 12.

Các mục 1–9 bên dưới là snapshot nghiên cứu ngày 2026-11-30 và các cập nhật trước promote. Chúng giữ lại lịch sử ứng viên/đánh giá cũ; khi thông tin khác với mục 12, dùng mục 12 làm trạng thái runtime hiện tại. Holdout một lần trong mục 11 đánh giá candidate A+B trước đó, đã thất bại và đã tiêu thụ; không phải kết quả của checkpoint A+B+C.

## 1. Mục tiêu và phạm vi
Nhận một ảnh có **đúng một bàn phím vật lý** nhìn đủ rõ, trả bốn góc ngoài của cụm phím (thứ tự TL → TR → BR → BL, tọa độ ảnh gốc) rồi nắn bằng homography. Nếu không đủ bằng chứng, trả `insufficient_evidence` và không nắn. Ảnh có nhiều bàn phím vật lý là ngoài phạm vi và phải abstain, kể cả khi một bàn phím có vẻ nổi bật; API hiện không có thao tác để người dùng chọn mục tiêu. Bàn phím bị che/cắt khiến góc không xác định cũng phải abstain. Nếu sau này cần hỗ trợ ảnh multi, phải bổ sung cách chọn mục tiêu tường minh và đánh giá riêng. Nhiều candidate model trong một ảnh không tự nó chứng minh có nhiều bàn phím vật lý: có thể là một bàn phím bị tách thành các mask rời; nếu không hợp nhất/định danh chắc chắn thì abstain. Không gồm: phát hiện phím, gom hàng, phát hiện lỗi, retrieval.

**Quyết định phạm vi ngày 2026-12-06:** single-keyboard-only. Quyết định này thống nhất với nhãn multi `out_of_scope` của Part B; chưa thay đổi runtime hay checkpoint.

**Định nghĩa vận hành tạm thời (2026-12-06):** ảnh chỉ đủ điều kiện xử lý khi có đúng một bàn phím, cả bốn góc ngoài của cụm phím đều nằm trong khung và có thể xác định trực tiếp từ ảnh; không nội suy góc bị che hoặc bị cắt. Đặt mức diện tích chiếu tối thiểu là 3% diện tích ảnh cho phạm vi hiện tại; dưới mức này abstain và ghi riêng là từ chối theo phạm vi/kích thước (s21 là ví dụ), không gọi là lỗi detector. Candidate phụ chưa giải quyết được là tình huống mơ hồ và phải abstain; s7 là từ chối có chủ đích, có chi phí recall. Chưa đặt tỷ lệ che khuất tối đa theo phần trăm: nếu che khuất làm một góc không còn quan sát trực tiếp hoặc không thể xác định duy nhất đường bao ngoài thì abstain. Đây là quy tắc đánh giá thủ công, chưa phải guard runtime.

**Chuẩn hình học đánh giá tạm thời:** quad được tính là đạt benchmark khi IoU với GT ≥ 0.85 và corner error chuẩn hóa ≤ 0.03 (chuẩn nghiêm hơn mốc IoU 0.70 của dev Model 1 cũ). Đây là chuẩn so sánh offline, chưa được chứng minh là sai số cho phép của bước phát hiện phím sau warp: pipeline hiện có chỉ là contour heuristic, không có key GT/đánh giá downstream đủ tin cậy. Không dùng mask–quad IoU làm ngưỡng chấp nhận; phân tích 78 dự đoán trên 7 ảnh val_b cho thấy đây là tín hiệu chẩn đoán mạnh nhưng vẫn có ngoại lệ nghiêm trọng. Runtime A1 và ngưỡng production không đổi.

## 2. Kiến trúc và cấu hình
- Localizer dự kiến: YOLO11n-seg (mask → bao lồi → xấp xỉ 4 điểm → kiểm tra diện tích, góc). Confidence mặc định trong code = 0.35, imgsz = 640.
- OpenCV fallback: `make_localizer()` hiện truyền localizer OpenCV làm fallback khi YOLO weights được nạp. False-warp chưa đo; không đổi mặc định worker trong lượt này. Chính sách bật/tắt fallback cho đánh giá chưa được xác minh.
- Candidate best: `image-processing/keyboard_vision/weights/keyboard_quad_seg_yolo11n_v2_best_candidate.pt`, SHA-256 `79eb7392af0af718bfeb8fff72ccfba06a23d0c7f16ab01548492629168b28be`; epoch tốt nhất 49/100 đã chạy; val mask mAP50-95 = 0.6757 trên 5 ảnh lịch sử (chỉ số giám sát lạc quan).
- Candidate last: `image-processing/keyboard_vision/weights/keyboard_quad_seg_yolo11n_v2_last_candidate.pt`, SHA-256 `65b0b58a770769cce206a42b538081d0d179525be5354c6f78a73f52e434ae56`; checkpoint epoch 100. Run r4 dừng ở 100/150; không chọn final theo val 5 ảnh.
- Cấu hình GPU thực tế: seed 0, imgsz 640, batch/nbs 8, AdamW, lr0 0.0003, lrf 0.1, patience 50, close_mosaic 10; Ultralytics 8.4.220, Torch 2.14.1+cu130, Tesla T4. Dataset r4 SHA-256 `e57e133238290c97d60a7e627bf96a329547da0afa6cf16270a43f5ec33bd050`.

## 3. Dữ liệu
| Tập | Ảnh | Group | Nguồn | Ghi chú |
| --- | ---: | ---: | --- | --- |
| Train tự chụp lịch sử | 30 | 9 | Phase 3 train | GT lịch sử; reviewer/thời điểm không có trong manifest gốc |
| Train external | 47 | 47 | Roboflow/web | Reviewer `thuy`; overlay xác nhận 2026-11-29 15:50:44 +07:00; train-only, quyền sử dụng chưa xác minh |
| Val lịch sử | 5 | 3 | Phase 3 val | Đã từng dùng chọn checkpoint; chỉ là val giám sát phụ, lạc quan, không độc lập |
| Dev tự chụp độc lập | 0 | 0 | tự chụp mới | **Chưa có dev độc lập** |
| Negative dev | 0 | 0 | tự chụp | Chưa có ảnh negative được review |

Dataset GPU có 77 ảnh train / 56 group và 5 ảnh val lịch sử / 3 group. 47 ảnh external được gom group theo stem trước `.rf.`; mỗi stem một ảnh. Không có split test trong dataset. Trong queue 60 ảnh, 11 ảnh không có dòng nhãn đã lưu; 2 ảnh bị loại khỏi tập nhãn sau cờ QC. Hash của 47 ảnh dùng cho train không trùng các hash test Phase 3 hoặc danh sách retired.

- Test Phase 3 cũ đã bị tiêu thụ, **không dùng**. Test cuối Phase 5: **chưa mở**.
- Quy ước nhãn: đường bao ngoài toàn bộ cụm phím, gồm hàng chức năng và numpad nếu có; loại màn hình, palm rest, touchpad, bản lề và vỏ máy. Góc khuất/ngoài khung hoặc không đủ rõ → bỏ, không đoán.
- Reviewer external: `thuy` (47 ảnh); xác nhận overlay theo batch lúc 2026-11-29 15:50:44 +07:00. Reviewer/thời điểm của 30 nhãn Phase 3 không có trong manifest gốc. Kiểm tra nhiễu nhãn với reviewer thứ hai: **chưa thực hiện**.

## 4. Kết quả trên dev (theo group)
Ngưỡng kỹ thuật tham khảo: sai số góc chuẩn hóa ≤ 0.03 và IoU ≥ 0.70 (chưa phải SLO).

### Kết quả ảnh-level và tổng hợp theo group cảnh

Đã chạy direct YOLO trên cùng 28 ảnh positive có GT và 30 ảnh negative; fallback tắt trong so sánh. Ba ảnh positive bị bỏ qua khi gán nhãn. Hash ảnh không trùng train/val GPU đã biết hoặc danh sách retired. Thuy xác nhận positive lấy từ Pinterest, thu thập một phiên 2026-11-29, phần lớn Dell; URL, ngày ảnh gốc và giấy phép được bỏ qua theo yêu cầu. Thuy xác nhận tự chụp cả 30 ảnh âm ngày 2026-11-29; Codex không thấy bàn phím trong toàn khung. Có 24 group cảnh positive và 29 group cảnh negative; đây không phải nhóm độc lập theo nguồn/phiên chụp gốc.

| Candidate | Positive detect | Positive usable* | Mean corner error (detected) | Median corner error | Mean IoU (detected) | Negative FP theo nhãn thư mục |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| best (epoch 49) | 23/28 (82.1%) | 16/28 (57.1%) | 0.0866 | 0.0089 | 0.7357 | 21/30 (70.0%) |
| last (epoch 100) | 20/28 (71.4%) | 15/28 (53.6%) | 0.0453 | 0.0097 | 0.7687 | 4/30 (13.3%) |

`*` Usable dùng ngưỡng tham khảo error ≤ 0.03 và IoU ≥ 0.70; đây không phải tiêu chí go/no-go sản phẩm. Negative FP là detector phát hiện trên ảnh được đặt trong thư mục negative, chưa phải kết luận group-level. Kết quả cho thấy trade-off giữa coverage dương và false positive âm; chưa chọn candidate final. Chi tiết, per-image CSV, hash đầu vào và môi trường: `outputs/keyboard-training/handoff_model1/dev_eval/candidate_comparison/` và `dev_evaluation_report.md`.

| Chỉ số (macro theo group cảnh) | best | last | Khoảng tin cậy 95% |
| --- | ---: | ---: | --- |
| Tỷ lệ phát hiện quad | 84.4% | 75.0% | chưa tính |
| Warp dùng được | 58.3% | 54.2% | chưa tính |
| Sai số góc trung bình (trên detection) | 0.0887 | 0.0470 | chưa tính |
| IoU trung bình (trên detection) | 0.7327 | 0.7637 | chưa tính |
| False warp (ảnh dương) | chưa tính | chưa tính | chưa tính |
| Group negative có false positive | 20/29 (69.0%) | 4/29 (13.8%) | chưa tính |
| Abstain/không detect | 15.6% | 25.0% | chưa tính |
| Độ trễ ấm p95 (CPU i5-13420H) | chưa tính | chưa tính | n = chưa tính |

Các group này được tạo theo cảnh thị giác, không xác minh độc lập theo phiên chụp gốc. Đây là macro theo group cảnh để mô tả kết quả với cách gom nhóm hiện tại. Tất cả 58 hash ảnh khớp với lần inference gốc; model không được chạy lại khi tổng hợp. Confidence sweep và CI false-positive xem `dev_evaluation_report.md` cùng `DECISION_RECORD_2026-11-30.md`.

## 5. Giới hạn đã biết (giữ nguyên, không xóa)
- Đã có macro theo group cảnh, nhưng chưa xác minh nhóm độc lập theo phiên chụp gốc; chưa chứng minh tổng quát hóa và chưa có test cuối.
- Dữ liệu gồm 30 ảnh tự chụp lịch sử và 47 ảnh external train-only; phân bố thiết bị/cảnh cho đánh giá độc lập chưa được xác lập.
- Bàn phím nghiêng mạnh (khoảng ≥ 45°) có thể bị abstain; phép so sánh ảnh-level mới là sơ bộ, chưa có số group độc lập.
- Chỉ một bàn phím vật lý mỗi ảnh; mọi ảnh multi out-of-scope cho đến khi có đầu vào chọn mục tiêu tường minh. Candidate phân mảnh của cùng một bàn phím không được coi nhầm là nhiều bàn phím; nếu không phân giải được thì abstain. Bàn phím bị che/cắt đáng kể hoặc không rõ góc thì loại.
- Ảnh external có giấy phép chưa xác minh, chỉ dùng nội bộ để huấn luyện, không đánh giá/công bố.
- Val 5 ảnh Phase 3 đã được dùng trong các lần chọn checkpoint trước; mọi metric val mới sẽ lạc quan và không thay thế dev độc lập.

## 6. Tích hợp và kiểm tra
- Checkpoint production mặc định không đổi. Candidate `last` chỉ dùng làm staging bằng `KEYBOARD_QUAD_WEIGHTS`.
- Staging có thể tắt OpenCV fallback bằng `KEYBOARD_QUAD_OPENCV_FALLBACK=0`; biến không đặt vẫn giữ default fallback cũ. Smoke worker mới: `/health`=`yolo_seg_without_opencv_fallback`; positive `/analyze` HTTP 200, source `yolo_seg`, status `completed`; negative HTTP 200, source `yolo_seg`, status `insufficient_evidence`. Worker đã dừng sau smoke.
- So sánh fallback trên 30 negative: FP YOLO-only 4/30 tại conf .35 và 1/30 tại .50; fallback bật tạo FP 27/30 ở cả hai mức. Fallback cần giữ tắt trong staging.
- Confidence sweep last: .35/.50/.60/.70. Không cấu hình nào đạt đồng thời mục tiêu usable ≥60%, positive unusable ≤10%, negative group FP ≤10%; chưa chọn confidence vận hành. Chi tiết trong decision record và report.
- Các smoke trước đó với fallback mặc định bật lưu tại `outputs/keyboard-training/handoff_model1/gpu_results/worker_smoke/`; chúng không xác nhận đường staging mới.

## 7. Việc còn lại
- Nâng positive usable/giảm positive geometry failures: confidence sweep hiện không có điểm đạt mục tiêu.
- Thu bộ test Phase 5 mới theo capture groups độc lập, khóa dữ liệu và nhãn trước khi mở đúng một lần.
- Sau test độc lập mới quyết định có promote staging candidate `last` và đổi production default hay không. Chưa có quyết định cuối.

## 8. Cập nhật fine-tune candidate (2026-11-30)
- Hai fine-tune hoàn tất từ `last` đều bị loại: trial 1 (freeze=10, 20 epoch, lr0=3e-5) và trial 3 (unfrozen, 5 epoch, lr0=1e-5) đều detect 0/28 positive ở các confidence đã quét. Trial 2 dừng khoảng epoch 6/20 vì thời gian CPU, không tạo candidate được đánh giá.
- Dev gate chưa đạt; không có candidate hoặc confidence vận hành được chọn. Checkpoint production mặc định và dữ liệu test cuối không bị thay đổi/đụng tới. Báo cáo: `outputs/keyboard-training/handoff_model1/candidate_improvement/candidate_improvement_report.md`.

## 9. Chẩn đoán fine-tune (2026-11-30)
- 77/77 train labels đạt schema/parser check. Đã xác minh fine-tune chạy Ultralytics 8.4.158 với checkpoint nguồn 8.4.220, chỉ transfer 513/561 tensor; script cũng vô tình dùng `nbs=64` thay vì 8. Chưa có đối chứng để kết luận mức ảnh hưởng riêng của từng sai khác.
- Chưa sửa nhãn, chưa train lại, chưa chọn candidate. Báo cáo chẩn đoán: `outputs/keyboard-training/handoff_model1/candidate_improvement/fine_tune_diagnosis.md`.

## 10. A+B staging profile (2026-12-06; diagnostic only)
- Added opt-in worker profile `KEYBOARD_QUAD_PROFILE=ab_run800_staging` for `run_800/weights/best.pt`, with inference `imgsz=640`, explicit weight path, and OpenCV fallback disabled. The default profile, `DEFAULT_WEIGHTS`, and production fallback behavior are unchanged.
- The profile uses method C line fitting, clipping, interior blur, minAreaRect area ratio, mask–quad IoU, and a secondary-candidate scope diagnostic. Its staging angle/aspect guard is `[35°,145°]` and aspect `≤6.0`. These thresholds were explored on `val_b` and are **not approved production thresholds**.
- Replay on `val_b` produced 3/8 single E2E passes, 0 accepted wrong warps, 5 abstentions, 5/7 multi scope rejections with no multi warp accepted, and 0/6 negative false accepts. s5 now passes the strict geometry benchmark. Latest CPU localizer p95 was 0.58 s on the current machine.
- Report and artifacts: `outputs/keyboard-training/part_b_prep_20261204/combined_ab_yolo_package/MODEL1_AB_STAGING_REPORT_20261206_VI.md`. This is staging evidence on a repeatedly inspected 21-image/17-group split, not independent validation or a production promotion decision.

## 11. One-time holdout sanity check (2026-12-06; failed, no promotion)
- The locked A+B candidate was run exactly once on `holdout_b` (9 images / 9 heuristic visual-similarity groups): `run_800/best.pt`, SHA-256 `6f842865769221b732a08b9ff6116c22c0eea71b657d3367dfa4bca4fd761ed8`, trained at `imgsz=800`, inferred at `imgsz=640`.
- Results against the pre-locked criteria: only 1/4 single images returned a usable warp (gate `>=3/4`); one returned warp (`s3`) failed the IoU gate and visibly cropped the keyboard boundary. `s17` abstained on angle guard despite raw candidate IoU 0.914 / corner error 0.0085; `s9` abstained at the global quality gate. Multi leaks 0/2 and negative false positives 0/3.
- Decision: **failed; do not promote**. The production `DEFAULT_WEIGHTS`, runtime post-processing, and OpenCV fallback defaults remain unchanged. The one-time holdout is consumed and must not be rerun or tuned against.
- This 9-image Pinterest-derived check is only a small internal sanity check; it does not establish real-world generalization. Full per-image evidence and overlays: `outputs/model1_holdout_b_lock_20261206/HOLDOUT_B_RESULT_VI.md`.
- No unused approved dev group is currently documented; the next three-factor ablation requires one new, self-captured dev group (not train). Minimal capture/label/ablation protocol: `outputs/model1_holdout_b_lock_20261206/MODEL1_NEXT_DEV_ONE_GROUP_PROTOCOL_VI.md`.

## 12. Production promotion by explicit user decision (2026-12-06)
- The user explicitly superseded the earlier “do not promote” decision and requested promotion of the combined A+B+Batch C `run_800` checkpoint. Runtime now defaults to `ab_run800_staging`, inference `imgsz=640`, and `image-processing/keyboard_vision/weights/model1_keyboard_rectification.pt` (YOLO11n-seg quad localizer feeding OpenCV perspective correction; see `docs/MODEL1_PROMOTION_20261206_VI.md`).
- SHA-256: `b060c00d7f3832eb1335ac035de6f35ef98f520f097be08663a5b2c17149c2d9`. OpenCV fallback is disabled for this profile; missing weights or failed guards return insufficient evidence.
- On the repeatedly used 27-image candidate validation (`val_b + dev_c`): 6/10 single passes, 0 wrong single accepts, 8/9 multi scope rejects with 0 multi false accepts, and 0/8 negative false positives. Part A `train` retention is in-sample only: 74/80 single passes, 1 wrong accept, 0/8 negative false positives.
- The one-time `holdout_b` result in section 11 applies to the prior A+B checkpoint, not this A+B+C checkpoint. It failed its gate and is consumed. No independent blind evaluation of the promoted A+B+C checkpoint is available; do not describe it as passing holdout.
- Runtime promotion report: `docs/MODEL1_PROMOTION_20261206_VI.md`.
