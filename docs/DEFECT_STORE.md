# Defect cho cửa hàng

## Chạy trên máy đã cấu hình

Truy cập [Defect](http://127.0.0.1:8080/) và [trạng thái dịch vụ](http://127.0.0.1:8080/api/health). Khi các tiến trình đã dừng, mở Docker Desktop rồi chạy từ thư mục gốc của repository.

```powershell
.\services\start-local.ps1 -Demo -Python D:\XuLiAnh\.venv\Scripts\python.exe
```

Lệnh trên sử dụng Python có sẵn trên máy phát triển này. Phần bổ sung YOLO được cài riêng trong `services/.local/yolo`. Có thể thay đường dẫn bằng môi trường Python riêng của Defect. Giữ cửa sổ lệnh mở. Dùng Ctrl+C để dừng. Chạy `docker compose -f services/compose.yaml stop` nếu muốn dừng cả ba cơ sở dữ liệu. Không chạy đồng thời backend Spring Boot trên cổng 8080.

| Tài khoản thử | Quyền |
|---|---|
| admin@a.test | Tạo cửa hàng và gán chủ, xem danh sách cửa hàng |
| owner@a.test | Chủ An Phát Mobile, giám sát tiếp nhận, quản lý nhân viên và gửi thông báo |
| staff@a.test | Nhân viên An Phát Mobile, tạo phiếu tiếp nhận và xem kết quả AI |
| staff2@a.test | Nhân viên cùng cửa hàng, tra cứu phiếu đã xác nhận để bàn giao |
| owner2@a.test | Chủ Bình Minh Tech |
| qa@a.test | Tài khoản QA, chưa thuộc cửa hàng |

Mật khẩu dùng chung của tất cả tài khoản thử: `123456`. Danh sách email cũng được lưu trong [tệp demo cục bộ](../services/.local/demo.json). Chạy lại demo sẽ đồng bộ email, mật khẩu và thu hồi phiên cũ; ID tài khoản cùng dữ liệu liên quan được giữ nguyên. Tệp bị loại khỏi Git. Dùng `-Demo` riêng cho dữ liệu thử. Tài khoản có đuôi .test được tạo trực tiếp để trình diễn và không nhận thư. Luồng tự đăng ký sử dụng email nhận thư được.

## Đánh giá và điều chỉnh lộ trình

Trong **Tổng quan** hoặc **Phiếu tiếp nhận**, nhân viên mở **Tiếp nhận thiết bị**, nhập thiết bị và vấn đề khách báo, chụp ảnh rồi xác nhận ngoại quan. Kết quả AI và ảnh gốc mở lại được từ phiếu đã lưu. Chủ xem số lượng, tra cứu phiếu và dùng **Thông báo → Gửi thông báo** để liên hệ với một nhân viên đang hoạt động. Các công việc đã giao trước đây nằm trong **Lịch sử → Công việc trước đây**. [Quy trình và tiêu chí nghiệm thu](KE_HOACH_PHIEU_TIEP_NHAN.md).

Khi nâng cấp một bản demo đã có thư mục `app/build/web`, chạy lại `flutter build web --no-web-resources-cdn` trong `app` trước khi khởi động các dịch vụ. Inspection áp dụng migration khi khởi động.

Lộ trình xử lý ảnh trước đây đã có camera hai mặt, overlay, lịch sử và hai worker. API cũ lưu kết quả thiếu thông tin cửa hàng và người thực hiện. Ứng dụng còn có URL bàn phím cố định, nền tối ép buộc và IMEI mẫu. Chỉ ẩn chức năng theo vai trò trên giao diện sẽ để hở các đường dẫn ảnh trực tiếp.

1. **Định danh.** Identity giữ email chuẩn hóa, mật khẩu băm scrypt và phiên 14 ngày. Đăng ký dùng tên, email và mật khẩu. Chỉ tạo tài khoản sau khi xác minh mã qua Brevo. Đăng nhập bằng email và mật khẩu. Mã gồm 6 chữ số, hết hạn sau 5 phút, tối đa 5 lần thử. Gửi lại sau 60 giây, tối đa 5 lần mỗi email và 20 lần mỗi IP trong một giờ. Đổi hoặc đặt lại mật khẩu thu hồi mọi phiên. Flutter lưu phiên qua flutter_secure_storage.
2. **Khởi tạo.** Quản trị viên được xác định qua ADMIN_EMAIL của Identity. Tài khoản này phải đăng ký và xác minh như bình thường. Quản trị viên nhập email chủ đầu tiên đã đăng ký. Store ghi cửa hàng, chủ và sự kiện khởi tạo trong một giao dịch. Hệ thống chỉ cho phép một tư cách thành viên đang hoạt động trên mỗi tài khoản. Ràng buộc này áp dụng cả khi hai chủ thêm người cùng lúc.
3. **Vận hành.** Người mới chờ chủ thêm bằng đúng email. App kiểm tra lại khi làm mới, khi trở về ứng dụng và sau mỗi 30 giây. Chủ chỉnh liên hệ, tìm và lọc thành viên, thu hồi hoặc khôi phục nhân viên, chuyển quyền chủ cho nhân viên đang hoạt động và xem nhật ký. Khi chuyển quyền, chủ cũ trở thành nhân viên. Khi khôi phục, hệ thống kiểm tra lại ràng buộc một cửa hàng. Tên người thực hiện được giữ tại thời điểm lập hồ sơ.
4. **Kiểm tra.** Gateway nhận ảnh JPEG, PNG hoặc WebP tối đa 25 MiB mỗi tệp. Inspection lấy người dùng và cửa hàng từ phiên, kiểm tra lại quyền sau khi worker xử lý. Với lượt kiểm tra độc lập, nhân viên chỉ xem lượt mình tạo. Với tiếp nhận, ảnh trước khi lưu phiếu thuộc người chụp, còn phiếu đã xác nhận và ảnh trên phiếu có thể mở bởi thành viên đang hoạt động cùng cửa hàng. API từ chối yêu cầu tiếp theo ngay khi thu hồi quyền. Điện thoại dùng chung mã phiên cho hai mặt. Thống kê tiếp nhận tính theo phiếu, theo múi giờ Việt Nam.
5. **Nghiệm thu.** Kiểm thử đồng thời, truy cập trực tiếp, thu hồi, lịch sử cũ, mất worker, phiên hết hạn và ca kiểm tra bằng model thật tách biệt. Khi thiếu bằng chứng, yêu cầu xem lại. Không dùng kết quả ngoại quan để bảo đảm thiết bị hoạt động bình thường.

Bản đầu dùng hai vai trò trong cửa hàng theo quyết định đã chốt. Vai trò quản lý riêng, kho hàng theo SKU, định giá, xác nhận thủ công từng lỗi và biên bản xuất bán thuộc giai đoạn tiếp theo. Trước triển khai công khai cần tách môi trường demo, cấu hình HTTPS và giới hạn truy cập mạng, dùng khóa gửi thư riêng, kiểm tra giao nhận OTP thực tế, quy định lưu/xóa ảnh, sao lưu và thử phục hồi đồng bộ dữ liệu lẫn tệp.

## Dựng môi trường mới

Cần Node.js 24, Docker Compose, Flutter phù hợp pubspec, Python có PyTorch và torchvision tương thích. Cài các gói trong `image-processing/requirements-damage.txt` và `requirements-yolo.txt` vào môi trường riêng. Dùng hướng dẫn [worker điện thoại](PHONE_DAMAGE_V3.md) và [worker bàn phím](KEYBOARD_RUNTIME.md). Cần tệp `model.pt` và `phone_detect.pt` khớp protocol.json trong `image-processing/phone_damage_v3_kit/phone_damage_v3/weights`, cùng `image-processing/models/keyboard_yolo11n_keys_v1.pt`. Các trọng số nằm ngoài Git.

```powershell
Set-Location services
npm ci
npm run setup
```

Lệnh setup tạo mới .env và từ chối ghi đè. Điền BREVO_MAIL_API_KEY trong `services/.env`. Nếu có nhiều địa chỉ gửi đang hoạt động, đặt BREVO_SENDER_EMAIL. Chọn ADMIN_EMAIL cho tài khoản quản trị thật hoặc để trống khi chạy thử. Giữ riêng các bí mật đã sinh. Không sao chép cấu hình phiên, OAuth hay cơ sở dữ liệu từ hệ thống khác.

```powershell
Set-Location ../app
flutter pub get
flutter build web --no-web-resources-cdn
Set-Location ../services
.\start-local.ps1 -Demo -Python <đường-dẫn-python>
```

Thay đường dẫn bằng tệp python.exe thực. Bỏ `-Demo` cho môi trường đã đặt ADMIN_EMAIL. Sau khi đổi giao diện cần build lại web. Android Emulator dùng mặc định 10.0.2.2:8080. Với máy Android kết nối USB có thể dùng `adb reverse tcp:8080 tcp:8080` rồi `flutter run --dart-define=API_BASE_URL=http://127.0.0.1:8080` trong app. APK debug mặc định dùng địa chỉ emulator.

## Dịch vụ và triển khai

| Thành phần | Cổng phát triển | Chức năng |
|---|---|---|
| Gateway | 8080 | Web Flutter, /api, request ID, giới hạn yêu cầu, định tuyến |
| Identity | 3811 | /auth, phiên, Brevo, PostgreSQL riêng trên 15471 và Redis cho OTP |
| Store | 3812 | /me/store, /platform/stores, /stores, PostgreSQL riêng trên 15472 |
| Inspection | 3813 | /overview, /detections, /scans, /damage-assets, /keyboard-inspections, PostgreSQL riêng trên 15473 |
| Kafka | 19094 | Vận chuyển yêu cầu gửi thông báo của Inspection |
| Redis | 16379 | Mã OTP và giới hạn gửi mã của Identity, chỉ mở cổng local |
| Python | 8000, 8001 | Suy luận điện thoại và bàn phím, ảnh trong image-processing/outputs |

Mỗi tiến trình NestJS dùng cùng bản build và migration riêng. Chạy từng tiến trình từ services bằng `node --env-file=.env dist/main.js identity` và thay tên bằng store, inspection hoặc gateway. Có thể chạy gộp các tiến trình bằng `npm start`. Script `node workers.cjs <đường-dẫn-python>` truyền khóa worker, chọn profile runtime và cho phép định vị bằng OpenCV nếu thiếu model bốn góc. Với profile staging, worker sẽ dừng đánh giá khi thiếu trọng số. Trạng thái /api/health báo riêng từng worker. Trạng thái UP của dịch vụ lõi vẫn cho phép quản trị khi một worker tạm dừng.

Chạy PostgreSQL, Redis và Kafka bằng `docker compose up -d --wait` trong services. Tùy chọn đóng gói thêm NestJS bằng `docker compose -f compose.yaml -f compose.apps.yaml up -d --build` sau khi dừng các tiến trình Node cục bộ. Cần bản build web và hai worker riêng truy cập được từ Docker. Mặc định dùng host.docker.internal trên Docker Desktop, có thể đặt PHONE_URL và KEYBOARD_URL trỏ đến mạng nội bộ. Chỉ đưa Gateway ra ngoài mạng phát triển. Hai máy chủ Python chạy riêng theo lệnh cũ vẫn hỗ trợ chế độ nghiên cứu không có khóa nếu biến DEFECT_WORKER_KEY bị bỏ trống. Dùng workers.cjs khi chạy với dữ liệu cửa hàng.

Identity mặc định kết nối Redis qua `127.0.0.1:16379` khi chạy Node trên máy và qua `otp-redis:6379` khi chạy bằng Compose. Đặt `OTP_REDIS_URL` nếu dùng máy chủ Redis riêng. Redis lưu digest của OTP, số lần nhập sai và lịch sử gửi có thời hạn. Tài khoản, phiên và token đặt lại mật khẩu sau khi xác minh vẫn ở PostgreSQL để cập nhật mật khẩu và thu hồi phiên trong cùng giao dịch. Sau khi nâng cấp từ bản lưu OTP trong PostgreSQL, người dùng đang chờ xác minh cần yêu cầu mã mới. Lịch sử giới hạn gửi bắt đầu lại trong Redis ở lần chuyển đổi này.

### Gửi thông báo qua Kafka

Inspection lưu nội dung thông báo và ghi yêu cầu vào `notification_outbox` trong cùng giao dịch PostgreSQL. Publisher gửi mã yêu cầu qua topic `defect.notifications.v1`. Consumer dùng mã này để đưa thông báo vào hộp thư và ghi `consumed_at` trong cùng giao dịch. Khi Kafka tạm dừng, yêu cầu vẫn được lưu. Publisher thử lại các yêu cầu chưa được xác nhận và gửi lại sau năm phút nếu consumer chưa xử lý. Xử lý trùng giữ nguyên trạng thái đã đọc. Các thông báo tạo trước migration vẫn xuất hiện trong hộp thư.

Compose tạo topic cho môi trường local. Với broker có sẵn, tạo trước topic và đặt `KAFKA_BROKERS`, `NOTIFICATION_KAFKA_TOPIC` và `NOTIFICATION_KAFKA_GROUP` cho môi trường đó. Các bản sao của cùng Inspection dùng cùng group, các cơ sở dữ liệu độc lập dùng topic và group riêng. Flutter dùng API thông báo hiện có. Khi chủ chọn **Tất cả nhân viên**, mỗi nhân viên đang hoạt động trong cửa hàng nhận một mục riêng với trạng thái đã đọc riêng. Gửi lại cùng mã yêu cầu dùng danh sách người nhận đã lưu.

### Bật thông báo đẩy trên Android

1. Tạo dự án Defect trên [Firebase Console](https://console.firebase.google.com/). Đăng ký ứng dụng Android với package `com.cosmetic.inspection.cosmetic_inspector` và lưu `google-services.json` vào `app/android/app/`. Kiểm tra Firebase Cloud Messaging API (V1) trong **Project settings → Cloud Messaging**.
2. Cấp Application Default Credentials cho tiến trình Inspection với quyền gửi FCM trên dự án Defect. Nếu chạy local bằng tệp service account, đặt `GOOGLE_APPLICATION_CREDENTIALS` thành đường dẫn tệp ngoài mã nguồn trong `services/.env`. Đặt `FCM_ENABLED=true` và `FCM_PROJECT_ID` bằng project ID của tệp cấu hình Android. Khi chạy bằng Docker, cấp ADC bên trong container Inspection, ví dụ mount tệp credentials ở chế độ chỉ đọc và đặt biến đường dẫn tương ứng trong Compose override.
3. Mọi bản Android của Defect đều bật đăng ký FCM. Build trong thư mục `app` bằng `flutter build apk --debug --dart-define=API_BASE_URL=http://127.0.0.1:8080`. Trên máy ảo có Google Play Services, chạy `adb reverse tcp:8080 tcp:8080`, cài APK, đăng nhập và cho phép thông báo một lần.
4. Đưa app của nhân viên về màn hình chính hoặc vuốt khỏi danh sách gần đây. Dùng phiên chủ cửa hàng khác gửi một thông báo thử cho tài khoản đó. Android hiển thị tiêu đề và nội dung xem trước. Bấm thông báo trả phiếu để mở chi tiết, xem lý do và giao lại nếu phiếu còn chưa giao. Nếu đã bấm **Buộc dừng** trong Android, mở lại app một lần để hệ điều hành tiếp tục nhận FCM.

Kafka consumer lưu tác vụ FCM cùng giao dịch với thông báo trong hộp thư. Worker kiểm tra phiên đăng nhập, cửa hàng và trạng thái đọc trước khi gửi tới Firebase Installation ID. Ứng dụng hiển thị bản xem trước của thông báo trong phiên đang mở và trong thông báo Android khi chạy nền. Chi tiết phiếu và quyền giao việc được tải lại bằng phiên hiện tại. Lỗi FCM tạm thời được thử lại trong 24 giờ.

## Kiểm thử và chuyển dữ liệu

- Chạy `npm test` trong services khi PostgreSQL, Redis và Kafka đang hoạt động. Test tạo và dọn schema, khóa Redis và topic Kafka tạm, dùng dịch vụ thư và worker mô phỏng. Các cổng 19380 đến 19389 cần trống.
- Chạy `node test/smoke.cjs <ảnh-bàn-phím> <ảnh-điện-thoại>` trong services khi demo và worker đang hoạt động. Lệnh tạo hai kết quả thật bằng tài khoản staff. Tải ảnh qua Gateway để xác nhận quyền.
- Chạy `flutter analyze` và `flutter test` trong app. Nhập [collection Postman](../services/Defect.postman_collection.json) vào môi trường thử cục bộ, đặt email và password rồi chạy lần lượt đăng nhập, xem phiên và truy vấn theo vai trò. Tránh chạy hàng loạt các thao tác thay đổi quyền hoặc gửi thư.
- Khi trình diễn, mở hai phiên trình duyệt riêng cho owner và staff. Tạo một lượt bằng staff, kiểm tra owner xem được, staff2 và owner2 không xem được. Dùng owner ngừng quyền staff và thử mở lại chi tiết từ phiên hiện có. Khôi phục và đối chiếu nhật ký.
- Với dữ liệu Spring Boot cũ, tạo bản sao lưu DB và ảnh, không gán ngầm cho cửa hàng đầu tiên. Đặt LEGACY_DATABASE_URL trỏ đến bản sao PostgreSQL V5 chỉ đọc. Tạo `services/.local/mapping.json` chứa mảng bản ghi dạng `{"kind":"phone","id":"UUID cũ","store":"UUID cửa hàng","account":"UUID người thực hiện"}`. Dùng kind keyboard cho bàn phím. Mỗi cặp người dùng và cửa hàng phải có bản ghi thành viên. Hồ sơ chưa xác định đủ thông tin nằm lại ở nguồn.
- Chạy `node legacy.cjs .local/mapping.json` trong services để kiểm tra rồi rollback. Khi số liệu và thư mục ảnh đã đối soát, thêm `--apply` để ghi trong một giao dịch. Công cụ đối chiếu ID ảnh worker, giữ liên kết ID cũ và từ chối ánh xạ mâu thuẫn. Công cụ không sao chép tệp ảnh. Cần khôi phục đúng thư mục ảnh tương ứng và kiểm tra URL bằng tài khoản từng vai trò. Không công khai API cũ khi quay lui.
