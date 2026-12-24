# Android và đăng nhập Google

## Kiểm thử thực tế

Máy ảo Pixel 9, Android 17, emulator-5556 đã chạy bài kiểm thử tích hợp bằng tài khoản demo trên Gateway và PostgreSQL thật.

- Chủ cửa hàng đăng nhập, mở thành viên, kiểm tra trường bắt buộc của thao tác thêm nhân viên và mở nhật ký.
- Nhân viên đăng nhập, khôi phục phiên lưu trên thiết bị và xem lịch sử thuộc phạm vi của mình.
- Nhân viên bị từ chối khi gọi API quản trị, chi tiết và ảnh kiểm tra của đồng nghiệp.
- Thu hồi quyền khi phiên đang hoạt động đưa app về trạng thái chờ cấp quyền. Khôi phục quyền mở lại không gian cửa hàng.
- Quản trị hệ thống xem danh sách và biểu mẫu tạo cửa hàng, bị từ chối xem dữ liệu kiểm tra.
- Mọi thay đổi thu hồi trong bài kiểm thử được khôi phục trong khối finally.

Bài kiểm thử nằm trong app/integration_test/android_roles_test.dart. Cần mật khẩu demo qua dart-define-from-file với trường DEFECT_QA_OWNER_PASSWORD. Tệp cấu hình cục bộ đang có trong services/.local/android-fixture.json và bị loại khỏi Git.

Các phép kiểm thư Brevo đã dừng theo yêu cầu. Bài kiểm thử OTP nằm trong store_auth_test.dart cần hộp thư và cầu nối cục bộ riêng. Kết quả kiểm thử OTP trước đây chưa đạt toàn bộ luồng giao diện.

## Google trên Android

App có nút Tiếp tục với Google trên Android. SDK Google nhận ID token và chuyển tới POST /api/auth/google. Backend dùng google-auth-library để kiểm tra chữ ký, audience, issuer và thời hạn. Email phải được Google xác minh.

Danh tính được lưu bằng google_subject duy nhất. Tài khoản mới chờ chủ cửa hàng thêm theo email. Nếu email Gmail hoặc Google Workspace đã tồn tại, backend gắn danh tính Google vào tài khoản đó và giữ nguyên cửa hàng. Với email nhà cung cấp khác đã tồn tại, app yêu cầu đăng nhập bằng email và mật khẩu. Thay đổi này tránh tự động ghép một địa chỉ email mà Google không quản lý. Tài khoản chỉ có Google có thể tạo mật khẩu bằng quy trình Quên mật khẩu.

GET /api/auth/providers trả serverClientId công khai. Identity đọc GOOGLE_SERVER_CLIENT_ID trong services/.env. Cấu hình hiện tại tham khảo web client ID từ môi trường LocCoc. Để vận hành độc lập có thể thay bằng web OAuth client của dự án Google dành cho Defect.

Trong cùng dự án Google Cloud với web client ID, cần đăng ký OAuth client kiểu Android có các thông tin của bản debug hiện tại.

| Trường | Giá trị |
|---|---|
| Package name | com.cosmetic.inspection.cosmetic_inspector |
| SHA-1 | 72:7B:ED:DB:58:AB:A6:93:81:B4:AC:5C:CA:89:71:7D:66:5A:D1:D5 |
| SHA-256 | 2F:E4:48:A5:F8:B2:BE:DE:70:0B:F9:51:FE:28:D4:49:01:7B:D4:CA:55:07:0A:91:9E:1E:39:72:0E:F1:48:05 |

Khi thử bằng tài khoản Google đã lưu trên Pixel 9, màn hình chọn tài khoản mở được. Google Play Services trả lỗi thực tế vào 14:15 ngày 21/12/2026 rằng ứng dụng Android chưa đăng ký OAuth2.0 và yêu cầu kiểm tra package name cùng SHA-1. Tệp google-services.json của LocCoc khai báo package com.example.mobile_app. Defect dùng package trong bảng trên. Cần tạo thêm OAuth client Android cho Defect tại [Google Auth Platform](https://console.cloud.google.com/auth/clients?project=loccoc-5305b). Client ID trong .env không chứa quyền quản trị Google Cloud để tự thêm đăng ký này.

Bản release dùng chứng thư ký riêng nên cần đăng ký fingerprint tương ứng. Việc đăng nhập tài khoản Google thực cần cấu hình OAuth cho package này và thao tác chọn tài khoản trong giao diện Google. Phiên kiểm thử backend thay bộ xác minh Google bằng dữ liệu kiểm soát trong tiến trình test riêng. Điều đó kiểm chứng quy tắc tạo tài khoản, liên kết và phân quyền. Nó chưa xác nhận đăng nhập Google đầu cuối bằng tài khoản thực.

Nút Google hiện được tích hợp cho Android. Giao diện web tiếp tục dùng email và mật khẩu.

Tham chiếu cách cấu hình và kiểm tra token từ [Google Sign-In Android](https://pub.dev/packages/google_sign_in_android) và [xác thực ID token trên backend](https://developers.google.com/identity/sign-in/android/backend-auth).
