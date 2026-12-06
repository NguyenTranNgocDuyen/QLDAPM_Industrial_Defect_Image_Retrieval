# Checklist thu thập Batch C cho Model 1

## Mục tiêu và cách chia

- [ ] Chốt quy tắc GT trước khi chụp/gán nhãn: polygon single ôm mép ngoài cụm phím vật lý, không gồm TrackPoint, nút chuột, touchpad hoặc palmrest.
- [ ] Chỉ xếp `multiple_keyboards_out_of_scope` khi có ít nhất hai bàn phím vật lý. Bàn phím in trên giấy hoặc hiển thị trên màn hình là hard negative, không gán polygon cho hình ảnh đó.
- [ ] Quy ước manifest: hard negative thuần dùng `scene_class=negative_no_keyboard` (hoặc `hard_negative_no_physical_keyboard`), `keyboard_instance_count=0`, `instance_label_path` rỗng. Cảnh có một bàn phím vật lý và vật gây nhiễu dùng `single_keyboard_in_scope`, đếm/nhãn đúng bàn phím vật lý.
- [ ] Dùng `group_id` toàn cục, mô tả thiết bị và bối cảnh; không dùng ID chung chung. Cùng thiết bị/cảnh/phiên chụp chỉ thuộc một split.
- [ ] Gán `target_split` trước khi gán nhãn. Batch C phát triển chỉ dùng `train_c` hoặc `dev_c`; không đưa ảnh Final Test vào manifest này.
- [ ] Tách nhóm final test mới thành intake/manifest riêng, giữ kín ảnh, nhãn, preview và kết quả trước khi cấu hình Model 1 được khóa.
- [ ] Ghi nguồn ảnh và quyền sử dụng cho từng ảnh; không đưa dữ liệu chưa rõ quyền vào tập dùng để huấn luyện/phát hành.

## Batch C: Train + Dev mới

Mục tiêu dự kiến: 30–45 nhóm thiết bị/bối cảnh độc lập, khoảng 70–120 ảnh. Các nhóm dưới đây là các lát cắt có thể giao nhau; một group có thể bổ sung cho nhiều lát cắt nhưng không được nhân đôi khi đếm tổng.

- [ ] **TrackPoint/nút chuột dưới Space:** 10–15 nhóm, 2–3 góc mỗi nhóm. Bao gồm mép dưới cụm phím và palmrest trong ảnh để kiểm tra ranh giới nhãn.
- [ ] **Khung rộng, bàn phím nhỏ, numpad và góc xiên:** 10–15 nhóm; có ảnh bàn phím chiếm khoảng 2–8% diện tích ảnh và ảnh góc xiên vừa phải.
- [ ] **Hard negative:** 10–15 nhóm/cảnh, gồm cả cảnh có bàn phím vật lý cùng poster/màn hình gây nhiễu và cảnh chỉ có hình bàn phím in/hiển thị. Không gán nhãn cho bàn phím ảo/in.
- [ ] **Cặp blur single:** 10–15 cặp trên cùng một bàn phím/cảnh: một ảnh rõ và một ảnh mờ thật nhẹ. Cặp ảnh cùng `group_id`, có `blur_pair_id` chung và không bị tách giữa train/dev.
- [ ] Nếu tái sử dụng 10 ảnh từ `model1_dev_ablation_20261206`, ghi nguồn rõ và đánh giá chúng là dữ liệu đã được xem; không xem chúng như dev độc lập mới. Đặt chúng ở train hoặc trong nhóm phân tích phụ.
- [ ] Cân nhắc có dev mới từ các group chưa từng xuất hiện; mục tiêu tối thiểu 8–12 group dev, gồm single, hard negative và ảnh rộng/góc xiên. Giữ nguyên group split sau khi gán.

## Final Test mới (`final_test_v3`), thu riêng

Mục tiêu dự kiến: 25–35 ảnh thuộc khoảng 20–25 group hoàn toàn mới so với Part A, Part B, DEV v2, phase5, holdout_b, các ảnh ablation đã xem và Batch C.

- [ ] 12–16 single: TrackPoint/nút dưới Space, numpad, góc chéo và khung rộng/nền ít chi tiết.
- [ ] 6–8 multi: ít nhất hai bàn phím vật lý, đặt cạnh nhau hoặc chồng lấp một phần.
- [ ] 6–10 negative/hard negative: bàn trống, laptop gập/chỉ màn hình, poster hoặc màn hình có hình bàn phím.
- [ ] Ghi danh sách group và SHA-256 trong hồ sơ khóa; không tạo preview/contact sheet, không xem nhãn/ảnh trong quá trình chọn model hay ngưỡng.

## Cổng nghiệm thu Model 1 đã đề xuất

- [ ] Multi: 0 warp.
- [ ] Negative và hard negative: 0 warp.
- [ ] Single: đạt tỷ lệ usable đã chốt trước khi mở final test (mốc đề xuất ≥80%).
- [ ] Mỗi single usable không cắt phím ở cả bốn cạnh, corner error ≤0.03 đường chéo GT và quad IoU ≥0.85.
- [ ] Chốt SHA-256 checkpoint, `imgsz`, profile và toàn bộ guard trước đúng một lượt đánh giá final test.

## Quy trình cho mỗi ảnh

- [ ] Gán `group_id`, `target_split`, `scene_class`, `source`, `capture_session` và quyền sử dụng.
- [ ] Tính SHA-256 sau khi nhận ảnh; rà trùng nội bộ và với các split đã khóa trước khi gán nhãn.
- [ ] Ghi đủ SHA-256 ảnh và nhãn cho mọi hàng ready; với nhãn rỗng, ghi SHA-256 của tệp rỗng.
- [ ] Gán nhãn theo quy tắc GT; ảnh negative để nhãn rỗng, ảnh unclear không giả làm negative.
- [ ] Ghi số polygon, đường dẫn nhãn và SHA-256 nhãn; rà overlay thủ công.
- [ ] Với cặp blur, điền cùng `blur_pair_id`; lưu điều kiện chụp tương đương và không thay đổi group/split giữa hai ảnh.
- [ ] Mỗi `blur_pair_id` có đúng hai ảnh single, chung `group_id` và chung split.
- [ ] Chỉ chuyển trạng thái sang ready sau khi xác nhận ảnh, nhãn, group, split, hash và quyền sử dụng.

## Chạy validator trước khi đóng gói

Truyền manifest Part B, Part A, DEV v2 và các manifest final test đã khóa làm nguồn đối chiếu. Với Part A, validator intake có thể đọc toàn manifest để chặn tái sử dụng group/hash; packager tự lọc riêng các hàng Part A `dev`/`test` khi bảo vệ SHA.

```powershell
python outputs/keyboard-training/part_b_prep_20261204/part_b_data_inbox/validate_batch_c_manifest.py `
  --manifest outputs/keyboard-training/part_b_prep_20261204/part_b_data_inbox/batch_c_manifest.csv `
  --inbox outputs/keyboard-training/part_b_prep_20261204/part_b_data_inbox `
  --reference-manifest outputs/keyboard-training/part_b_prep_20261204/part_b_data_inbox/part_b_manifest_candidate_batch2.csv `
  --reference-manifest datasets/keyboard/model1_group_split_20261201/manifest.csv `
  --reference-manifest datasets/keyboard/dev_v2_capture_20261203/dev_v2_manifest.csv `
  --reference-manifest datasets/keyboard/phase5_final_test/manifests/positive_manifest.csv `
  --reference-manifest datasets/keyboard/phase5_final_test/manifests/negative_manifest.csv
```
