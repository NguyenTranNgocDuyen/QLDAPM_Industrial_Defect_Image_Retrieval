# Kiểm thử phiếu tiếp nhận bàn phím và điện thoại trên Defect

**Mục tiêu** là chứng minh nhân viên tạo được một phiếu cho mỗi thiết bị, người nhận bàn giao mở lại đúng ảnh và kết luận, người ngoài cửa hàng không đọc được hồ sơ. Kiểm tra trên luồng **Tiếp nhận thiết bị**. Luồng giao việc cũ có quy tắc và quyền riêng.

**Chạy nhanh** theo thứ tự `TN-01 → BP-01 → DT-01 → BG-01 → Q-02`. Dừng ở từng điểm kiểm tra trước khi chuyển bước. **Chạy đầy đủ** thêm tất cả các ca ở mục 4 và 5. Các kết quả dưới đây là kỳ vọng. Ghi kết quả thực tế theo mẫu cuối tài liệu.

## 1. Chuẩn bị một lượt kiểm thử

### Môi trường và tài khoản

Từ thư mục gốc repository, chạy trong PowerShell và giữ lại mã lượt `$run`. Mỗi agent dùng mã riêng để tìm được phiếu của mình.

```powershell
$repo = (Get-Location).Path
$run = "QA-$(Get-Date -Format yyyyMMdd-HHmmss)-$([guid]::NewGuid().ToString('N').Substring(0,4))"
$run
git rev-parse --short HEAD
git status --short
Invoke-RestMethod -Uri 'http://127.0.0.1:8080/api/health'
```

- Cần `status=UP`, `identity=true`, `store=true`, `inspection=true`. Ghi riêng `keyboard` và `phone`. Nếu một worker tắt, tiếp tục nhánh còn lại và kiểm tra `AI-02` cho nhánh bị ảnh hưởng. Chưa thể chấm phân tích thật chỉ dựa vào health.
- Xem [cách chạy Defect và mật khẩu demo](DEFECT_STORE.md) nếu cần khởi động dịch vụ. Chỉ thao tác trên môi trường QA. Tránh chạy lại `-Demo` khi các agent đang đăng nhập vì thao tác này thu hồi phiên.
- Dùng Android để kiểm tra camera và thư viện. Chạy `adb devices -l`, thay mã máy trong lệnh dưới đây. Đưa ảnh QA vào thư viện trước khi chạy. Có thể dùng [web cục bộ](http://127.0.0.1:8080/) để đối chiếu phiếu ở phiên đăng nhập khác. Ghi nền tảng và bản build từng phiên.

```powershell
$avd = 'emulator-5554'  # Thay bằng mã thực tế
Set-Location -LiteralPath (Join-Path $repo 'app')
flutter run -d $avd --debug --dart-define=API_BASE_URL=http://10.0.2.2:8080
```

| Ký hiệu | Tài khoản demo | Việc cần kiểm tra |
|---|---|---|
| A | `staff@a.test` | Nhân viên An Phát Mobile tạo phiếu và chụp ảnh |
| B | `staff2@a.test` | Nhân viên cùng cửa hàng nhận bàn giao |
| C | `owner@a.test` | Chủ An Phát Mobile xem phiếu và thống kê |
| D | `owner2@a.test` | Chủ Bình Minh Tech kiểm tra cách ly cửa hàng |

Dùng phiên riêng hoặc **Tài khoản → Đăng xuất** khi đổi vai. Xác minh lại email và cửa hàng. Nếu chạy song song, bàn giao cho agent kiểm tra quyền mã lượt, UUID phiếu, ID ảnh và đường dẫn ảnh cần thử. Mỗi agent tự đăng nhập.

### Dữ liệu kiểm thử

Để lặp lại ca điện thoại trên Pixel 9, dùng ảnh hai mặt cùng máy và cách tách album trong [hồ sơ ảnh Nokia của lượt QA](../outputs/QA-P9-20261221162038/NGUON_ANH_NOKIA.md). Mỗi album một tệp giúp agent chọn đúng mặt kể cả khi Android đổi thứ tự ảnh.

| Mẫu | Chuẩn bị | Dấu hiệu để đối chiếu |
|---|---|---|
| K0 | `datasets/keyboard/derived/key-swap-pilot/images/002_original.png` | Bàn phím nguyên mẫu, Q và W đúng vị trí |
| K1 | Cùng thư mục, `002_swap_Q_W.png` | Vị trí Q gắn W, vị trí W gắn Q |
| F, R | Hai ảnh rõ, đủ sáng, lần lượt mặt trước và mặt sau **cùng một điện thoại** | Ghi trước đặc điểm mỗi mặt và vết hỏng đã biết, nếu có |
| X | Một ảnh mờ hoặc bị che, một tệp văn bản đổi đuôi thành .jpg, một ảnh lớn hơn 25 MiB | Dùng riêng cho các ca cảnh báo và từ chối tệp |

Nếu thiếu K0/K1, dùng cặp ảnh QA cùng bố cục đã biết lỗi và ghi rõ vị trí thay thế. Nếu thiếu cặp F/R, có thể dùng `image-processing/data/329k.jpeg` (mặt trước viền trắng, màn hình nứt) và `image-processing/data/123k.jpeg` (mặt lưng xanh bị vỡ) để thử gắn nhãn và thứ tự. **Hai ảnh này thuộc hai máy khác nhau.** Ghi rõ dữ liệu mô phỏng và để phần nghiệm thu cùng thiết bị ở trạng thái `BLOCKED`.

Chỉ dùng ảnh thử được phép xử lý, nhất là khi [worker bàn phím dùng Gemini](KEYBOARD_RUNTIME.md). Thay `<run>` bằng mã thực tế. Với các ca bổ sung, thêm mã ca vào tên thiết bị và tải ảnh mới để có ID mới.

## 2. Tạo hai phiếu trên giao diện

### TN-01 · Mở biểu mẫu và ghi số liệu ban đầu

1. Đăng nhập A, bấm **Làm mới** tại **Tổng quan**. Ghi số phiếu hôm nay và tổng số phiếu. Lấy thêm số phiếu chưa đủ cơ sở kết luận từ C hoặc `GET /api/receipts → stats`.
2. Chọn **Tiếp nhận thiết bị**. Kiểm tra loại mặc định là **Điện thoại**, chưa có ảnh và chưa có kết luận.
3. Bấm **Lưu phiếu tiếp nhận** khi biểu mẫu trống để kiểm tra các trường bắt buộc. Sau đó bấm **Chụp hoặc chọn ảnh** khi chưa nhập thông tin. Màn chụp vẫn mở và chưa tạo phiếu. Quay lại biểu mẫu để tiếp tục BP-01.

### BP-01 · Một ảnh bàn phím, không dùng ảnh mẫu

| Bước | Thao tác của A | Kết quả cần thấy |
|---|---|---|
| 1 | Chọn **Bàn phím**. | Hướng dẫn yêu cầu một ảnh thấy toàn bộ bàn phím. |
| 2 | Bấm **Chụp hoặc chọn ảnh → Chọn ảnh**, chọn K1. Bỏ qua ảnh mẫu. | Màn **Kiểm tra bàn phím** tự gửi ảnh, hiện **Đang phân tích ảnh bàn phím** rồi trở về biểu mẫu với đúng một dòng **Ảnh bàn phím**. Chưa tạo phiếu. |
| 3 | Nhập tên và số điện thoại mẫu của khách, tên thiết bị `<run>-BP` và vấn đề `Khách báo phím Q khó bấm`. Bấm kính lúp, phóng to hàng Q/W, quay lại rồi chạm dòng ảnh để xem AI. | Ảnh gốc là K1. Đối chiếu **Kết quả kiểm tra bàn phím**, ảnh đánh dấu, tên phím và lý do nếu có với phản hồi của chính lượt này. Áp dụng mục 3 nếu AI cảnh báo hoặc lỗi. |
| 4 | Chọn **Có lỗi ngoại quan**, ghi `Hai nắp phím Q và W lắp đổi vị trí`. Bấm **Lưu phiếu tiếp nhận** một lần. | Mở **Chi tiết phiếu tiếp nhận**. Ghi mã phiếu BP. Vấn đề khách báo và ghi chú nằm đúng hai mục riêng. Chỉ một ảnh được gắn, vẫn mở được ảnh gốc. |

### DT-01 · Hai mặt điện thoại trong cùng phiên

| Bước | Thao tác của A | Kết quả cần thấy |
|---|---|---|
| 1 | Quay về **Phiếu tiếp nhận → Tiếp nhận thiết bị**. Giữ **Điện thoại** rồi bấm **Chụp hoặc chọn ảnh**. | Biểu mẫu mới, không mang ảnh hay kết luận của BP. Màn chụp có hai vị trí mặt trước và mặt sau. |
| 2 | Chọn ảnh thư viện F ở **Mặt trước**. Tại **Xem lại**, bấm **Giữ ảnh này**. | Có ảnh thu nhỏ F, chuyển sang mặt còn thiếu. **Gửi để phân tích (1/2)** bị vô hiệu hóa. |
| 3 | Chọn R ở **Mặt sau**, bấm **Giữ ảnh này**. Bấm **Gửi để phân tích (2/2)**. | Hai ảnh đúng vị trí. Màn tiếp theo báo 2 ảnh sẽ được gửi. |
| 4 | Bấm **Phân tích ảnh** một lần, giữ màn hình mở. | Ứng dụng xử lý lần lượt từng mặt, trở về biểu mẫu với **Mặt trước** và **Mặt sau**. Hai `scanId` khác nhau, chung `sessionId` nếu quan sát API. Chưa có phiếu mới. |
| 5 | Nhập tên và số điện thoại mẫu của khách, tên thiết bị `<run>-DT` và vấn đề `Khách báo sạc chập chờn`. Mở kính lúp và kết quả từng dòng. | F đi với mặt trước, R đi với mặt sau. Mỗi lần chạm dòng chỉ mở kết quả mặt tương ứng. Ghi riêng trạng thái và cảnh báo mỗi mặt. |
| 6 | Chọn kết luận đúng theo quan sát ở mục 3. Ghi rõ tình trạng từng mặt. Bấm **Lưu phiếu tiếp nhận**. | Ghi mã phiếu DT khác BP. Chi tiết có đúng hai ảnh theo thứ tự trước, sau. Mở lại từng ảnh và đối chiếu với bước 5. Cả hai mặt chỉ tạo **một phiếu**. |

### BG-01 · Đóng, mở lại và bàn giao

1. A quay về danh sách, tìm theo `<run>` bằng nút **Tìm phiếu**. Nếu chỉ chạy hai ca trên, phải có đúng BP và DT. Tìm tiếp theo mã hiển thị rồi tên người tiếp nhận. Tên người có thể khớp nhiều phiếu. Tìm chuỗi chắc chắn không tồn tại phải thấy **Không có phiếu tiếp nhận.**
2. B và C đăng nhập ở phiên mới, làm mới rồi tìm cả hai phiếu. So sánh mã, tên, loại, người tạo A, thời gian, vấn đề, kết luận, ghi chú, số ảnh và kết quả từng ảnh với lúc lưu. Mở ảnh gốc và kết quả từ từng phiếu. Không có thao tác sửa nội dung đã xác nhận.
3. C đối chiếu **Giám sát tiếp nhận**. Khi cùng ngày Việt Nam và không có lượt khác, tổng và hôm nay tăng **2**, số chưa đủ cơ sở tăng đúng số phiếu chọn `inconclusive`. Thống kê tính toàn cửa hàng, không đổi theo từ khóa. Nếu chạy song song hoặc qua nửa đêm, đối chiếu theo UUID và ngày `Asia/Ho_Chi_Minh`.

## 3. Đọc kết quả và xác nhận ngoại quan

Đọc theo thứ tự từ trên xuống, lấy dòng đầu tiên khớp với từng ảnh. So sánh cả trước và sau khi lưu.

| Dữ liệu trả về | Dòng tóm tắt trên phiếu | Cách kiểm tra |
|---|---|---|
| Có ID ảnh và `status=processing_error` | AI chưa phân tích được. Kiểm tra thủ công. | Kính lúp vẫn mở ảnh gốc. Chạm dòng không mở chi tiết AI. Có thể xác nhận thủ công khi đủ số ảnh. |
| `status=insufficient_evidence`, `severity.needs_review=true` hoặc `summary.needsReview=true` | AI đề nghị kiểm tra lại | Chạm dòng xem lý do, đối chiếu vùng thấy được và giới hạn kết quả. |
| `hasDefect=true` | AI ghi nhận dấu hiệu lỗi | Kiểm tra vị trí, loại lỗi và ảnh đánh dấu nếu có. |
| Còn lại | AI chưa ghi nhận dấu hiệu lỗi | Kiểm tra ảnh đúng thiết bị, ghi lại nếu AI bỏ sót lỗi đã biết. |

**Thiếu ID ảnh** nghĩa là chưa có đủ bằng chứng đã lưu. Xử lý theo NET-01. Đừng dùng kết quả AI của một ảnh để suy ra tình trạng mặt còn lại.

Khi Gemini trả 429, ghi nhận giới hạn lượt gọi. Với HTTP 503, ghi nhận dịch vụ tạm thời không sẵn sàng. Nếu đã có `inspectionId`, mở ảnh gốc và thử lưu thủ công trên chính phiếu hiện tại. Lưu mã phiếu, `status` và `summary.reasons`. Tiếp tục các ca quyền, tìm kiếm, nhập liệu và lưu phiếu bằng dữ liệu đã có. Chỉ chấm độ chính xác Q/W khi Gemini thực sự trả kết quả để đối chiếu.

Người kiểm tra chọn một trong ba kết luận và có thể nhập ghi chú. Ví dụ cho ca điện thoại như sau.

| Lựa chọn trên giao diện | Giá trị gửi | Ví dụ ghi chú phù hợp |
|---|---|---|
| Chưa thấy lỗi ngoại quan | `no_defect` | Hai mặt quan sát rõ, chưa thấy vết nứt hay trầy. |
| Có lỗi ngoại quan | `defect` | Kính trước nứt ở góc trên bên phải, mặt sau chưa thấy vết nứt. |
| Chưa đủ cơ sở kết luận | `inconclusive` | Mặt trước bị lóa, chưa kiểm tra được vùng góc trái. Mặt sau quan sát rõ. |

Chỉ dùng ghi chú khớp ảnh thực tế. Đánh giá riêng **luồng lưu phiếu** và **nhận diện AI**. Ví dụ, nếu K1 bị bỏ sót nhưng phiếu lưu đúng kết luận thủ công, ghi luồng lưu đạt và ghi nhận lỗi nhận diện kèm ảnh, model và đầu ra. Ngoại quan không xác nhận được chức năng sạc hoặc phản hồi khi bấm phím.

## 4. Ca bổ sung trên ứng dụng

Mỗi dòng là một ca độc lập. Với ca cần gián đoạn dịch vụ, dùng môi trường cô lập hoặc mô phỏng lỗi. Giữ nguyên dịch vụ và quyền của người dùng trên môi trường dùng chung.

| Mã | Thao tác | Kết quả mong đợi |
|---|---|---|
| TN-02 | Thử lưu khi thiếu ảnh, thiếu tên, thiếu vấn đề hoặc chưa chọn kết luận. Nhập số điện thoại `0868` rồi thử lưu. Sau đó điền đủ thông tin hợp lệ và để trống ghi chú. | Thiếu ảnh báo “Chụp hoặc chọn đủ ảnh trước khi lưu phiếu.” Số `0868` báo “Số điện thoại không hợp lệ”. Phiếu có đủ thông tin hợp lệ lưu được khi ghi chú trống. |
| TN-03 | Có ảnh K1, chọn **Chụp lại hoặc đổi ảnh** rồi hủy và quay về. Thử lại với K0. Tiếp theo đổi loại sang điện thoại và thử lưu với các trường chữ đã điền. | Hủy giữ K1. Đổi thành công chỉ còn K0. Đổi loại xóa danh sách ảnh, cần thu đủ hai mặt mới. Khi ảnh hoặc loại thiết bị thay đổi, kết luận cần được chọn lại. |
| TN-04 | Chụp đủ ảnh rồi thoát biểu mẫu trước khi lưu. Tìm theo tên duy nhất của ca. | Không xuất hiện phiếu, thống kê giữ nguyên. Ảnh đã tải có thể tồn tại riêng và vẫn chịu quyền trước khi lưu ở Q-01. |
| BP-02 | Khi có Gemini, chọn **Chọn ảnh mẫu (tùy chọn)** → K0, thử **Bỏ ảnh mẫu**, chọn lại K0 rồi dùng **Chọn ảnh** → K1. Lưu và mở lại. | Chọn mẫu chưa gửi phân tích. Lượt kiểm tra gửi K1 ở `image`, K0 ở `reference`. Xem được ảnh mẫu khi có `assets.referenceImage`. Kỳ vọng nhận ra cả Q và W bị đổi chỗ. Phiếu chỉ gắn một `inspectionId`. Nếu chạy pipeline ảnh đơn, ghi rõ chưa kiểm tra so sánh Gemini. |
| BP-03 | Chọn **Chụp ảnh**, hủy một lần rồi chụp bàn phím nguyên vẹn, lấy đủ hàng phím. Xem lại và lưu nếu đủ bằng chứng. | Hủy chưa gửi ảnh. Chụp xong tự phân tích một lần. Nếu quan sát xác nhận nguyên vẹn, chọn `no_defect` và kiểm tra kết luận khi mở lại. |
| DT-02 | Chụp F bằng camera, chọn R từ thư viện. Chạm ảnh thu nhỏ F → **Chụp lại**. Chụp F mới, giữ ảnh rồi gửi. | Xóa riêng F sẽ đưa bộ đếm về 1/2, R còn nguyên. Phiếu cuối gắn F mới và R. Với ảnh thư viện, nút tương ứng là **Chọn lại**. |
| DT-03 | Trên máy QA, từ chối quyền camera rồi mở màn chụp điện thoại. Thử **Chọn từ thư viện** khi thấy lỗi và khôi phục quyền sau ca thử. | Có thông báo và đường chọn ảnh hoặc thử lại, ứng dụng không treo. Hoàn tất được DT-01 từ thư viện. |
| AI-01 | Thử ảnh X bị che hoặc mờ. Nếu chưa kích hoạt cảnh báo, dùng phản hồi mô phỏng có cờ cần xem lại. Chọn `inconclusive`, ghi vùng chưa thấy rồi lưu. | Tóm tắt khớp mục 3, giữ nguyên cảnh báo khi mở lại. Thống kê chưa đủ cơ sở tăng một theo kết luận nhân viên. Ghi riêng kết quả mô phỏng. |
| AI-02 | Cho worker từng loại ngừng phản hồi bằng lỗi kết nối tức thời trong môi trường riêng, giữ Gateway và Inspection hoạt động. Gửi ảnh hợp lệ. Khôi phục worker sau ca. | Phản hồi tiếp nhận có ID và `processing_error`, ảnh gốc mở được. Vẫn lưu thủ công và tra cứu được. Khi mở lại, phiếu giữ trạng thái tại thời điểm tiếp nhận. |
| NET-01 | Chặn riêng lần tải mặt sau tới Gateway sau khi mặt trước thành công. Bỏ chặn rồi bấm **Phân tích ảnh** lại. Thử lỗi tải tương tự với bàn phím. | Điện thoại báo “Chưa lưu đủ hai ảnh. Vui lòng kiểm tra kết nối và thử lại.” Gửi lại cả hai mặt với phiên mới, phiếu chỉ dùng cặp mới. Bàn phím báo lỗi, cho chọn lại, không gắn ảnh thiếu ID. |
| NET-02 | Bấm lưu liên tiếp. Ở lượt khác, mô phỏng mất phản hồi sau khi máy chủ đã ghi phiếu. Thử lưu lại trên cùng biểu mẫu, giữ nguyên ảnh và nội dung. | Khi **Đang lưu…**, không gửi thêm từ nút lưu. Sau lỗi có thể thử lại. Tra UUID và tên duy nhất chỉ thấy một phiếu, thống kê chỉ tăng một. |
| FILE-01 | Chọn ảnh trên 25 MiB từ thư viện điện thoại. Qua API thử tệp văn bản đổi đuôi .jpg và một ảnh trên 25 MiB cho từng loại. | Điện thoại chặn tệp quá lớn. API trả 400 cho chữ ký tệp sai, 413 cho ảnh vượt giới hạn. Không có ID ảnh hợp lệ để gắn. |

## 5. Đối chiếu API và phân quyền

Dùng Postman hoặc công cụ HTTP trên máy QA. Đặt địa chỉ gốc `http://127.0.0.1:8080/api`. Mọi đường dẫn bên dưới tính từ địa chỉ này. Đăng nhập từng vai qua `POST /auth/login` với JSON gồm `email`, `password`. Dùng trường `token` trong `Authorization: Bearer <token>` cho các yêu cầu của đúng vai. Giữ bí mật phiên ngoài báo cáo.

**Nếu đã có BP và DT từ mục 2**, dùng phiên A gọi `GET /receipts?search=<ma-hien-thi>&page=0` cho từng phiếu. Bỏ dấu ngoặc nhọn, đối chiếu tên thiết bị chứa mã lượt và người tạo trong `items`, lấy `id` đầy đủ rồi đọc chi tiết để lấy ID ảnh. Dùng ngay hai phiếu này cho Q-02. Nếu cần thử quyền trước khi lưu ở Q-01, tải bộ ảnh mới theo hướng dẫn dưới đây.

### Cách tạo bộ ảnh và phiếu để thử

1. A gửi multipart với `intake=true`, `deviceInfo` bằng tên thiết bị và tệp `image` là JPEG, PNG hoặc WebP. Bỏ trường `roundId`. Giới hạn mỗi tệp 25 MiB và toàn bộ yêu cầu Inspection qua Gateway 26 MiB, gồm cả ảnh mẫu và phần bao multipart.
2. Với bàn phím, `POST /keyboard-inspections` một lần, tùy chọn thêm tệp `reference`. Mong đợi HTTP 200, lưu `inspectionId`. Với điện thoại, tạo một UUID phiên mới rồi `POST /detections` hai lần cùng `sessionId`, lần lượt `surface=front` và `surface=back`. Mong đợi HTTP 200 cho từng mặt. Lưu hai `scanId` và kiểm tra `sessionId` ở **phản hồi tải ảnh**.
3. Chạy Q-01 khi ảnh chưa gắn. Sau đó A gửi `POST /receipts` với JSON bên dưới. Thay các giá trị trong dấu nhọn. Tạo UUID phiếu mới bằng `[guid]::NewGuid().ToString()` và giữ nguyên UUID khi thử gửi lại. Dùng ID ảnh, không dùng ID phiên trong `imageIds`.

```json
{
  "id": "<uuid-phieu>",
  "kind": "phone",
  "device": "<run>-API-DT",
  "reportedIssue": "Khách báo sạc chập chờn",
  "imageIds": ["<scanId-front>", "<scanId-back>"],
  "conclusion": "inconclusive",
  "note": "Mặt trước bị lóa, cần kiểm tra lại góc trái."
}
```

Với bàn phím, thay UUID, tên và nội dung phù hợp BP-01, đặt `kind` thành `keyboard`, `imageIds` thành mảng chỉ gồm `inspectionId`. Khi lưu thành công, kiểm tra phản hồi 2xx và `id` khớp UUID đã gửi. Mã hiển thị trên giao diện là nhóm đầu của UUID viết hoa. Dùng UUID đầy đủ cho API.

**Đọc lại phiếu** bằng `GET /receipts/<uuid-phieu>`. Đối chiếu `reported_issue` với `reportedIssue` đã gửi, kiểm tra `author`, `created`, `conclusion`, `note`, từng `images[].id`, `surface` và `result`. Tải ảnh gốc bằng `GET /receipts/photos/<id-anh>`. Với ảnh kết quả, dùng nguyên đường dẫn `result.displayImage.url` trên cùng máy chủ vì đã có tiền tố `/api`.

### Ma trận kiểm tra

Với ca bị từ chối, xác minh thêm không phát sinh phiếu, không đổi bản ghi cũ và không trả nội dung ảnh. Dùng UUID mới và ảnh chưa gắn cho mỗi ca trừ khi chủ đích là kiểm tra gửi lặp.

| Mã | Yêu cầu | Kết quả mong đợi |
|---|---|---|
| Q-01 | Trước khi A lưu, A, B và C lần lượt lấy ảnh gốc của A. B thử tạo phiếu bằng ảnh đó. | A đọc được. B và C nhận 404. B tạo phiếu nhận 400. Sau đó A vẫn dùng được ảnh. |
| Q-02 | Sau khi lưu, A, B, C, D tìm theo mã, đọc chi tiết, tải ảnh gốc và ảnh kết quả có sẵn. Thử lại không gửi token. | A, B, C đọc được. Danh sách D không chứa UUID của A, truy cập trực tiếp nhận 404. Không token nhận 401. |
| Q-03 | C kiểm tra giao diện, thử tải ảnh với `intake=true` và gửi yêu cầu tạo phiếu. | Chủ có phần giám sát, không có nút tạo. Cả hai POST trả 403. |
| Q-04 | Trong môi trường riêng, C thu hồi quyền của B sau khi B xem phiếu. B gửi yêu cầu mới lấy chi tiết và ảnh với phiên cũ. C khôi phục quyền rồi kiểm tra lại. | Khi không còn là thành viên, B nhận 403. Sau khi khôi phục và làm mới phiên, B đọc lại được. Đánh giá bằng yêu cầu mới để loại trừ ảnh lưu trong bộ nhớ. |
| API-01 | Tải điện thoại thiếu `sessionId`, dùng `surface=unknown` hoặc gửi kèm `roundId` hợp lệ với `intake=true`. | Mỗi biến thể trả 400 ngay khi tải ảnh. |
| API-02 | Tạo phiếu điện thoại với một ID, lặp cùng ID, hai mặt trước khác ID hoặc hai mặt khác phiên. Tạo phiếu bàn phím với hai ID. Thử gắn ảnh sai loại hoặc lượt quét độc lập. | Từng yêu cầu trả 400. Thử tiếp cặp hợp lệ từ dữ liệu chưa gắn để xác nhận các lần thất bại không chiếm ảnh. |
| API-03 | Gửi đồng thời hai yêu cầu giống hệt từ A. Sau đó giữ UUID nhưng sửa ghi chú. Cuối cùng đổi UUID và dùng lại ảnh vừa gắn. | Hai lần đầu trả cùng phiếu, chỉ tăng tổng một lần. Sửa nội dung nhận 409. Tái sử dụng ảnh nhận 400. |
| API-04 | Thử từng trường `device`, `reportedIssue`, `note` bằng ký tự ASCII ở giới hạn 160, 1000, 1500 rồi vượt một ký tự. Thử kết luận ngoài ba giá trị hoặc ID sai định dạng. | Giá trị đúng giới hạn lưu được khi các trường khác hợp lệ. Mỗi biến thể sai trả 400. `device` và `reportedIssue` chỉ chứa khoảng trắng bị từ chối. `note` bỏ trống hoặc chỉ chứa dấu cách được lưu thành chuỗi rỗng. |
| API-05 | Nếu có trên 30 phiếu phù hợp, so sánh **Xem thêm phiếu** với `GET /receipts?search=<tu-khoa>&page=0` và trang `next`. Thử `page=-1`. | Trang đầu tối đa 30 mục, mới nhất trước. Khi dữ liệu ổn định không lặp UUID giữa các trang, hết trang thì `next=null`. Trang âm trả 400. |

## 6. Chạy kiểm thử tự động có sẵn

Mở PowerShell mới ở gốc repository. Cần các gói Flutter đã tải, dependencies của services, `services/.env` trỏ về PostgreSQL QA cục bộ trên cổng 15471–15473. Giữ trống 19380–19386 và 19389 cho bộ dịch vụ thử.

```powershell
Push-Location app
try {
    flutter test --no-pub test/receipt_flow_test.dart test/damage_api_test.dart test/damage_result_test.dart test/gallery_image_picker_test.dart test/keyboard_inspection_contract_test.dart --reporter expanded
    if ($LASTEXITCODE -ne 0) { Write-Warning 'Kiểm tra lỗi Flutter trong log.' }
} finally { Pop-Location }

Push-Location services
try {
    npm run build
    if ($LASTEXITCODE -eq 0) { node --test test/flow.test.cjs }
    if ($LASTEXITCODE -ne 0) { Write-Warning 'Kiểm tra lỗi build hoặc test dịch vụ.' }
} finally { Pop-Location }
```

- [Kiểm thử Flutter](../app/test/receipt_flow_test.dart) mô phỏng kết quả chụp và HTTP. Các tệp đi kèm kiểm tra chọn ảnh, API và cách hiển thị kết quả.
- [Kiểm thử dịch vụ](../services/test/flow.test.cjs) dùng schema tạm, worker và email mô phỏng. Tìm các ca `staff confirms phone and keyboard receipts` và `controlled failure while a worker is offline`. Ghi riêng kết quả Android, camera, AI thật và kiểm thử tự động.
- Khi có chênh lệch, đối chiếu [biểu mẫu Flutter](../app/lib/receipts.dart), [xử lý ảnh](../services/src/inspection.ts), [quy tắc lưu và đọc phiếu](../services/src/receipts.ts) và [kế hoạch tiếp nhận](KE_HOACH_PHIEU_TIEP_NHAN.md).

## 7. Bàn giao kết quả cho agent tiếp theo

Ghi từng ca là `PASS` khi có đủ bằng chứng, `FAIL` khi thực tế khác kỳ vọng, `BLOCKED` khi thiếu điều kiện hoặc `NOT RUN` khi chưa chạy. Tách từng biến thể nếu kết quả khác nhau. Báo ngay nếu lộ ảnh khác cửa hàng, sai ảnh, mất dữ liệu hoặc tạo trùng phiếu. Giữ lại mã phiếu QA để tái hiện. Khôi phục kết nối, worker và quyền đã thay đổi trong môi trường thử.

```text
Mã lượt / agent / thời gian Việt Nam =
Commit + thay đổi cục bộ / nền tảng / thiết bị / bản build =
Gateway / trạng thái từng worker / model thật hay mô phỏng =
Tài khoản và cửa hàng / bộ ảnh và đặc điểm đã biết =
Thống kê trước → sau (total, today, inconclusive) =
Mã ca / biến thể / PASS, FAIL, BLOCKED hoặc NOT RUN =
UUID phiếu / mã hiển thị / sessionId / ID ảnh theo mặt =
Bước tái hiện / kỳ vọng / thực tế / HTTP / X-Request-Id =
Kết luận kiểm thử luồng lưu / kết quả nhận diện AI =
Bằng chứng / nguyên nhân bị chặn / phần cần chạy lại =
```

Đính kèm ảnh màn hình trước khi lưu, sau khi mở lại bằng B và phản hồi đã che dữ liệu nhạy cảm cho ca lỗi. Không đưa mật khẩu, token, khóa API hoặc ảnh khách hàng vào báo cáo. Chỉ kết luận đạt toàn luồng khi đã kiểm tra cả hai loại thiết bị, mở lại đúng ảnh, đúng người và xác minh quyền truy cập.
