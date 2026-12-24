# Kiểm tra ngoại quan khi tiếp nhận thiết bị

## Luồng tại quầy

1. Nhân viên mở **Tiếp nhận thiết bị** bằng tài khoản của mình, chọn loại thiết bị, nhập tên thiết bị và vấn đề khách báo.
2. Nhân viên chụp hoặc tải hai mặt điện thoại trong cùng phiên hoặc một ảnh toàn bộ bàn phím. Hệ thống lưu ảnh gốc và kết quả phân tích sơ bộ. Nếu dịch vụ AI gián đoạn, hệ thống vẫn lưu ảnh và hiển thị tình trạng phân tích.
3. Nhân viên mở từng kết quả cần xem, kiểm tra thiết bị thật, chọn kết luận ngoại quan và có thể nhập ghi chú. Bấm **Lưu phiếu tiếp nhận** để chốt ảnh, kết quả AI, kết luận, người xác nhận và thời điểm trong cùng một hồ sơ.
4. Chủ xem số lượng và chi tiết phiếu, quản lý thành viên, gửi thông báo trong ứng dụng cho nhân viên đang hoạt động. Nhân viên trong cùng cửa hàng có thể tra phiếu đã lưu để bàn giao thiết bị.

Phiếu đã xác nhận giữ nguyên tình trạng tại thời điểm tiếp nhận. Cửa hàng truy xuất bằng mã phiếu, tên thiết bị hoặc người tiếp nhận. Vấn đề khách báo và kết luận ngoại quan có trường riêng. Kiểm tra chức năng, báo giá và giao sửa nằm ngoài phạm vi triển khai này.

## Phân công xử lý phiếu

Phiếu mới ở trạng thái **Đang xử lý**, do nhân viên tiếp nhận phụ trách. Nhân viên mở **Phiếu tiếp nhận → Công việc của tôi** để hoàn thành trực tiếp hoặc trả lại công việc kèm lý do. Chủ cửa hàng mở bộ lọc **Chưa giao**, xem lý do trong chi tiết phiếu và chọn **Giao việc** cho một nhân viên đang hoạt động. Nhân viên mới nhận được thông báo và thấy phiếu trong danh sách của mình. Chi tiết phiếu lưu người tiếp nhận ban đầu và lịch sử các lần trả lại, giao lại, hoàn thành.

## Triển khai

| Bước | Thay đổi | Nghiệm thu |
| --- | --- | --- |
| 1 | Thêm phiếu và ảnh tiếp nhận trong Inspection. Tận dụng hai API phân tích và lưu ảnh gốc tại Inspection. | Ảnh chụp trước khi tạo phiếu, thuộc đúng người và cửa hàng. Điện thoại đủ hai mặt cùng phiên. Một ảnh chỉ thuộc một phiếu. Gửi lại yêu cầu lưu trả về cùng phiếu. |
| 2 | Đưa tiếp nhận thành thao tác chính trong Flutter. Hiển thị ảnh, kết quả AI và xác nhận trong chi tiết phiếu. | Một tài khoản nhân viên tự hoàn tất quy trình cho cả hai loại thiết bị. Có thể xác nhận thủ công khi AI gián đoạn. |
| 3 | Chủ xem tình hình tiếp nhận và gửi thông báo cho nhân viên qua hộp thông báo hiện tại. | Chủ xem phiếu và người tiếp nhận. Người nhận thấy thông báo, có thể đánh dấu đã đọc. Thu hồi thành viên chặn truy cập phiếu và ảnh. |
| 4 | Kiểm tra quyền, ảnh, thao tác lặp và luồng Flutter. | Tài khoản cửa hàng khác không thể xem hoặc gắn ảnh. Dữ liệu công việc và lịch sử cũ còn truy cập qua luồng cũ. |

## API

- `POST /api/detections` và `POST /api/keyboard-inspections` nhận trường multipart `intake=true` khi chụp cho phiếu.
- `POST /api/receipts` chốt phiếu. `GET /api/receipts` liệt kê, tìm kiếm và thống kê. `GET /api/receipts/:id` đọc hồ sơ cùng kết quả AI. `GET /api/receipts/photos/:id` trả ảnh gốc có kiểm tra quyền.
- `POST /api/notifications` gửi thông báo nội bộ. Danh sách, chỉ báo chưa đọc và thao tác đánh dấu đọc dùng chung hộp thông báo.
