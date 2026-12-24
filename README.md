# Defect • Quản lý cửa hàng và kiểm tra thiết bị

Ứng dụng hiện tại dùng Flutter giao diện sáng, bốn dịch vụ NestJS, ba cơ sở dữ liệu PostgreSQL và hai worker Python. [Hướng dẫn chạy, phân quyền, kiểm thử và chuyển đổi dữ liệu](docs/DEFECT_STORE.md).

Luồng chính hỗ trợ nhân viên tiếp nhận điện thoại và bàn phím tại quầy. Nhân viên chụp ảnh, xem đánh giá sơ bộ của AI và xác nhận ngoại quan ngay trên phiếu. Chủ cửa hàng theo dõi phiếu, quản lý thành viên và gửi thông báo. [Kế hoạch và tiêu chí nghiệm thu phiếu tiếp nhận](docs/KE_HOACH_PHIEU_TIEP_NHAN.md).

Khi đã thiết lập môi trường, chạy `services/start-local.ps1` và mở [Defect](http://127.0.0.1:8080/). Các mục Spring Boot dưới đây mô tả phiên bản nghiên cứu cũ. Không chạy đồng thời hai API trên cổng 8080.

Trên Windows, nếu Python đã có SciPy, PyTorch và RF-DETR nhưng NumPy hệ thống lỗi khi nạp, chạy một lần từ thư mục `services`:

```powershell
python -m venv --system-site-packages .local/worker-venv
.\.local\worker-venv\Scripts\python.exe -m pip install --only-binary=:all: "numpy>=2,<3"
```

`start-local.ps1` tự chọn môi trường này cho cả hai worker. Tham số `-Python` cho phép chọn trình thông dịch khác.

## Industrial Defect Image Retrieval

Hệ thống phát hiện lỗi ngoại quan trên thiết bị điện tử bằng xử lý ảnh và AI (hỗ trợ kiểm tra ngoại quan điện thoại và bàn phím).

## Kiến trúc Hệ thống

Hệ thống được thiết kế theo kiến trúc 3 tầng phân tán, tách biệt độc lập giữa module kiểm tra điện thoại và module kiểm tra bàn phím:

```mermaid
flowchart TD
    subgraph Client ["Client (Flutter Mobile App)"]
        UI[InspectionHomeScreen]
        PhoneUI[Phone Inspection Screen]
        KeyUI[Keyboard Inspection Screen]
        UI --> PhoneUI
        UI --> KeyUI
    end

    subgraph Backend ["Backend API (Spring Boot :8080)"]
        Gateway[REST Controllers]
        PhoneCtrl["/api/inspections"]
        KeyCtrl["/api/keyboard-inspections"]
        DB[(PostgreSQL Database)]
        
        Gateway --> PhoneCtrl
        Gateway --> KeyCtrl
        PhoneCtrl --> DB
        KeyCtrl --> DB
    end

    subgraph Workers ["Python AI/Vision Services"]
        PhoneWorker["Phone Damage Worker (:8000)\nRF-DETR + Damage Mask"]
        KeyWorker["Keyboard Vision Worker (:8001)\nKey Detection + Grid Topology Engine"]
    end

    PhoneUI -->|multipart/form-data| PhoneCtrl
    KeyUI -->|multipart/form-data| KeyCtrl
    PhoneCtrl -->|HTTP POST /analyze| PhoneWorker
    KeyCtrl -->|HTTP POST /analyze| KeyWorker
```

- `image-processing/`: Xử lý ảnh, enhancement, phone segmentation, damage-mask inference và keyboard vision worker.
- `backend/`: API Spring Boot, validation, điều phối inference giữa các worker và lưu trữ lịch sử quét.
- `app/`: Ứng dụng Flutter UI, upload/chụp ảnh, hiển thị overlay trực quan và lịch sử kiểm tra.
- `contracts/`: Hợp đồng JSON Schema dùng chung giữa các thành phần (`contracts/keyboard-inspection-result.schema.json`).
- `docs/`: Tài liệu thiết kế hệ thống, nghiên cứu thực nghiệm và dataset card.

---

## 1. Module Kiểm tra Ngoại quan Điện thoại (Phone Defect Inspection)

Đã hoàn thành các phase nghiên cứu và tích hợp runtime:
- **Phase 1**: Pipeline tổng thể và ranh giới trách nhiệm ([docs/phase-01-overall-pipeline.md](docs/phase-01-overall-pipeline.md)).
- **Phase 2**: Perspective Correction với OpenCV ([docs/phase-02-perspective-correction.md](docs/phase-02-perspective-correction.md)).
- **Phase 3**: Illumination Correction (Gamma, CLAHE, Background Estimation) ([docs/phase-03-illumination-correction.md](docs/phase-03-illumination-correction.md)).
- **Phase 4**: Color Space Transformation & Contrast Metrics (CNR, Weber, Michelson) ([docs/phase-04-color-space.md](docs/phase-04-color-space.md)).
- **Phase 5**: Data Augmentation đồng bộ Bounding Box YOLO ([docs/phase-05-image-augmentation.md](docs/phase-05-image-augmentation.md)).
- **Phase 6**: Before & After Comparison Suite ([docs/phase-06-before-after-comparison.md](docs/phase-06-before-after-comparison.md)).
- **Phase 7**: YOLO baseline pipeline ([docs/phase-07-yolo-baseline.md](docs/phase-07-yolo-baseline.md)).
- **Runtime v3**: Kiến trúc chính thức **damage-mask segmentation** (RF-DETR segmentation vùng điện thoại + mô hình damage tạo mask ứng viên trên ảnh gốc). Chi tiết tại [phone damage v3](docs/PHONE_DAMAGE_V3.md) và [quyết định kiến trúc segmentation](docs/SEGMENTATION_RUNTIME.md).

---

## 2. Module Kiểm tra Ngoại quan Bàn phím (Keyboard Defect & Layout Inspection)

Tiếp nối module kiểm tra điện thoại, module bàn phím tập trung giải quyết các bài toán lỗi hình học và lỗi bề mặt đặc thù trên linh kiện bàn phím máy tính/laptop:

### Mục tiêu chức năng
1. **Phát hiện lỗi phím (`defective_key` / `damaged_keycap`)**: Phát hiện các khuyết tật vật lý trên bề mặt keycap như nứt, vỡ, trầy xước, biến dạng, mòn ký tự.
2. **Phát hiện mất phím / thiếu phím (`missing_key`)**: Xác định các vị trí switch bị trống do rơi hoặc thiếu lắp ráp keycap.
3. **Phát hiện sai vị trí & lệch phím (`shifted_key`, `tilted_key`, `misplaced_key`)**:
   - *Lệch hình học*: Phím bị kênh, xiên góc (`tilted_key`), hoặc bị xô lệch khỏi tâm bước lưới (`shifted_key`).
   - *Sai vị trí ký tự*: Phím bị lắp nhầm vị trí so với layout quy chuẩn (`wrong_keycap` / `misplaced_key`).
4. **Nhận diện và đối soát Layout (`layout_validation`)**: Tự động nhận diện cấu hình bàn phím (ANSI 104, ANSI 87 TKL, ISO 105, 60%, 65%, 75%, Laptop) dựa trên số hàng phím, số lượng phím và hình dạng/kích thước phím chức năng (Enter, Space, Shift).

### Kiến trúc Hybrid: Deep Learning + Grid Topology Engine
Để đạt độ tin cậy và khả năng mở rộng tối đa, hệ thống áp dụng kiến trúc phối hợp:
- **Tầng 1 - Deep Learning Object Detection (YOLO / Vision Model)**: Chịu trách nhiệm phát hiện sự hiện diện của phím (`key`) và các bất thường bề mặt (`defective_key` / `damaged_keycap`).
- **Tầng 2 - Grid & Layout Topology Engine (OpenCV / Rule-based Heuristic)**: Phân tích cấu trúc lưới hàng/cột, đo khoảng cách hình học, phát hiện khoảng trống (`missing_key`), đo độ xiên lệch (`shifted_key`, `tilted_key`) và đối chiếu layout với template chuẩn.

Chi tiết về kiến trúc, quyết định triển khai, dataset và tiến trình nghiên cứu xem tại:
- [Quyết định kiến trúc & triển khai runtime bàn phím](docs/KEYBOARD_RUNTIME.md)
- [Báo cáo tiến trình và tích hợp mô hình](docs/KEYBOARD_DETECTION_PROGRESS.md)
- [Tài liệu hướng dẫn kiểm tra bàn phím](docs/KEYBOARD_INSPECTION.md)
- [Dataset Card bàn phím](datasets/keyboard/DATASET_CARD.md)
- [Tài liệu chuẩn bị dữ liệu và huấn luyện](docs/KEYBOARD_DATA_AND_TRAINING.md)

---

## Hướng dẫn cài đặt và chạy
Xem hướng dẫn chi tiết tại [SETUP_AND_RUN.md](docs/SETUP_AND_RUN.md).


