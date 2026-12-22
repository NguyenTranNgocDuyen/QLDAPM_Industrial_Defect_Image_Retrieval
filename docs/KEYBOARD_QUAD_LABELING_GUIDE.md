# Hướng dẫn chụp và gán nhãn tứ giác bàn phím (ảnh tự chụp)

Mục đích: tạo tập ảnh thật của dự án có **nhãn 4 góc**, dùng cho (a) fine-tune và đánh giá model phát hiện bàn phím, (b) đo độ chính xác của bước nắn góc, (c) về sau train model bốn góc. Một tứ giác cho ra cả bbox lẫn 4 góc, nên chỉ cần gán một lần.

Quy ước góc đã được chốt trong [MODEL1_KEYBOARD_RECTIFICATION.md](MODEL1_KEYBOARD_RECTIFICATION.md#quy-ước-góc): gán viền ngoài của cụm phím, thứ tự TL/TR/BR/BL.

---

## 1. Quy ước "bàn phím" và thứ tự 4 góc

**Vùng được gán** là ranh giới ngoài của toàn bộ cụm phím:
- Gồm: toàn bộ các phím, kể cả hàng phím chức năng và cụm phím số nếu có.
- Không gồm: màn hình, touchpad, palm rest (chỗ kê tay), bản lề hay viền thân máy.
- Với bàn phím rời: lấy ranh giới ngoài của cụm phím.

**Thứ tự góc:** công cụ gán nhãn của repo (`image-processing/scripts/keyboard/label_quad.py`) tự chuẩn hoá 4 điểm bằng `order_corners` trước khi ghi `gt.csv` và nhãn YOLO-seg, nên người gán có thể click 4 góc theo thứ tự bất kỳ. Đầu ra luôn là TL, TR, BR, BL theo **VỊ TRÍ TRONG ẢNH**, không theo hướng bàn phím. Với bàn phím bị xoay mạnh trong ảnh (gần 45 độ), điểm được chọn làm TL có thể không trùng góc trên-trái của bàn phím; nhãn và dự đoán của model đều đi qua cùng hàm nên vẫn nhất quán.

**Độ chính xác khi đặt điểm:** đặt vào bốn góc của ranh giới ngoài cụm phím theo quy ước thống nhất, không đặt theo viền laptop. Phóng to ảnh khi click.

## 2. Những ảnh nên loại hoặc xử lý đặc biệt

| Tình huống | Cách xử lý |
|---|---|
| Có góc bị che hoặc nằm ngoài khung hình | Không đoán; loại ảnh khỏi train/val/test |
| Quá tối, rung, mờ đến mức không thấy góc | Loại ảnh |
| Có nhiều bàn phím trong ảnh | Gán một đối tượng mục tiêu nhất quán và ghi `multi`; nếu không rõ mục tiêu hoặc góc bị che thì loại ảnh |
| Phản chiếu, loá ngay tại góc | Nếu không thấy rõ góc theo ranh giới cụm phím, loại ảnh; không ước lượng |
| Ảnh sơ đồ, ảnh vẽ layout, ảnh chụp màn hình | Không dùng |

## 3. Cách chụp: tạo đa dạng thật sự

10 ảnh sạch hiện có đều thuộc một `group_id`, nên chỉ dùng để kiểm tra quy trình nhãn; cần chụp thêm các nhóm cảnh độc lập trước khi train/đánh giá.

- **Một nhóm (group) = một cảnh**: cùng một bàn phím + cùng nền + cùng buổi chụp. Đặt `group_id` kiểu `g01`, `g02`, ...
- Mục tiêu **8 nhóm × 5–6 ảnh** (40–48 ảnh); tối thiểu 5 nhóm và 40 ảnh.
- Mỗi nhóm có 5–6 ảnh khác nhau rõ về góc chụp, khoảng cách, nền và ánh sáng.
- Giữa các nhóm thay đổi: **loại bàn phím** (laptop, bàn phím rời, cơ, màng), **màu**, **nền** (mặt bàn gỗ, trắng, tối), **ánh sáng** (ban ngày, đèn bàn, thiếu sáng).
- Không chụp liên tiếp nhiều ảnh gần giống nhau (burst); các ảnh trong nhóm nên khác nhau rõ.
- Đặt tên: `g01_001.jpg`, `g01_002.jpg`, ... và lưu bảng `groups.csv` (`file,group_id,device,background,lighting`).

**Chia tập theo nhóm, không theo ảnh:**

| Số nhóm | Gợi ý chia |
|---|---|
| 5 | 3 fine-tune / 1 val / 1 test |
| 8 | 5 fine-tune / 1 val / 2 test |

Một nhóm đã nằm ở tập nào thì mọi ảnh của nhóm đó ở tập đó. Test không được dùng để chọn tham số hay chọn checkpoint.

## 4. Cách gán bằng công cụ của repo

- Công cụ: `image-processing/scripts/keyboard/label_quad.py`; phụ thuộc được liệt kê trong `image-processing/requirements-keyboard-labeler.txt`.
- Chạy từ thư mục `image-processing/`: `python -m scripts.keyboard.label_quad <image_dir> --group-id <group_id>`. Script nhận thư mục ảnh; `--csv`, `--list-file`, `--provenance` là tham số tùy chọn. `--group-id` được ghi vào CSV; provenance vẫn cần cùng group id. Xác nhận chi tiết bằng `python -m scripts.keyboard.label_quad --help`.
- Đầu ra mặc định: `gt.csv` với cột `image, tl_x, tl_y, tr_x, tr_y, br_x, br_y, bl_x, bl_y, notes` (tọa độ pixel), cùng nhãn polygon YOLO-seg `.txt` bên cạnh ảnh.
- Ảnh được đọc bằng PIL + `ImageOps.exif_transpose`.
- Tạo dataset bằng `python -m scripts.keyboard.make_quad_dataset --real <image_dir> --provenance <provenance.csv> --out <output_dir>`. Provenance cần các cột `image, source, group_id, decision, label_status`; ảnh tự chụp `val_test_candidate` được chia theo `group_id`, để một nhóm cảnh chỉ thuộc một split. Xem `python -m scripts.keyboard.make_quad_dataset --help` để xác nhận tham số hiện hành.
- Quy tắc tạo và duy trì `group_id` trong provenance cần nhóm thống nhất; script chỉ kiểm tra có giá trị và dùng để chia nhóm.

## 5. Phương án thay thế: gán nhãn trên Roboflow

Tên mục trên giao diện Roboflow có thể thay đổi giữa các phiên bản, nên hãy đối chiếu với giao diện thực tế.

1. Tạo project mới, kiểu **Instance Segmentation** (hỗ trợ công cụ polygon). Đặt class duy nhất: `keyboard`.
2. Upload ảnh theo từng nhóm; **giữ nguyên tên file** (`g01_001.jpg`).
3. Mở ảnh, chọn công cụ **Polygon**. Dùng chế độ click từng điểm (không dùng smart polygon / tự động tách vùng).
4. Click **đúng 4 điểm** theo thứ tự ở mục 1, rồi đóng đa giác (click lại điểm đầu hoặc nhấn Enter, tuỳ giao diện).
5. Nếu cần sửa: kéo từng điểm; không thêm điểm thứ 5.
6. Khi xuất dữ liệu, chọn định dạng có polygon (ví dụ YOLO segmentation hoặc COCO). Khi chia train/valid/test trong Roboflow, **gán thủ công theo nhóm**, đừng để Roboflow chia ngẫu nhiên theo ảnh.
7. Tắt augmentation khi xuất tập val/test.

**EXIF:** Labeler đọc ảnh bằng PIL + `exif_transpose`; `eval_keyboard_quad.py` dùng `cv2.imread`. Đã đo 11 ảnh trong `outputs/keyboard-training/self-capture-smoke` bằng OpenCV 5.0.0: tất cả có EXIF orientation 1 và shape cv2 mặc định trùng PIL. Vì không có ảnh orientation khác 1, hành vi khi cần xoay EXIF **chưa kiểm chứng được**. Bật Auto-Orient khi xuất và kiểm tra kích thước ảnh thực tế.

**Công cụ thay thế chạy trên máy:** `labelme` hoặc CVAT cũng gán được polygon, xuất JSON với toạ độ điểm. Cách này hợp nếu bạn không muốn đưa ảnh lên cloud.

## 6. Kiểm tra chất lượng nhãn

Làm bước này trước khi train hoặc đo đạc:

- [ ] Mỗi tứ giác đúng **4 điểm**.
- [ ] Tứ giác **lồi** và không tự cắt nhau (thứ tự điểm đúng).
- [ ] Thứ tự điểm đúng theo hướng bàn phím (vẽ overlay, ghi số 1–4 lên từng góc rồi xem lại).
- [ ] Không có điểm nằm ngoài khung ảnh.
- [ ] Mỗi ảnh có `group_id`; so khớp giá trị trong GT CSV với provenance; không nhóm nào xuất hiện ở hơn một tập.
- [ ] Tạo overlay trên bản sao ảnh sạch và xem bằng mắt, ngoài các kiểm tra hình học tự động.
- [ ] Nếu có người thứ hai: gán lại độc lập khoảng 10% ảnh, đo độ lệch trung bình giữa hai người (tính bằng pixel). Độ lệch này chính là **sai số nền** của nhãn; sai số của model không nên được kỳ vọng thấp hơn mức này.

## 7. Ghi lại để tái lập

Cập nhật `datasets/keyboard/DATASET_CARD.md` với:
- Quy ước vùng bàn phím và thứ tự 4 góc đã chốt.
- Số ảnh, số nhóm, cách chia tập và `groups.csv`.
- Thiết bị chụp, ngày chụp, người gán nhãn.
- Danh sách ảnh bị loại và lý do.

## 8. Việc tiếp theo sau khi có nhãn

1. Chuyển polygon thành bbox (để train/đánh giá model phát hiện) và thành 4 góc (để đánh giá bước nắn góc).
2. Đo `rectify_classic.py` trên tập có nhãn: sai số góc tính bằng pixel, hoặc IoU giữa tứ giác dự đoán và tứ giác gán tay.
3. Fine-tune model phát hiện bằng các nhóm fine-tune, đánh giá trên nhóm val/test.


## Phase 5 single-quad rule (2026-11-28)

This Phase 5 rule supersedes older guidance in this document that allowed selecting one target from a multi-keyboard image. The current Model 1 scope supports one physical keyboard and one quad per image.

- XML `<object>` count (including `multi_object`) counts annotations, often individual keycaps; it does not count physical keyboards and must not be used to infer keyboard count. Do not turn key-level XML boxes into the keyboard quad.
- If exactly one physical keyboard is in scope and its four outer corners are visible and unambiguous, label one quad around the complete key cluster, including function row and numpad where present.
- If there are multiple physical keyboards, or any outer corner is cropped, occluded, or uncertain, abstain/exclude for the current one-quad scope. Never estimate a hidden corner.
- A quad is draft until a real reviewer confirms it and records their name and review time. Keep unconfirmed labels out of GT.
