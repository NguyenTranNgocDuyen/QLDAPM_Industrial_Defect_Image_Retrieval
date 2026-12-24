# Kịch bản demo Defect

**Thời lượng khoảng 8 phút.** Một người trình bày và chuyển qua lại giữa hai máy ảo. Bối cảnh là ca tiếp nhận điện thoại tại cửa hàng An Phát Mobile.

| Màn hình | Vai trò | Thao tác chính |
| --- | --- | --- |
| Pixel 9 (`emulator-5554`) | Nhân viên `staff2@a.test` | Tạo phiếu, xem kết quả AI, xác nhận ngoại quan và tra cứu nội bộ |
| Defect Staff 2 (`emulator-5556`) | Chủ cửa hàng `owner@a.test` | Tìm phiếu vừa lưu, mở lại ảnh và xem tổng quan tiếp nhận |

## Chuẩn bị trước khi trình chiếu

- Mở Defect trên cả hai máy, đăng nhập theo bảng và kiểm tra cả hai phiên đang ở **An Phát Mobile**. Đặt hai cửa sổ cạnh nhau, mở **Tổng quan** trên Pixel 9 và **Phiếu tiếp nhận** trên máy của chủ.
- Hai máy dùng Gateway `http://127.0.0.1:8080` qua ADB reverse. Mở `/api/health` trên máy chủ và kiểm tra `status: UP`, `phone: true`, `keyboard: true`.
- Pixel 9 đã có hai ảnh Nokia 5.1 Plus. Chọn `QA-F/qa-front.jpg` cho mặt trước và `QA-R/qa-back.jpg` cho mặt sau. Mở thử bộ chọn ảnh trước giờ trình chiếu. [Nguồn ảnh và giấy phép](../outputs/QA-P9-20261221162038/NGUON_ANH_NOKIA.md)
- Chọn sẵn một phiếu mẫu trong hệ thống chính mà cả hai vai trò đều mở được. Thử trước câu hỏi tra cứu ở cảnh 5 và ghi lại kết quả theo bảng giá đang hiệu lực. Dùng tên và số điện thoại giả cho phiếu mới.

## 00:00–00:45 · Mở đầu

**Thao tác.** Cho thấy hai màn hình và giới thiệu vai trò trên từng máy.

**Lời thoại.** “Khi nhận điện thoại để kiểm tra, cửa hàng cần ghi lại khách báo gì và thiết bị trông như thế nào lúc bàn giao. Nếu ảnh nằm trong máy của một nhân viên, ca sau phải hỏi lại mới biết tình trạng ban đầu. Tôi sẽ dùng Defect để lập một phiếu tại quầy, rồi mở chính phiếu đó trên máy của chủ cửa hàng.”

## 00:45–02:45 · Nhân viên tiếp nhận điện thoại

**Thao tác trên Pixel 9.** Mở **Phiếu tiếp nhận → Tiếp nhận thiết bị**. Chọn **Điện thoại** và nhập dữ liệu sau.

| Trường | Dữ liệu trình diễn |
| --- | --- |
| Tên khách hàng | Khách demo |
| Số điện thoại khách | `0000000000` |
| Tên thiết bị | `Nokia 5.1 Plus – Demo [giờ-phút]` |
| Vấn đề khách báo | `Máy từng rơi, khách muốn kiểm tra mặt kính và vỏ.` |

Bấm **Chụp hoặc chọn ảnh**. Chọn lần lượt ảnh mặt trước và mặt sau từ thư viện, xem lại đúng từng mặt rồi gửi phân tích.

**Lời thoại.** “Tôi ghi lại lời khách báo trước, rồi đính kèm hai mặt của cùng một máy. Khi người khác mở phiếu, họ có thể đối chiếu lời khách báo với ảnh lúc nhận.”

## 02:45–04:15 · Xem gợi ý AI và lưu phiếu

**Thao tác trên Pixel 9.** Mở một ảnh trong **Đánh giá sơ bộ của AI** và chỉ vào nhận định hoặc vùng được đánh dấu nếu có. Quay lại biểu mẫu, chọn **Xác nhận ngoại quan** theo quan sát, nhập ghi chú và bấm **Lưu phiếu tiếp nhận**. Đọc mã phiếu trên màn hình chi tiết.

**Lời thoại.** “Đây là đánh giá sơ bộ từ ảnh. Nhân viên đối chiếu với thiết bị rồi ghi kết luận của mình trên phiếu. Nếu ảnh chưa đủ rõ, tôi chọn ‘Chưa đủ cơ sở kết luận’ và ghi bộ phận cần kiểm tra lại.”

**Dấu hiệu để chuyển cảnh.** Màn chi tiết hiện mã phiếu, người tiếp nhận, kết luận và hai ảnh.

## 04:15–05:45 · Chủ cửa hàng mở cùng phiếu

**Thao tác trên Defect Staff 2.** Trong **Phiếu tiếp nhận**, nhập mã vừa đọc vào ô tìm kiếm. Mở phiếu, chỉ cùng mã và người tiếp nhận rồi dùng nút kính lúp để mở ảnh gốc. Nếu còn thời gian, quay về **Tổng quan** để chỉ mục giám sát tiếp nhận.

**Lời thoại.** “Tôi đang dùng một tài khoản khác trên máy thứ hai. Chỉ cần mã phiếu, chủ cửa hàng xem được ai đã nhận, khách báo gì, nhân viên xác nhận thế nào và ảnh gốc lúc bàn giao. Khi đổi ca, người tiếp nhận tiếp theo có thể dựa vào cùng hồ sơ.”

## 05:45–07:30 · Tra cứu giá và chính sách tại quầy

**Thao tác trên Pixel 9.** Quay lại **Tra cứu**, chọn **Cả hai** và nhập “Thay pin iPhone 13 loại A bao nhiêu và bảo hành mấy tháng?” Chỉ vào giá linh kiện, tiền công, tổng và ngày hiệu lực. Nếu có kết quả tài liệu, mở trích dẫn để cho thấy tên nguồn, phiên bản và mục chứa điều khoản.

**Lời thoại.** “Với một khách khác hỏi về thay pin, nhân viên có thể tra giá và bảo hành ngay trong ứng dụng. Phần giá lấy từ bảng giá đang hiệu lực. Phần bảo hành dẫn đến điều khoản trong tài liệu để nhân viên kiểm tra trước khi trả lời khách.”

**Dấu hiệu để chuyển cảnh.** Đọc số tiền và thời hạn đúng như màn hình hiển thị. Khi nguồn tài liệu tạm thời không khả dụng, chuyển sang **Bảng giá** và trình diễn phần giá đang trả kết quả.

## 07:30–08:00 · Kết

**Thao tác.** Để màn chi tiết phiếu trên máy của chủ cửa hàng và kết quả tra cứu trên Pixel 9.

**Lời thoại.** “Với Defect, nhân viên lưu được hiện trạng ngay khi nhận máy, chủ cửa hàng mở lại được hồ sơ đó khi cần, và người đứng quầy có thể tra giá cùng chính sách từ nguồn của cửa hàng.”

## Nếu cần đổi nhịp khi trình diễn

- **AI chậm hoặc báo cần kiểm tra lại.** Chỉ trạng thái trên màn hình. Nếu cả hai ảnh đã được ghi nhận và ứng dụng cho phép lưu, hoàn tất phiếu với kết luận phù hợp từ người kiểm tra. Nếu chưa thể lưu, chuyển sang phiếu mẫu và nói rõ đây là hồ sơ đã chuẩn bị trước.
- **Có thêm khoảng 1 phút.** Trên máy của chủ, mở **Thông báo → Gửi thông báo**, chọn đúng nhân viên đang trình diễn và gửi nội dung thử trong ứng dụng. Trên Pixel 9, mở **Thông báo** và làm mới để xem nội dung.
- **Có thêm khoảng 2 phút.** Trên Pixel 9, chọn **Bàn phím** ở phiếu mới và dùng `QA-K/002_swap_Q_W.png`. Chỉ vùng Q/W nếu kết quả AI đánh dấu. Nếu ảnh cho thấy hai phím đổi chỗ nhưng AI chưa ghi nhận, chỉ vị trí trên ảnh gốc và ghi nhận định của nhân viên.
