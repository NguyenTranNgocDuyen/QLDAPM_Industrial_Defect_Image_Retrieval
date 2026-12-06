# Tái tạo dataset YOLO bàn phím

Tài liệu này tái tạo dataset bbox YOLO từ bộ VOC nguồn và ba CSV quyết định đã lưu trong git. Không lưu bản sao ảnh/XML vào repo.

## 1. Lấy dữ liệu nguồn

Tải phiên bản VOC của Roboflow KEYBOARD (`test-m8ckl/keyboard-ataj7`) theo nguồn và giấy phép được ghi trong [DATASET_CARD.md](DATASET_CARD.md). Giải nén sao cho có cấu trúc:

```text
KEYBOARD.v1i.voc/
  train/
  valid/
  test2/
```

Thư mục nguồn chỉ cần được cung cấp cục bộ khi chạy; không commit ảnh/XML vào repo.

## 2. Chuyển VOC sang YOLO và lọc trùng đã duyệt

Từ thư mục gốc repo, đặt `$src` tới `KEYBOARD.v1i.voc` và `$dst` tới một thư mục đầu ra mới, chưa tồn tại hoặc rỗng. Ví dụ:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
$src = 'C:\data\KEYBOARD.v1i.voc'
$dst = 'outputs\keyboard-training\reproduced\keyboard_yolo'
python scripts/voc_to_yolo.py --src $src --dst $dst --splits train valid test2 --dup-thresh 4 --drop-duplicates --duplicate-decisions datasets/keyboard/curation/keyboard_duplicate_review.csv
```

CSV quyết định duplicate giữ lại danh sách đã duyệt; `--drop-duplicates` loại các ảnh train có quyết định `drop_train` trong lúc chuyển đổi.

## 3. Áp dụng các danh sách loại ảnh

Chạy lần lượt hai danh sách chính thức trong `datasets/keyboard/curation/`. Ảnh và nhãn được chuyển vào thư mục `excluded/` bên trong đầu ra, không bị xoá:

```powershell
python scripts/apply_exclude_list.py --dst $dst --list datasets/keyboard/curation/exclude_list.csv --source-map "$dst\source_map.csv" --apply
python scripts/apply_exclude_list.py --dst $dst --list datasets/keyboard/curation/exclude_list_leakage.csv --source-map "$dst\source_map.csv" --allow-multiple --apply
```

## 4. Kết quả đối chiếu

Đầu ra được tái tạo có **644 train / 198 valid / 100 test2** ảnh. Số base nguồn khác nhau lần lượt là **579 / 192 / 99**. `data.yaml`, nhãn YOLO và `source_map.csv` được sinh trong `$dst`.

Đã đối chiếu tập `source_image` của lần tái tạo với tập hiện có trong `data/keyboard_yolo`, sau khi áp dụng cùng quyết định lọc: cả ba split khớp hoàn toàn, không có source chỉ xuất hiện ở một trong hai bản. Tên file YOLO không dùng để so sánh vì thứ tự đánh số có thể thay đổi.

Lần kiểm chứng chạy trên một máy Windows với bản VOC của Roboflow KEYBOARD đã tải về cục bộ; đường dẫn cục bộ không phải yêu cầu cố định. Nếu dữ liệu nguồn khác phiên bản, số lượng và tập source có thể khác.

## Môi trường

Phiên bản đã dùng khi kiểm chứng:

- Python: 3.14.3 (`python --version`)
- OpenCV: 5.0.0; NumPy: 2.3.5 (`python -c "import cv2, numpy; print(cv2.__version__, numpy.__version__)"`)

Các import ở mức module của hai script chuyển đổi/lọc:

| Script | Import module-level | Phân loại |
| --- | --- | --- |
| `scripts/voc_to_yolo.py` | `argparse`, `csv`, `hashlib`, `shutil`, `xml.etree.ElementTree`, `collections.Counter`, `pathlib.Path` | Thư viện chuẩn (`sys.stdlib_module_names`) |
| `scripts/voc_to_yolo.py` | `cv2`, `numpy` | Bên thứ ba; cài bằng `opencv-python`, `numpy` |
| `scripts/apply_exclude_list.py` | `argparse`, `csv`, `shutil`, `sys`, `pathlib.Path` | Thư viện chuẩn (`sys.stdlib_module_names`) |

Vì vậy, `voc_to_yolo.py` cần hai gói bên thứ ba `opencv-python` và `numpy`; `apply_exclude_list.py` không cần gói ngoài. Tên import `cv2` được cài từ gói pip `opencv-python`. `voc_to_yolo.py` không import PIL, nên không cần ghi hoặc cài phiên bản Pillow cho hai script này.

## Nguồn quyết định duy nhất

Các CSV trong `datasets/keyboard/curation/` là bản chính thức. Không dùng các bản ở thư mục gốc repo nếu còn.

## Bước tiếp theo

Xem [hướng dẫn huấn luyện bbox trên GPU](../../docs/KEYBOARD_BBOX_RETRAIN.md) để đóng gói dataset và tiếp tục huấn luyện. Tài liệu đó không thực hiện huấn luyện cục bộ.
