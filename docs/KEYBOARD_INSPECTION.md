# Kiểm tra lỗi ngoại quan bàn phím (Keyboard Defect Detection)

> Xem tài liệu quyết định kiến trúc và triển khai chính thức tại [docs/KEYBOARD_RUNTIME.md](KEYBOARD_RUNTIME.md).

Feature này độc lập với phone-damage: worker chạy `python -m keyboard_vision.keyboard_api --port 8001`; worker phone vẫn chạy `python -m defect_vision.damage_api --port 8000`.

Backend gọi worker keyboard tại `KEYBOARD_SERVICE_URL` (mặc định `127.0.0.1:8001`) qua `POST /api/keyboard-inspections`. Ảnh phải là JPEG/PNG/WebP không quá 25 MB. API trả contract `contracts/keyboard-inspection-result.schema.json` và lưu lịch sử trong `keyboard_inspections`/`keyboard_defects`.

Quy ước góc, ảnh nắn/debug, confidence và fallback của Model 1 được chốt tại [docs/MODEL1_KEYBOARD_RECTIFICATION.md](MODEL1_KEYBOARD_RECTIFICATION.md#11-contract-model-1-và-quy-tắc-tích-hợp); góc trong `localization.corners` luôn thuộc `sourceImage`. URL asset công khai dùng `/api/keyboard-inspections/{inspectionId}/assets/{filename}`; response lỗi theo `contracts/keyboard-inspection-error.schema.json`.

---

## 1. Quyết định Triển khai Kiến trúc (Architecture Decisions)

- **Cô lập dịch vụ:** Chạy worker Python riêng biệt tại cổng 8001, cách ly hoàn toàn tài nguyên và logic với worker điện thoại (cổng 8000).
- **Kiến trúc Hybrid 5 tầng:** Kết hợp Deep Learning (YOLO11n) nhận diện phím & hư hại bề mặt + OpenCV/Hungarian Matching phân tích cấu trúc lưới hình học + Crop OCR (EasyOCR) & Rule Engine kiểm tra vị trí ký tự.
- **Tiến trình mô hình:**
  - *Runtime hiện tại:* Model 1 nắn vùng bàn phím. YOLO Stage 1 phát hiện lớp `key` trên ảnh đã nắn. Worker chiếu các khung về ảnh gốc để vẽ overlay và trả `keyStates`. Trạng thái `key_detected` chỉ xác nhận sự hiện diện của phím. Chỉ số hàng/cột đếm từ 0 theo các phím quan sát được. Khi lưới bị từ chối, các chỉ số này là `null` và kết quả là `insufficient_evidence`.
  - *Cấu hình Stage 1:* Cài `python -m pip install -r requirements-yolo.txt` trong thư mục `image-processing` của môi trường worker. Đặt checkpoint tại `image-processing/models/keyboard_yolo11n_keys_v1.pt` hoặc chỉ định đường dẫn qua `KEYBOARD_KEY_WEIGHTS`. SHA-256 của bản đã kiểm tra là `9958d280be848ccbc1672b303bb1782557815ee9dec3ad166b0040adfd4f9624`. Model 1 dùng checkpoint riêng qua `KEYBOARD_QUAD_WEIGHTS`. Khởi động lại worker sau khi đổi trọng số.
  - *Suy luận phím thiếu:* Worker chỉ báo `missing_key` khi lưới đạt kiểm tra và khoảng trống giữa hai phím tương tự xấp xỉ hai bước phím. Sai vị trí ký tự và hư hại bề mặt cần các bước phân loại riêng.
  - *Mô hình Stage 2:* YOLO 3-class (`key_ok`, `key_damaged`, `key_missing`) kết hợp công cụ gán nhãn bán tự động `Keyboard Annotation Studio` (Port 5050).

---

## 2. Mục tiêu phát hiện lỗi & Phân loại Class (Defect Taxonomy)

Hệ thống đặt mục tiêu phát hiện toàn diện 4 nhóm vấn đề ngoại quan trên bàn phím:
1. **Lỗi hư hỏng phím (`damaged_keycap` / `defective_key`)**: Phím bị nứt, vỡ, trầy xước, mẻ góc, mờ/mòn ký tự.
2. **Mất phím / thiếu phím (`missing_key`)**: Vị trí keycap bị trống, lộ chân switch hoặc khung phím.
3. **Lệch & sai vị trí phím**:
   - *Lệch hình học (`shifted_key`, `tilted_key`)*: Keycap bị cắm lệch tâm lưới hoặc bị xoay nghiêng so với hàng phím.
   - *Sai vị trí ký tự (`wrong_keycap` / `misplaced_key`)*: Keycap bị lắp sai vị trí so với layout quy chuẩn (ví dụ phím Q đổi chỗ phím W).
4. **Nhận diện và xác thực Layout (`layout_validation`)**: Tự động nhận diện và kiểm tra tính toàn vẹn của layout (ANSI-104, ANSI-87 TKL, ISO-105, 60%, Laptop,...).

---

## 3. Chiến lược Phối hợp (Hybrid Architecture)

Thay vì bắt một mô hình Object Detection đơn lẻ phải học tất cả các khái niệm trừu tượng (như "khoảng trống mất phím" hay "sai vị trí layout"), hệ thống phân chia trách nhiệm:

| Thành phần | Cơ chế thực hiện | Trách nhiệm chính |
| :--- | :--- | :--- |
| **Object Detection Model (YOLO / Vision Model)** | Deep Learning trên bounding box | Detect sự hiện diện của **các phím (`key`)** và **các phím bị hư hại bề mặt (`damaged_key` / `defective_key`)**. |
| **Grid & Topology Engine** | Thuật toán hình học & Phân tích lưới (OpenCV) | Phân hàng/cột, đo khoảng cách bước lưới để suy ra **mất phím (`missing_key`)**, đo độ lệch tâm và góc xoay để suy ra **lệch phím (`shifted_key`, `tilted_key`)**. |
| **Layout & Template Matcher** | Luật cấu trúc & Template Matching (kèm OCR) | Đếm số lượng hàng/phím để nhận diện layout, đối chiếu vị trí ký tự để phát hiện **sai vị trí phím (`wrong_keycap`)**. |

---

## 4. Ranh giới Khẳng định & Bằng chứng (Evidence-Gated Decision)

- Baseline OpenCV hiện chỉ kết luận `missing_key`, `shifted_key`, `tilted_key` khi có vùng bàn phím và lưới phím đủ tin cậy (tối thiểu 8 phím và 2 hàng).
- Ảnh mờ/tối, không có bàn phím hoặc không đủ lưới trả `insufficient_evidence` / “Cần kiểm tra thủ công” kèm lý do giải thích chi tiết trong `summary.reasons`.
- Khi bộ định vị đã tìm được bốn góc và perspective correction thành công, ảnh bàn phím đã nắn theo chiều ngang vẫn được lưu/trả về kể cả khi bộ dò lưới phím không đủ bằng chứng; trạng thái vẫn là `insufficient_evidence` cho phần phân tích lưới.
- **Tuyệt đối không kết luận** về switch cơ học, mạch điện, pin, Bluetooth, USB hoặc firmware.

---

## 5. Hướng dẫn Thay đổi Mô hình & Kiểm thử

Để thay model, cài đặt `KeyboardLocalizer` hoặc `KeyDetector` mới trong `keyboard_vision.pipeline`; giữ nguyên output contract. Đánh giá model bằng key-level precision/recall/F1, image-level precision/recall, false-positive rate và inference latency.

### Gọi API kiểm tra:
```bash
curl -F "image=@keyboard.jpg" http://localhost:8080/api/keyboard-inspections
```

Response chứa `status`, `keyboard.quality`, `defects`, URL ảnh `annotated` và `timing`; `hasDefect=false` chỉ có nghĩa không phát hiện lỗi ngoại quan trong ảnh.
