# Checklist chụp ảnh và gán nhãn tứ giác Model 1

## Mục tiêu tập dữ liệu

- Mục tiêu: 8 nhóm cảnh độc lập, mỗi nhóm 5–6 ảnh (40–48 ảnh tổng cộng).
- Tối thiểu chấp nhận để bắt đầu xem xét: 5 nhóm và 40 ảnh. 8 nhóm được khuyến nghị để có lựa chọn chia nhóm tốt hơn.
- Một `group_id` đại diện cho một cảnh chụp độc lập. Giữ nguyên nhóm cho cùng bàn phím, nền và buổi chụp; đổi `group_id` khi đổi cảnh.
- Mỗi nhóm cần đa dạng góc chụp, khoảng cách, nền và ánh sáng; ưu tiên đổi cả loại/bố trí bàn phím giữa các nhóm.

## Khi chụp

- [ ] Giữ ảnh gốc sạch, không vẽ khung/chữ, không crop hay ghi đè lên ảnh gốc.
- [ ] Ghi `group_id` ngay lúc chụp trong manifest/provenance, không suy ra nhóm sau khi chia dữ liệu.
- [ ] Chụp đủ cụm phím, gồm hàng chức năng và numpad nếu có.
- [ ] Thay đổi góc nhìn, khoảng cách, nền và ánh sáng; tránh 5 ảnh burst gần giống nhau.
- [ ] Loại ngay ảnh mờ/rung, góc bị che hoặc không nhìn thấy đủ cả bốn góc.

## Khi gán nhãn

- [ ] Theo quy ước duy nhất trong [MODEL1_KEYBOARD_RECTIFICATION.md](MODEL1_KEYBOARD_RECTIFICATION.md#quy-ước-góc): viền ngoài của cụm phím, TL → TR → BR → BL.
- [ ] Không gồm màn hình, palm rest, touchpad, bản lề hoặc viền thân laptop.
- [ ] Không đoán góc khuất. Loại ảnh nếu thiếu bằng chứng cho đủ bốn góc.
- [ ] Với nhiều bàn phím, xác định rõ một đối tượng mục tiêu; ghi `multi` và loại ảnh nếu mục tiêu mơ hồ.
- [ ] Dùng `label_quad.py --group-id <id>` và đảm bảo cùng `group_id` được ghi trong provenance.
- [ ] Chạy `check_quad_labels.py` và xem toàn bộ overlay trên bản sao ảnh sạch trước khi dùng nhãn.
- [ ] Kiểm tra tên ảnh trùng, file ảnh/nhãn thiếu, `group_id` trống và số ảnh từng nhóm.

## Trước khi chia/train

- [ ] Chia theo nguyên `group_id`; không để một nhóm xuất hiện trong nhiều split.
- [ ] Dùng nhóm tự chụp cho val/test. Không xem synthetic hoặc ảnh có overlay làm đánh giá ảnh thật.
- [ ] Cần ít nhất 2 nhóm đủ điều kiện để tạo val và test tách biệt; với một nhóm, pipeline phải dừng và báo rõ.
- [ ] Chưa train cho đến khi có ít nhất 40 ảnh sạch thuộc ít nhất 5 nhóm đã được xem xét.
