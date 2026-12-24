# Kế hoạch triển khai MVP chatbot tra cứu nội bộ

## 1. Mục tiêu và phạm vi

Nhân viên có thể tra cứu **nội quy công ty, quy trình làm việc, quy định áp dụng cho linh kiện, chính sách bảo hành và giá sửa chữa** ngay trong ứng dụng Flutter. Chủ cửa hàng quản lý nguồn dữ liệu bằng cách tải Word và Excel, kiểm tra bản xem trước rồi xác nhận áp dụng.

MVP gồm ba kiểu tra cứu **Tài liệu**, **Bảng giá** và **Cả hai**. Ví dụ, với câu hỏi “Thay pin iPhone 13 loại A bao nhiêu và bảo hành mấy tháng?”, ứng dụng hiển thị giá dự kiến tính từ bảng giá cùng điều khoản bảo hành trích từ tài liệu Word đã công bố.

| Hạng mục | Phạm vi MVP |
| --- | --- |
| Word `.docx` | Văn bản, tiêu đề, danh sách và bảng đơn giản có hàng tiêu đề. Tài liệu mới và phiên bản mới đều có bản xem trước. |
| Excel `.xlsx` | Một sheet theo mẫu, một dòng cho mỗi tổ hợp mẫu máy, dịch vụ và loại linh kiện. Xem trước thay đổi trước khi áp dụng. |
| Nhân viên | Thành viên đang hoạt động được tra cứu giá tham khảo và tài liệu đã công bố thuộc phạm vi của mình. |
| Chủ cửa hàng | Tải tệp, xem trước, công bố tài liệu, áp dụng giá và xem lịch sử cập nhật của cửa hàng. |
| Dữ liệu demo | Khoảng 8–12 tài liệu tiếng Việt và 20–30 dòng giá cho một nhóm dịch vụ điện thoại. |

Các hạng mục sau MVP gồm OCR, PDF, Word `.doc` cũ, Excel nhiều sheet, bảng có ô gộp phức tạp, đồng bộ kho tài liệu ngoài, phân quyền biên tập chi tiết và lịch sử hội thoại dài hạn. Giá trong MVP là **giá tham khảo để báo khách**. Nếu cần quản lý giá vốn, bổ sung dữ liệu và API riêng với quyền dành cho chủ cửa hàng.

## 2. Kiến trúc và điểm tích hợp

Đặt nghiệp vụ trong **Store Service của NestJS**. Dịch vụ này đã quản lý cửa hàng, vai trò `owner` và `staff`, cũng như trạng thái thành viên. Flutter gọi API qua Gateway. Store Service dùng Store PostgreSQL để lưu tài liệu, vector, bảng giá và lịch sử nhập. [Kiến trúc hiện tại](DEFECT_STORE.md#dịch-vụ-và-triển-khai) · [Store Service](../services/src/store.ts)

```mermaid
flowchart LR
    UI["Flutter · Quản lý nguồn và tra cứu"] --> GW["NestJS Gateway"]
    GW --> ST["Store Service · Xác thực và phân quyền"]
    ST --> IMPORT["Đọc tệp, xem trước và áp dụng"]
    ST --> SEARCH["Điều phối tra cứu"]
    IMPORT --> DB[("Store PostgreSQL + pgvector")]
    IMPORT --> EM["Gemini Embedding"]
    SEARCH --> DB
    SEARCH --> EM
    SEARCH --> GEN["Gemini · Sinh câu trả lời từ nguồn"]
```

- **PostgreSQL và pgvector.** Dùng image PostgreSQL 17 có `pgvector` cho Store DB và bật `CREATE EXTENSION IF NOT EXISTS vector` qua đường migration Store. Giữ nguyên major version và kiểm tra việc nâng cấp trên bản sao của volume hiện có trước khi chạy với dữ liệu thật. Với tập dữ liệu MVP, dùng tìm kiếm cosine chính xác sau khi lọc quyền và phiên bản. [Cấu hình Store DB](../services/compose.yaml) · [Cơ chế chạy migration](../services/src/common.ts) · [Tài liệu pgvector](https://github.com/pgvector/pgvector#getting-started)
- **Gemini.** Cấu hình ban đầu là `gemini-embedding-2`, 768 chiều, với cùng model và kích thước cho đoạn tài liệu và câu hỏi. Dùng model Gemini sinh văn bản riêng để viết câu trả lời có nguồn. NestJS giữ API key ở phía máy chủ. Repo đã có cấu hình Gemini cho worker kiểm tra bàn phím. Cần xác nhận API key, quyền truy cập model và hạn mức của môi trường triển khai trước khi chốt cấu hình. Khi đổi model embedding hoặc số chiều, lập lại chỉ mục trước khi chuyển truy vấn sang cấu hình mới. [Cấu hình môi trường mẫu](../services/.env.example) · [Tài liệu Gemini Embeddings](https://aistudio.google.com/docs/embeddings)
- **Tải tệp.** Đặt API dưới `/api/stores/:id/knowledge/`. Gateway hiện giới hạn request nhóm Store ở 32 KiB. Cần nâng giới hạn riêng cho hai route tải `multipart/form-data`, đồng thời kiểm tra lại giới hạn ở Store Service. Mức bắt đầu đề xuất là một tệp tối đa 5 MiB mỗi lần và tối đa 500 dòng giá mỗi tệp. Kiểm tra định dạng tệp, giới hạn kích thước sau giải nén và thử upload qua Gateway từ Flutter Web. [Gateway](../services/src/gateway.ts)
- **Dữ liệu gửi tới Gemini.** Chỉ đưa nội dung tài liệu được công ty cho phép sử dụng qua API vào luồng embedding. Khi tra cứu, gửi câu hỏi cần thiết và các đoạn đã qua kiểm tra quyền. Tiền trên thẻ giá được tính trong Store Service. Dùng nội quy và bảng giá mẫu cho demo. [Điều khoản dữ liệu Gemini API](https://aistudio.google.com/docs/terms#data-use-paid)

## 3. Mô hình dữ liệu

| Bảng đề xuất | Trường chính và mục đích |
| --- | --- |
| `knowledge_documents` | `id`, `store_id`, `title`, `category`, `visibility`, `current_version_id`. Đại diện cho một tài liệu qua nhiều phiên bản. `visibility` hỗ trợ `staff` và `owner_only`. |
| `knowledge_document_versions` | `id`, `document_id`, `version_no`, `source_filename`, `extracted_content`, `base_version_id`, `status`, `created_by`, `published_at`. Giữ nội dung đã trích, thông tin phiên bản và trạng thái lập chỉ mục. |
| `knowledge_chunks` | `id`, `version_id`, `section_path`, `position`, `content`, `embedding`. Lưu đoạn văn, mục nguồn và vector. Có khóa duy nhất theo phiên bản và vị trí để hỗ trợ thử lại. |
| `repair_price_imports` | `id`, `store_id`, `source_filename`, `effective_from`, `status`, `preview_rows`, `validation_errors`, `created_by`, `applied_at`. Lưu dữ liệu đã chuẩn hóa, kết quả xem trước và lịch sử áp dụng theo đợt. |
| `repair_price_items` | `id`, `store_id`, `device_model_code`, `service_code`, `part_grade_code`, `part_price_vnd`, `labor_price_vnd`, `effective_from`, `effective_to`, `import_id`. Lưu lịch sử giá theo khoảng hiệu lực. |

**Quy tắc nhất quán dữ liệu**

- Mỗi tài liệu có tối đa một phiên bản hiện hành. Khi công bố, backend khóa tài liệu, kiểm tra phiên bản gốc và cập nhật con trỏ phiên bản trong cùng giao dịch. Nếu đã có người công bố bản khác, chủ cửa hàng phải xem lại phiên bản đang áp dụng trước khi công bố.
- Một giá được định danh theo `store_id + device_model_code + service_code + part_grade_code`. Các khoảng hiệu lực của cùng khóa không chồng lấn. Ngày bắt đầu được tính vào khoảng hiệu lực, ngày kết thúc được loại ra khỏi khoảng. Dùng ngày theo múi giờ cửa hàng, mặc định `Asia/Ho_Chi_Minh` cho MVP.
- Giá linh kiện và tiền công là số nguyên VND không âm. Khi xem trước Excel, ghi lại mức giá dùng để so sánh. Khi xác nhận, đối chiếu lại các mức này trong giao dịch và yêu cầu xem trước lại nếu dữ liệu đã thay đổi.
- MVP lưu tên tệp và dữ liệu trích xuất để xem lại lịch sử. Màn hình lịch sử mở nội dung đã lưu theo phiên bản hoặc đợt nhập, không cần kho tải lại tệp gốc.

## 4. Word · Tải lên, xem trước và công bố

1. **Chọn tài liệu.** Chủ cửa hàng tạo tài liệu mới và chọn nhóm nội dung hoặc mở tài liệu hiện có rồi bấm **Tải phiên bản mới**. Backend gắn lần tải với mã tài liệu và phiên bản hiện hành tại thời điểm tải. Tên tệp giúp nhận biết nguồn trong lịch sử.
2. **Tạo bản xem trước.** Store Service trích nội dung theo cấu trúc Word và lưu phiên bản nháp. Với bảng đơn giản, lặp tiêu đề cột khi chuyển từng hàng sang văn bản để giữ liên hệ giữa loại linh kiện, điều kiện áp dụng và ngoại lệ. Flutter hiển thị văn bản theo từng mục, nội dung bảng và cảnh báo nếu có ảnh hoặc cấu trúc ngoài phạm vi đọc. Tệp không trích được nội dung hiển thị lỗi ngay ở bước này.
3. **Xác nhận công bố.** Backend chuyển bản nháp sang **Đang lập chỉ mục** và trả trạng thái để Flutter theo dõi. Một tác vụ nền trong Store Service đọc trạng thái từ PostgreSQL, chia đoạn theo mục và gọi Gemini Embedding. Lưu kết quả theo mã phiên bản để có thể thử lại sau lỗi hoặc khởi động lại. MVP dùng PostgreSQL để theo dõi tác vụ.
4. **Kích hoạt.** Khi toàn bộ đoạn đã có embedding, backend kiểm tra lại quyền người yêu cầu và phiên bản gốc, rồi cập nhật phiên bản hiện hành trong một giao dịch. Bản trước chuyển sang lịch sử. Nếu Gemini lỗi hoặc hết hạn mức, phiên bản mới hiển thị **Lỗi lập chỉ mục** và chủ cửa hàng có thể bấm **Thử lại**. Nhân viên vẫn tra được phiên bản cũ trong lúc chờ.

Trạng thái hiển thị cho chủ cửa hàng gồm **Nháp**, **Đang lập chỉ mục**, **Đã công bố**, **Lỗi lập chỉ mục** và **Lịch sử**. Yêu cầu công bố lặp cho cùng phiên bản trả lại trạng thái hiện có.

## 5. Excel · Tải lên, xem thay đổi và áp dụng giá

Mẫu Excel có một sheet **BangGia** với các cột sau. Có thể nạp sẵn danh mục mã mẫu máy, dịch vụ và loại linh kiện cho nhóm dữ liệu demo. Ô tiền dùng giá trị số nguyên trực tiếp.

| Mã mẫu máy | Mã dịch vụ | Mã loại linh kiện | Giá linh kiện (VND) | Tiền công (VND) |
| --- | --- | --- | ---: | ---: |
| `IPHONE_13` | `THAY_PIN` | `LOAI_A` | 450000 | 100000 |

1. **Tải tệp và chọn ngày áp dụng.** Chủ cửa hàng tải một tệp theo mẫu và chọn ngày có hiệu lực cho cả đợt. MVP cho phép ngày hiện tại hoặc tương lai. Nếu khóa giá đã có lịch thay đổi từ thời điểm bằng hoặc sau ngày đã chọn, bản xem trước hiển thị xung đột để chủ cửa hàng điều chỉnh ngày.
2. **Kiểm tra và xem trước.** Backend kiểm tra sheet, các cột bắt buộc, mã danh mục, giá, công thức trong ô tiền và dòng trùng. Hiển thị số dòng Excel, lỗi cụ thể và mức giá cũ/mới cho các dòng thay đổi. Phân loại dòng thành **Thêm mới**, **Thay đổi**, **Giữ nguyên** hoặc **Có lỗi**. Khi có lỗi, sửa tệp và tải lại để tạo bản xem trước mới.
3. **Xác nhận áp dụng.** Backend kiểm tra lại quyền, ngày hiệu lực và dữ liệu so sánh. Trong một giao dịch, kết thúc hiệu lực mức cũ và tạo mức mới cho các khóa có thay đổi. Nếu bất kỳ dòng nào không thể áp dụng, hoàn tác toàn bộ đợt. Xác nhận lại đợt đã áp dụng trả về kết quả cũ.
4. **Tra cứu sau khi áp dụng.** Backend tự chọn mức có hiệu lực tại ngày tra cứu. Ví dụ, một mức giá bắt đầu từ ngày mai chỉ xuất hiện từ ngày mai. Các dòng giữ nguyên hoặc vắng mặt trong Excel giữ mức giá và lịch hiện có. Lịch sử ghi người áp dụng, ngày hiệu lực và số dòng đã thay đổi.

## 6. Luồng tra cứu của nhân viên

| Chế độ | Xử lý | Hiển thị |
| --- | --- | --- |
| **Tài liệu** | Xác thực thành viên. Tạo vector câu hỏi, lọc theo cửa hàng, phạm vi đọc và phiên bản hiện hành, rồi lấy các đoạn phù hợp cho Gemini. | Câu trả lời tiếng Việt kèm tên tài liệu, phiên bản và mục nguồn. Nếu thiếu căn cứ, hiển thị thông báo chưa tìm thấy quy định phù hợp. |
| **Bảng giá** | Xác định mẫu máy, dịch vụ và loại linh kiện qua lựa chọn hoặc đối chiếu danh mục. Khi thiếu thông tin hoặc có nhiều kết quả, hiện lựa chọn để nhân viên xác nhận. Tra SQL theo ngày hiệu lực và cộng tiền linh kiện với tiền công trong backend. | Thẻ chi phí dự kiến có từng khoản, tổng tiền và ngày hiệu lực. Báo rõ khi chưa có dòng giá phù hợp. |
| **Cả hai** | Dùng thông tin đã xác nhận về dịch vụ và linh kiện để tra điều khoản, đồng thời tra giá theo mã danh mục. | Hiện thẻ giá và câu trả lời có trích nguồn. Nếu một phần thiếu dữ liệu hoặc Gemini tạm lỗi, vẫn hiện phần tra cứu thành công. |

Backend xác minh mã đoạn trích dẫn thuộc tập kết quả hợp lệ trước khi trả về và kiểm tra lại quyền khi người dùng mở nguồn. Nội dung trích từ tệp được xử lý như dữ liệu tham khảo của mô hình. Phần sinh câu trả lời không có quyền gọi SQL hay thay đổi dữ liệu.

## 7. API dự kiến

Các đường dẫn bên dưới dùng tiền tố `/api/stores/:id/knowledge`.

| Endpoint | Vai trò và kết quả chính |
| --- | --- |
| `POST /documents/:documentId/versions` | Chủ cửa hàng tải Word vào một hồ sơ tài liệu đã tạo. Trả mã bản nháp, nội dung xem trước và cảnh báo. |
| `POST /documents/:documentId/versions/:versionId/publish` | Chủ cửa hàng xác nhận công bố hoặc thử lại phiên bản lỗi. Trả trạng thái lập chỉ mục. |
| `GET /documents/:documentId/versions/:versionId` | Chủ cửa hàng xem bản nháp và lịch sử. Nhân viên mở nguồn đã công bố khi có quyền. |
| `POST /price-imports` | Chủ cửa hàng tải Excel và gửi ngày hiệu lực. Trả mã đợt nhập, chênh lệch và lỗi theo dòng. |
| `POST /price-imports/:importId/apply` | Chủ cửa hàng xác nhận áp dụng một đợt nhập đã xem trước. |
| `POST /ask` | Thành viên đang hoạt động gửi chế độ tra cứu, câu hỏi và lựa chọn đã xác nhận. Nhận câu trả lời, nguồn, thẻ giá hoặc nội dung cần bổ sung. |

Ở mức triển khai, bổ sung API tạo hồ sơ tài liệu và danh sách tài liệu, phiên bản, đợt nhập để phục vụ các màn hình quản lý. Store Service lấy tư cách thành viên từ phiên đăng nhập và dữ liệu cửa hàng ở mỗi thao tác. Có thể dùng nhật ký Store hiện có để ghi sự kiện công bố tài liệu và áp dụng giá.

## 8. Thứ tự triển khai và tiêu chí nghiệm thu

| Mốc | Công việc | Nghiệm thu |
| --- | --- | --- |
| **1. Xác nhận tích hợp và chuẩn bị dữ liệu** | Kiểm tra Store DB có thể bật `pgvector`, chạy thử một yêu cầu embedding và một yêu cầu sinh văn bản từ NestJS với dữ liệu mẫu, chốt mẫu Excel và bộ Word. Tạo migration và đường tải tệp qua Gateway. | Flutter Web tải được hai loại tệp mẫu qua Gateway. Các route khác giữ giới hạn hiện tại. Kiểm thử được quyền `owner` và `staff`. |
| **2. Hoàn tất Excel và tra giá** | Làm kiểm tra tệp, bản xem trước, giao dịch áp dụng, lịch sử đợt nhập và API tra giá. | Tệp hợp lệ áp dụng đúng các dòng thay đổi. Tệp lỗi không cập nhật giá. Giá tương lai chỉ có hiệu lực đúng ngày. Gửi lại cùng một yêu cầu không tạo thêm dòng giá. |
| **3. Hoàn tất Word và RAG** | Trích nội dung Word, xem trước theo mục, xử lý embedding nền, công bố phiên bản và trả lời có nguồn. | Điều khoản trong bảng được tìm đúng. Bản nháp không xuất hiện trong kết quả. Gemini lỗi khi lập chỉ mục vẫn giữ bản cũ phục vụ. Công bố thành công thì câu hỏi mới dùng bản mới. |
| **4. Hoàn thiện Flutter và nghiệm thu** | Làm màn quản lý nguồn, tra cứu ba chế độ, mở liên kết trích dẫn và kiểm thử qua API lẫn giao diện. | Nhân viên tra được nội quy, giá và câu hỏi kết hợp. Thành viên khác cửa hàng hoặc đã bị thu hồi quyền bị chặn cả khi hỏi lẫn khi mở nguồn. |

### Bộ kiểm thử và kịch bản demo

- Chuẩn bị khoảng **30 câu hỏi tiếng Việt**, gồm câu hỏi nội quy, điều khoản linh kiện trong bảng, giá, câu hỏi kết hợp và câu không có nguồn. Ghi lại đáp án hoặc mục nguồn mong đợi, đo tỷ lệ tìm đúng mục và tỷ lệ trả lời bám nguồn. Các ca bảng giá phải khớp từng khoản với bản ghi đang hiệu lực.
- Kiểm thử Excel thiếu cột, mã không hợp lệ, dòng trùng, ngày hiệu lực tương lai và bản xem trước đã cũ. Kiểm thử Word có bảng, lỗi Gemini khi công bố, thử lại và công bố đồng thời. Kiểm thử cả API và màn Flutter theo từng vai trò. Có thể dùng Postman CLI cho các ca gọi qua Gateway.
- Khi bảo vệ, dùng một phiên **chủ cửa hàng** và một phiên **nhân viên**. Cho nhân viên hỏi giá thay pin kèm bảo hành. Chủ cửa hàng tải Word mới và Excel có giá thay đổi, xem trước rồi công bố hoặc áp dụng. Nhân viên hỏi lại để đối chiếu mục bảo hành, phiên bản, giá và ngày hiệu lực với dữ liệu vừa cập nhật.
