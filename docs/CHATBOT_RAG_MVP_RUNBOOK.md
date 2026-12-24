# QLDAPM – Chatbot tra cứu nội bộ (MVP)

Thiết kế: [KE_HOACH_MVP_CHATBOT_RAG.md](KE_HOACH_MVP_CHATBOT_RAG.md). Tính năng này dành cho cửa hàng trong Defect Retrieval, không thay đổi luồng nhận diện ảnh/kiểm tra bàn phím.

## Chạy và thử

1. Dùng tài khoản thử **chủ cửa hàng** và **nhân viên** đã được thêm đúng cửa hàng. Từ **Tổng quan → Tra cứu nội bộ**, chủ cửa hàng mở **Quản lý nguồn**.
2. Mở mục **Bảng giá** để xem lịch sử nhập. Để nhập mới, bấm **Nhập Excel**, chọn tệp mẫu rồi bấm **Xem trước**. Ngày hiệu lực mặc định là hôm nay theo giờ Việt Nam. Nếu muốn hẹn ngày khác, chọn **Đổi ngày hiệu lực** trước khi xem trước. Kiểm tra chi tiết và bấm **Áp dụng bảng giá**. Sheet `BangGia` dùng năm cột là **Mã mẫu máy, Mã dịch vụ, Mã loại linh kiện, Giá linh kiện (VND), Tiền công (VND)**.
3. Chọn **Tạo tài liệu** → chọn phạm vi đọc → bấm **Tải phiên bản Word** cạnh tài liệu → kiểm tra nội dung/bảng → **Công bố**. Mở lịch sử để kiểm tra nếu xử lý còn chạy. Word phải là `.docx`, dùng heading và bảng đơn giản có hàng tên cột. Ảnh và bảng phức tạp không được dùng làm căn cứ.
4. Dùng tài khoản nhân viên hỏi **“Thay pin iPhone 13 loại A bao nhiêu và bảo hành thế nào?”** trong chế độ **Cả hai**. Mẫu giá `IPHONE_13 / THAY_PIN / LOAI_A` trả **450.000 + 100.000 = 550.000 VND**. Thời hạn bảo hành chỉ xuất hiện nếu Word đã công bố và có nguồn được xác minh. Chọn kết quả dẫn nguồn để mở tài liệu. Giá là giá tham khảo, không phải giá vốn.
5. Mở chế độ **Tài liệu** và **Bảng giá** riêng để kiểm tra. Câu hỏi giá mơ hồ yêu cầu chọn mã. Không có đủ căn cứ thì không có câu trả lời tài liệu. Nếu Gemini lỗi nhánh tài liệu, giá hợp lệ vẫn hiển thị.

Với bảng giá sửa chữa trọn gói, có thể dùng sheet **BangGia** gồm ba cột **Mẫu điện thoại, Loại sửa chữa, Giá trọn gói (VND)**. Giá trọn gói bao gồm tiền công. Nếu đặt danh mục riêng qua **KNOWLEDGE_CATALOG_JSON**, khai báo các mẫu máy cần nhập và thêm **TRON_GOI** vào danh mục loại linh kiện. Khi cùng mẫu máy và dịch vụ có nhiều mức giá, người dùng chọn mục **Trọn gói** để tra bảng này.

Trong `services`, chạy `node test/knowledge-demo-files.cjs` để tạo 10 tệp Word cho 9 tài liệu cùng một bảng Excel có 24 dòng tại `.local/knowledge-demo`. Tất cả là dữ liệu tổng hợp. Tạo một hồ sơ **Chính sách bảo hành** cho cả hai tệp `quy-dinh-bao-hanh-v1.docx` và `quy-dinh-bao-hanh-v2.docx`. Đợi bản 1 công bố xong rồi tải bản 2 vào cùng hồ sơ để quan sát thời hạn thay pin loại A đổi từ 6 lên 12 tháng. Tên và nhóm của 8 hồ sơ còn lại nằm trong [dữ liệu mẫu](../services/test/knowledge-demo.cjs).

Khi hỏi giá thiếu trường, chọn tổ hợp phù hợp hoặc bấm **Xem thêm lựa chọn**. Với danh mục mặc định, câu hỏi về iPhone 13 mini hoặc 13 Pro Max phải báo thiếu giá cho phiên bản máy. Mở một đợt đã áp dụng để đối chiếu người thực hiện, giờ Việt Nam, số dòng thay đổi và từng khoản cũ/mới.

## Cấu hình môi trường

- `services/.env.example` mô tả các biến, không thay đổi các khóa hoặc giới hạn có sẵn.
- Mặc định `KNOWLEDGE_PROVIDER=off`. Tra giá SQL vẫn chạy. Muốn lập chỉ mục hoặc tra tài liệu, sau khi được phép dùng dữ liệu, đặt `KNOWLEDGE_PROVIDER=gemini`, cấu hình khóa riêng qua `KNOWLEDGE_GEMINI_API_KEY` và xác minh riêng quota/quyền model trên môi trường dùng để demo. Các biến model mặc định ghi trong tệp mẫu. Không đưa khóa vào mã hoặc Flutter. Không gửi tài liệu nội bộ thật nếu chưa được phép.
- Lần khởi động Store sẽ chạy migration `services/migrations/knowledge.sql`. Truy xuất mặc định dùng cosine chính xác trên vector 768 chiều trong PostgreSQL 17, sau khi đã lọc quyền. Store dùng image `pgvector/pgvector:pg17` và tự tạo extension `vector` khi khởi động. Không chạy `down -v` trên dữ liệu dùng thật.
- Giữ cùng embedding model/chiều cho đoạn văn và câu hỏi. Phiên bản dùng cấu hình embedding cũ sẽ không tham gia tìm kiếm với cấu hình mới; hãy công bố bản đã lập chỉ mục bằng cấu hình mới trước khi phục vụ.
- Gateway chỉ nâng mức nhận ở hai route multipart; mỗi tệp tối đa 5 MiB. Excel tối đa 500 dòng. API giá giới hạn theo SQL và không dùng giá do model sinh.
- Khi lỗi đánh chỉ mục, bản đã công bố tiếp tục phục vụ. Nhánh tài liệu chỉ hiển thị trích dẫn nguyên văn mà server đã đối chiếu và còn quyền đọc tại thời điểm trả kết quả.

## Kiểm thử

Trong `services`:

```powershell
npm run build
node --test test/knowledge.test.cjs
node test/knowledge-local-e2e.cjs
```

E2E tự tạo PostgreSQL Docker riêng với mật khẩu sinh ngẫu nhiên và cổng localhost, chạy Gateway/Store thật, dùng fixture danh tính và phản hồi Gemini cục bộ. Không dùng cơ sở dữ liệu của dự án đang chạy.

Trong `app`:

```powershell
flutter analyze --no-pub lib/knowledge.dart lib/workspace.dart test/knowledge_test.dart
flutter test --no-pub
flutter build web --no-pub --no-web-resources-cdn --output=build/rag-qa-web
```

Smoke trình duyệt tùy chọn: sau khi build Web ở trên, cài `playwright-core` vào `services/.local/rag-browser`, có Chrome trên Windows, rồi chạy `node test/knowledge-local-e2e.cjs --web` trong `services`. Tùy chọn `KNOWLEDGE_CHROME` trỏ tới file thực thi Chrome nếu khác vị trí mặc định. Tất cả đăng nhập/tài liệu/giá trong fixture là tổng hợp.

### Kiểm thử với Gemini thật

Trong `services`, sau khi build backend, chạy các lệnh dưới đây để kiểm thử trên PostgreSQL 17 có pgvector. Bộ kiểm thử dùng image có sẵn trên máy.

```powershell
node test/knowledge-local-e2e.cjs --live
```

Thêm `--web` sau `--live` để chạy tiếp Chrome với cùng dữ liệu và Gemini thật. Cần bản Web và Playwright như ở trên. Chế độ `--live` đọc `KNOWLEDGE_GEMINI_API_KEY` hoặc dùng `GEMINI_API_KEY` dự phòng từ môi trường hay `services/.env`. Lượt chạy này sử dụng quota Gemini. Chỉ dữ liệu demo, câu hỏi mẫu và các đoạn đủ quyền được dùng để gọi model. Store chạy với tài khoản thử trong cơ sở dữ liệu tạm, container được dừng khi hoàn tất.

[Bộ đánh giá](../services/test/knowledge-live.cjs) nạp bảng giá, công bố 10 phiên bản rồi gửi 30 câu tiếng Việt qua Gateway bằng 3 tài khoản nhân viên thử nghiệm. Kết quả từng câu cùng p50 và p95 tính theo mili giây của API hỏi đáp được ghi tại `.local/knowledge-live.json`. Thời gian lập chỉ mục và mở nguồn được đo ngoài khoảng thời gian hỏi đáp.

| Nhóm | Số câu | Điều kiện đạt |
| --- | ---: | --- |
| Tài liệu | 8 | Đúng tài liệu, phiên bản, mục và chi tiết yêu cầu. Từng trích dẫn phải có trong nguồn mở lại bằng quyền nhân viên. |
| Giá | 8 | Đúng tổ hợp, giá linh kiện, tiền công, tổng và ngày hiệu lực. |
| Cả hai | 6 | Đạt đồng thời tiêu chí tài liệu và giá. |
| Mơ hồ | 4 | Hỏi lại đúng trường còn thiếu, có gợi ý và chưa báo giá. |
| Thiếu căn cứ | 4 | Trả `not_found`, không kèm đáp án hoặc trích dẫn. |

Bộ kiểm thử tự động yêu cầu đủ 30 câu đạt. Giữ lại báo cáo của mỗi lượt nếu cần so sánh nhiều lần. Dùng thêm câu hỏi độc lập của cửa hàng để đánh giá khả năng áp dụng thực tế.
