# Kế hoạch triển khai quản lý công việc kiểm tra ngoại quan

Mục tiêu đồ án là giúp chủ cửa hàng giao việc, theo dõi hạn và duyệt kết quả kiểm tra điện thoại hoặc bàn phím. Nhân viên thực hiện trên luồng chụp ảnh hiện có, ghi kết luận ngoại quan và nộp duyệt. Mỗi công việc có một thiết bị và một nhân viên phụ trách tại một thời điểm.

## Mã nguồn dùng làm nền

| Thành phần hiện tại | Giữ lại và nối thêm |
|---|---|
| [Identity](../services/src/identity.ts), [Store](../services/src/store.ts), [quản lý cửa hàng trên Flutter](../app/lib/management.dart) | Dùng lại phiên đăng nhập, vai trò, danh sách thành viên, thu hồi quyền và nhật ký cửa hàng. Bổ sung kiểm tra nội bộ để xác nhận người được giao là nhân viên đang hoạt động cùng cửa hàng. |
| [Gateway](../services/src/gateway.ts), [khởi động NestJS](../services/src/main.ts) | Giữ cách định tuyến và xác thực hiện tại. Đăng ký các nhóm API công việc và thông báo trong dịch vụ Inspection. |
| [Inspection API](../services/src/inspection.ts), [mô hình DB](../services/migrations/inspection.sql) | Dùng lại lưu kết quả, phiên chụp hai mặt, lịch sử và tuyến tải ảnh. Bổ sung liên kết đợt kiểm tra với công việc, duyệt và thống kê tiến độ. |
| [Luồng điện thoại](../app/lib/features/inspection/), [luồng bàn phím](../app/lib/features/keyboard_inspection/), [hai worker Python](../image-processing/) | Dùng lại chụp/chọn ảnh, phân tích và hiển thị kết quả. Flutter truyền ngữ cảnh công việc nếu mở từ chi tiết công việc. Kết luận của nhân viên được nhập ở màn chi tiết. |
| [Workspace](../app/lib/workspace.dart), [Session](../app/lib/core/services/session.dart) | Dùng lại khung giao diện và HTTP client. Thêm mục Công việc, chuyển Danh sách/Lịch trong mục này, biểu tượng Thông báo và số liệu công việc ở Tổng quan. |

[README](../README.md) xác định Flutter, NestJS và worker Python là luồng hiện hành. Tại thời điểm lập kế hoạch, `services/` và một số tệp Flutter của luồng này đang có thay đổi cục bộ chưa được Git theo dõi. Mốc đầu tiên cần xác lập bản chạy nền từ workspace hiện tại.

## Kết quả triển khai mốc 0 và 1

- Bản nền dựa trên HEAD `416fd82bbbda21e377d017d2afe9b75bf7a1b0d7` cùng các thay đổi cục bộ trước mốc 1. Bản ZIP cục bộ `defect-baseline-20261221-153517.zip` ở thư mục cha repository chứa phần mã chênh lệch và danh sách tệp đã xóa. Cần kết hợp với HEAD trên khi phục hồi mã.
- Trước khi sửa, 12 kiểm thử backend và 47 kiểm thử Flutter đạt. Smoke test đã gửi một ảnh điện thoại và một ảnh bàn phím bằng tài khoản demo tới worker thật, sau đó tải lại cả hai ảnh kết quả thành công.
- Ở mục **Công việc**, chủ chọn tên và loại thiết bị, lịch bắt đầu, hạn, ưu tiên và nhân viên đang hoạt động. Chủ có thể mở chi tiết để đổi người hoặc lịch. Nhân viên xem danh sách và chi tiết việc đang được giao. Mỗi lần đổi người tạo một đợt mới. API lưu thay đổi và sự kiện trong cùng giao dịch.
- API hiện có gồm `POST /api/tasks`, `GET /api/tasks`, `GET /api/tasks/:id` và `PATCH /api/tasks/:id`. PATCH nhận người phụ trách, ưu tiên, hai mốc thời gian và phiên bản từ màn chi tiết. Truy vấn theo khoảng ngày và bộ lọc sẽ được thêm cùng màn lịch.
- Kiểm thử sau mốc 1 gồm `npm test` trong `services` (13 kiểm thử) và `flutter test --no-pub` trong `app` (47 kiểm thử). Bản web đã build. Khi backend demo đang chạy bản cũ, cần khởi động lại nhóm NestJS để Gateway nạp tuyến `tasks` và Inspection áp dụng migration. Backend demo dùng `node scripts.cjs start-demo` trong `services` khi PostgreSQL và worker đã chạy.

## Kết quả triển khai mốc 2

- Nhân viên mở chi tiết công việc và chọn kiểm tra. `POST /api/tasks/:id/start` xác nhận đợt hiện tại, chuyển sang Đang thực hiện và ghi một sự kiện bắt đầu. Hai API phân tích nhận thêm trường multipart `roundId`. Khi chụp từ công việc, tên thiết bị được lấy từ công việc trên máy chủ.
- Sau khi phân tích, màn chi tiết tải lại ảnh thu nhỏ và kết quả theo đợt. Chạm vào một ảnh để xem kết quả đầy đủ. Hai mặt điện thoại giữ chung mã phiên. Lượt chụp độc lập tiếp tục được lưu với `round_id` trống.
- Đổi nhân viên tạo đợt mới và chuyển về Được giao. Chủ xem được các đợt đã lưu. Nhân viên chỉ xem được ảnh mình thực hiện trong công việc đang được giao. API kiểm tra quyền cho danh sách, lịch sử, tổng quan, kết quả và ảnh. Khi worker trả về, Inspection khóa dòng công việc và xác nhận lại đợt trước lúc lưu.
- Kiểm thử trên PostgreSQL bao gồm giao lại giữa lúc phân tích và giao về người ban đầu. Kiểm thử Flutter mở cả hai luồng từ chi tiết công việc. Kiểm tra với worker thật đã lưu, mở lại kết quả và tải được ảnh bàn phím cùng hai mặt điện thoại trong cơ sở dữ liệu thử tách biệt bằng schema.

## Kết quả triển khai mốc 3

- Nhân viên đang phụ trách chọn ảnh, ghi kết luận và ghi chú ở chi tiết công việc. Điện thoại cần mặt trước và mặt sau của cùng phiên trong đợt hiện tại. Bàn phím cần một ảnh hợp lệ. Sau khi nộp, công việc chuyển sang Chờ duyệt.
- Chủ cửa hàng đọc bản nộp, mở từng ảnh đã chọn và duyệt hoàn thành hoặc yêu cầu kiểm tra lại với lý do. Khi trả lại, hệ thống mở đợt mới. Mỗi bản nộp giữ danh tính người nộp, thời điểm, kết luận, ghi chú và tham chiếu đúng ảnh. Quyết định của chủ được lưu ở bản ghi riêng.
- API `POST /api/tasks/:id/actions` nhận `submit`, `approve` hoặc `rework`, cùng `roundId` và `version`. API đối chiếu vai trò và cửa hàng từ phiên, khóa công việc và kiểm tra đợt trước khi ghi cùng giao dịch. Ảnh AI về muộn, yêu cầu duyệt lặp và bản nộp dùng ảnh từ đợt cũ đều bị từ chối.
- 15 kiểm thử backend và 50 kiểm thử Flutter đạt. Bản demo đã đi qua hai đợt kiểm tra bàn phím bằng worker thật, từ nộp lần đầu, yêu cầu kiểm tra lại đến duyệt hoàn thành. Cả hai ảnh minh chứng mở lại được sau khi duyệt.

## Kết quả triển khai mốc 4

- Trong **Công việc → Lịch tuần**, tuần từ thứ Hai đến Chủ nhật dùng giờ Việt Nam. Công việc được hiển thị một lần vào ngày bắt đầu, hoặc ở thứ Hai nếu đã bắt đầu từ tuần trước và còn kéo dài sang tuần này. Chủ xem lịch cửa hàng, nhân viên xem lịch được giao. API là `GET /api/tasks?week=YYYY-MM-DD` với ngày thứ Hai.
- Chuông hiển thị số thông báo chưa đọc. Mở thông báo sẽ đánh dấu đã đọc và tải chi tiết công việc với quyền hiện tại. Đổi lịch/giao lại thay thế thông báo lịch cũ. Khi giao lại, người cũ mất quyền đọc và cập nhật các thông báo của công việc. Chủ nhận bản nộp chờ duyệt. Nhân viên nhận quyết định duyệt hoặc yêu cầu làm lại.
- Inspection rà ngay khi khởi động và mỗi 30 giây. Trong vòng 30 phút trước hạn, nhân viên nhận một lời nhắc. Khi đến hạn và việc vẫn cần nhân viên xử lý, lời nhắc quá hạn thay thế lời nhắc sắp đến hạn. Việc chờ chủ duyệt hoặc đã hoàn thành không còn hiện nhắc hạn cho nhân viên.
- Tiến trình rà khóa dòng công việc và ghi theo khóa duy nhất ở PostgreSQL. Đổi người hoặc đổi hạn mở một chu kỳ nhắc mới. Chỉ dời giờ bắt đầu sẽ phát thông báo đổi lịch nhưng giữ chu kỳ nhắc hạn. Đổi mức ưu tiên hoặc bấm lưu lại cùng giá trị không phát lại lời nhắc.
- Kiểm thử bao gồm ranh giới tuần UTC+7, hai tiến trình rà đồng thời, cập nhật khi công việc bị khóa, chuyển giao, thu hồi quyền và mở công việc từ hộp thông báo. Demo dùng Inspection và Gateway của mốc 4, với giao diện ở cổng 8084.

## Kết quả triển khai mốc 5

Tổng quan hiển thị ba số đếm và cho mở danh sách từ mỗi số. “Việc hôm nay” lấy các công việc có thời gian từ lúc bắt đầu đến hạn giao với ngày hiện hành theo giờ Việt Nam. “Việc quá hạn” tính đến thời điểm truy vấn, bao gồm việc chờ duyệt đã qua hạn, loại trừ việc hoàn thành và đã hủy. “Việc chờ duyệt” lấy trạng thái Chờ duyệt. Một việc có thể thuộc nhiều nhóm. Tổng số việc đếm theo ID công việc, độc lập với số ảnh và số lần làm lại.

Chủ xem toàn cửa hàng và số việc của từng người phụ trách hiện tại, kể cả nhân viên có 0 việc. Nhân viên thấy các số liệu của mình. API Tổng quan và API danh sách dùng chung điều kiện truy vấn. Danh sách hỗ trợ `group=today|overdue|pending` và `assignee=<uuid>`. Lọc theo người phụ trách vẫn áp dụng quyền của phiên.

Nghiệm thu trên bản demo cổng 8084 với hai hồ sơ **Điện thoại · nghiệm thu mốc 5** và **Bàn phím · nghiệm thu mốc 5**. Hai công việc có mặt trên lịch tuần và tạo thông báo phân công. Điện thoại dùng hai ảnh mẫu gửi qua luồng hai mặt cùng phiên. Bàn phím trải qua hai đợt, có quyết định yêu cầu làm lại và lý do. Hai worker thật trả kết quả, nhân viên nộp, chủ duyệt, ảnh và các bản nộp mở lại được. Số liệu Tổng quan khớp danh sách khi chờ duyệt và sau khi hoàn thành. Nhân viên khác và chủ cửa hàng khác bị từ chối truy cập chi tiết. Các ca kiểm thử riêng bao phủ thu hồi quyền, lịch nhắc, tranh chấp cập nhật và ranh giới ngày.

17 kiểm thử backend và 52 kiểm thử Flutter đạt. Có thể chạy lại nghiệm thu bằng `node test/task-acceptance.cjs` từ `services` khi demo cục bộ và hai worker đang chạy. Mỗi lần chạy tạo hai hồ sơ mẫu mới.

## Quy tắc nghiệp vụ

| Thao tác | Người thực hiện | Kết quả |
|---|---|---|
| Tạo và giao việc | Chủ cửa hàng | Được giao. Bắt buộc có tên thiết bị, loại, nhân viên, lịch dự kiến, hạn và mức ưu tiên. Lịch dự kiến không muộn hơn hạn. |
| Sửa lịch, đổi người | Chủ cửa hàng | Áp dụng khi Được giao, Đang thực hiện hoặc Cần làm lại. Ghi người sửa và thời điểm. Khi đổi người, mở đợt mới cho người mới và giữ đợt cũ trong lịch sử. |
| Bắt đầu | Nhân viên được giao | Được giao hoặc Cần làm lại → Đang thực hiện. |
| Nộp kết quả | Nhân viên được giao | Đang thực hiện → Chờ duyệt. Cần ảnh đã phân tích và lưu thành công ở đợt hiện tại, kết luận và ghi chú. Ảnh xử lý lỗi hoặc thiếu bằng chứng không đủ để nộp. Điện thoại cần hai mặt, bàn phím cần một ảnh trong phạm vi đồ án. |
| Duyệt hoặc yêu cầu làm lại | Chủ cửa hàng | Chờ duyệt → Hoàn thành hoặc Cần làm lại. Yêu cầu làm lại bắt buộc có lý do và mở đợt mới. |
| Hủy việc | Chủ cửa hàng | Chuyển công việc chưa kết thúc sang Đã hủy, có lý do. |

- Kết luận của nhân viên gồm Chưa thấy lỗi, Có lỗi hoặc Chưa đủ cơ sở kết luận từ ảnh đã lưu. Kết luận độc lập với trạng thái công việc và được lưu riêng với kết quả AI. Xác nhận ở mức cả đợt kiểm tra, với ghi chú khi đánh giá khác gợi ý AI.
- Quá hạn được tính khi đã qua hạn và công việc chưa Hoàn thành hoặc Đã hủy. Màn lịch thể hiện giờ dự kiến và hạn theo giờ Việt Nam. DB lưu `timestamptz`.
- Chủ xem công việc và kết quả của cửa hàng mình. Nhân viên xem công việc đang được giao, thực hiện trên đợt hiện tại và chỉ có quyền xem trực tiếp ảnh của đợt do mình thực hiện trong công việc đang được giao. Lượt kiểm tra độc lập vẫn dùng quyền người tạo. Kiểm tra cùng quy tắc ở danh sách, chi tiết và URL ảnh. Quản trị viên hệ thống tiếp tục quản lý cửa hàng.
- Khi nhân viên bị thu hồi quyền, các yêu cầu tiếp theo bị từ chối và chủ có thể giao công việc đang mở cho người khác. Phiếu đã nộp vẫn có thể được chủ duyệt.

## Thiết kế dữ liệu và API

Đặt nghiệp vụ công việc trong dịch vụ Inspection để thao tác với lượt kiểm tra, trạng thái và lịch sử trong cùng cơ sở dữ liệu. Store tiếp tục là nguồn quyền thành viên, xác thực qua `/me/store` và truy vấn nội bộ khi chọn người phụ trách.

| Dữ liệu | Thay đổi dự kiến |
|---|---|
| `inspection_tasks` | ID, cửa hàng, người tạo, người phụ trách, tên và loại thiết bị, lịch dự kiến, hạn, mức ưu tiên, trạng thái, phiên bản cập nhật và thời điểm tạo/sửa. |
| `inspection_rounds` | Công việc, số đợt, người thực hiện, kết luận và ghi chú, thời điểm nộp, người duyệt, kết quả và lý do duyệt. Các đợt đã nộp giữ nguyên nội dung. |
| `inspections` hiện có | Thêm `round_id` tùy chọn, có khóa ngoại. Tác vụ cũ và lượt độc lập có giá trị `NULL`. Giữ `batch` để ghép các mặt của một phiên điện thoại. Một đợt có thể chứa nhiều phiên chụp nếu cần thử lại. Khi nộp, lưu danh sách ảnh được chọn thuộc cùng một phiên hợp lệ. |
| `inspection_task_events` | Lịch sử tạo, phân công, đổi lịch, chuyển trạng thái và duyệt. Lưu cùng giao dịch với thay đổi công việc. Hiển thị ở chi tiết công việc. |
| `notifications` | Người nhận, cửa hàng, công việc, loại sự kiện, thời điểm tạo/đọc và khóa chống trùng. Thông báo liên kết tới công việc qua API có phân quyền. |

Migration trong `services/migrations/inspection.sql` phải chạy được cả trên DB mới và DB đã có dữ liệu vì [connect](../services/src/common.ts) chạy lại tệp SQL khi khởi động. Dùng DDL chạy lặp an toàn và kiểm tra hồi quy với [công cụ nhập lịch sử](../services/legacy.cjs).

| Nhóm API dự kiến | Mục đích |
|---|---|
| `POST /api/tasks`, `GET /api/tasks`, `GET /api/tasks/:id`, `PATCH /api/tasks/:id` | Tạo, xem, lọc theo khoảng ngày/trạng thái/người phụ trách và sửa phân công hoặc thời hạn. Dùng chung truy vấn cho danh sách và lịch. |
| `POST /api/tasks/:id/actions` | Bắt đầu, nộp, duyệt, yêu cầu làm lại hoặc hủy. Máy chủ xác thực vai trò, chuyển trạng thái và lưu nhật ký. |
| `POST /api/detections`, `POST /api/keyboard-inspections` | Giữ hợp đồng hiện tại, thêm `roundId` tùy chọn vào multipart. Máy chủ tra ra công việc và kiểm tra quyền, loại thiết bị, đợt và trạng thái. |
| `GET /api/notifications`, `PATCH /api/notifications/:id` | Xem hộp thông báo và đánh dấu đã đọc. |
| `GET /api/overview` | Bổ sung thống kê theo công việc, giữ cấu trúc số liệu ảnh/phiên hiện hành. |

Với lượt phân tích gắn công việc, kiểm tra ngữ cảnh trước khi gọi worker và kiểm tra lại sau khi nhận kết quả. Ở lần kiểm tra cuối, khóa dòng công việc trong giao dịch để việc lưu ảnh không chạy qua thao tác đổi người, nộp hoặc hủy. Thao tác quản trị dùng phiên bản cập nhật hoặc điều kiện trạng thái để từ chối thao tác từ màn hình cũ. Nút nộp xác minh ảnh thuộc đợt hiện tại và khóa ảnh đã chọn theo bản nộp.

## Thứ tự thực hiện

| Mốc | Việc cần làm | Tiêu chí qua mốc |
|---|---|---|
| **0. Xác lập bản nền** | Kiểm kê thay đổi đang có. Chạy NestJS và Flutter theo [hướng dẫn cửa hàng](DEFECT_STORE.md). Xác nhận chủ/nhân viên đăng nhập và mở được lịch sử hai loại thiết bị. | Có bản nền tái hiện được và ghi nhận lỗi có sẵn để đối chiếu. |
| **1. Công việc và phân quyền** | Thêm bảng công việc, đợt và sự kiện. Thêm controller/service công việc trong Inspection, định tuyến Gateway và kiểm tra thành viên qua Store. Thêm danh sách, màn tạo/sửa và chi tiết Flutter. | Chủ tạo, giao hoặc đổi lịch. Nhân viên chỉ thấy việc được giao. Cửa hàng khác bị từ chối dù biết ID. |
| **2. Gắn luồng kiểm tra** | Truyền `roundId` qua `CaptureScreen → AnalysisScreen → DamageApi` và `KeyboardCaptureScreen → KeyboardInspectionApi`. Hiển thị lại ảnh đã lưu trong chi tiết công việc. | Hai mặt điện thoại cùng phiên và một ảnh bàn phím gắn đúng đợt. Đổi người trong khi worker chạy ngăn lưu kết quả theo quyền cũ. Lịch sử độc lập vẫn đọc được. |
| **3. Nộp, duyệt và làm lại** | Thêm biểu mẫu kết luận/ghi chú, danh sách ảnh của bản nộp và các hành động theo vai trò. Hiển thị lịch sử đợt và lý do yêu cầu làm lại. | Chủ yêu cầu làm lại, nhân viên nộp đợt mới rồi chủ duyệt. Bản nộp cũ còn nguyên. Nộp thiếu ảnh hoặc duyệt hai lần không tạo bản ghi mâu thuẫn. |
| **4. Lịch và thông báo** | Thêm lịch tuần từ API công việc. Ghi thông báo khi giao/đổi lịch, nộp, duyệt hoặc yêu cầu làm lại. Thêm tác vụ định kỳ trong tiến trình Inspection để tạo lời nhắc trước hạn và nhắc quá hạn. | Đóng Flutter vẫn tạo lời nhắc trên máy chủ. Mở lại thấy một thông báo cho mỗi mốc nhắc hợp lệ. Đổi hạn, đổi người hoặc hủy cập nhật điều kiện nhắc. |
| **5. Tổng quan và nghiệm thu** | Thêm việc hôm nay, quá hạn, chờ duyệt và số việc theo nhân viên. Chạy các kiểm thử hiện có và bổ sung kiểm thử cho chuyển trạng thái, đổi người, quyền xem ảnh và nhắc việc. Chuẩn bị dữ liệu trình diễn cho hai thiết bị. | Chủ đối chiếu được số liệu với danh sách. Một luồng hoàn thành với AI thật cho mỗi loại thiết bị và một luồng trả làm lại. |

Mốc 1–3 tạo bản demo nghiệp vụ hoàn chỉnh. Mốc 4–5 hoàn thiện phần quản trị. Phần thông báo cốt lõi sử dụng hộp thông báo trong Flutter. Tiến trình Inspection kiểm tra công việc đến hạn định kỳ, mặc định nhắc trước 30 phút và một lần khi quá hạn. Mỗi lần rà dùng trạng thái, thời hạn và người được giao hiện tại. Khóa duy nhất theo công việc, loại nhắc và phiên bản phân công/lịch tránh gửi trùng khi tiến trình chạy lại. Cập nhật lịch chỉ đánh dấu là thay đổi lịch khi lịch hoặc phân công thực sự đổi. Thông báo đẩy lên thiết bị thuộc phần mở rộng sau nghiệm thu.

Nhóm kiểm thử chính dựa trên [flow.test.cjs](../services/test/flow.test.cjs), [workspace_test.dart](../app/test/workspace_test.dart) và [smoke.cjs](../services/test/smoke.cjs). Dùng worker mô phỏng cho kiểm thử trạng thái và quyền, rồi chạy worker thật để xác nhận hợp đồng ảnh và giao diện. Kịch bản trình diễn chính dùng hai tài khoản chủ/nhân viên, đi từ giao việc có hạn đến nộp, làm lại và duyệt. Một tài khoản cửa hàng khác kiểm tra phạm vi truy cập.
