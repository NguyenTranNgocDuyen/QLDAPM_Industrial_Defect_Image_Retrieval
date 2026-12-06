# Huấn luyện lại model bbox bàn phím trên GPU

Tài liệu này hướng dẫn đóng gói dataset Roboflow đã tái tạo và huấn luyện detector trên Colab hoặc Kaggle. Không huấn luyện trên máy cục bộ. Dataset bbox Roboflow có 644 train / 198 valid / 100 test2; ảnh valid/test2 chỉ dùng giám sát trong quá trình train, không phải đánh giá cuối.

## Đóng gói và tải lên

Gói `outputs/keyboard-training/keyboard_yolo.zip` chứa `images/`, `labels/` với ba split `train`, `valid`, `test2`, cùng `data_colab.yaml`. YAML dùng đường dẫn tương đối `path: .`, một lớp `keyboard`. Không có thư mục `excluded/` trong gói.

Tải ZIP lên Colab hoặc Kaggle, bật GPU trong notebook/session, rồi giải nén để `data_colab.yaml`, `images/` và `labels/` cùng nằm trong một thư mục. Ví dụ:

```bash
unzip keyboard_yolo.zip -d keyboard_yolo
cd keyboard_yolo
```

## Cài đặt và huấn luyện

```bash
pip install ultralytics
python -c "import ultralytics; print(ultralytics.__version__)"
yolo detect train data=data_colab.yaml model=yolov8n.pt imgsz=640 epochs=100 patience=20 batch=16 seed=0 project=runs/detect name=keyboard-bbox-gpu-v1
```

Phiên bản Ultralytics có trong môi trường cục bộ dùng để chuẩn bị tài liệu: **8.4.158**. Phiên bản trên Colab/Kaggle cần được ghi lại từ lệnh trên.

## Lưu model và ghi nhận phiên bản

Tải thư mục `runs/detect/keyboard-bbox-gpu-v1/weights/` về `runs/detect/keyboard-bbox-gpu-v1/weights/` trong repo, giữ nguyên `best.pt` và `last.pt`. Sau đó COPY `best.pt` thành:

```text
runs/detect/keyboard-bbox-gpu-v1/weights/keyboard_bbox_det_yolov8n_v1.pt
```

Tên riêng này là bản sao cạnh file do Ultralytics tạo. Cạnh model tạo file `keyboard_bbox_det_yolov8n_v1.md` ghi ngày train, dataset (644/198/100; tham chiếu `datasets/keyboard/REPRODUCE.md`), lệnh train đầy đủ, phiên bản Ultralytics, số epoch và kết quả đo. Không đặt model detect trong `image-processing/keyboard_vision/weights/`; localizer của repo cần model segment.

Quy ước đặt tên: `<đối tượng>_<chức năng>_<kiểu model>_<kiến trúc>_<phiên bản>.pt`.

| Chức năng | Ví dụ |
| --- | --- |
| Phát hiện hộp bàn phím | `keyboard_bbox_det_yolov8n_v1.pt` |
| Định vị bốn góc bằng mask | `keyboard_quad_seg_yolov8n_v1.pt` |

Giữ nguyên `best.pt`/`last.pt` do Ultralytics tạo trong `runs/.../weights/`; file tên riêng là bản copy cạnh đó. Tên phải có `det` hoặc `seg`. Không đặt file nào vào `keyboard_vision/weights/` nếu đó là model detect.

## Đo trên ảnh tự chụp

Bộ thử cũ trong `self-capture-smoke` có `gt.csv` một ảnh; bộ ảnh sạch hiện tại là `self-capture/raw` với 10 ảnh thuộc một group. Cả hai chưa đủ cho đánh giá độc lập theo nhóm, nên chưa thể kết luận H1/H2/H3.

```bash
python scripts/eval_bbox_vs_quad.py --weights runs/detect/keyboard-smoke-3/weights/best.pt --csv <gt.csv> --images outputs/keyboard-training/self-capture-smoke --out outputs/keyboard-training/eval-bbox-baseline
python scripts/eval_bbox_vs_quad.py --weights runs/detect/keyboard-bbox-gpu-v1/weights/keyboard_bbox_det_yolov8n_v1.pt --csv <gt.csv> --images outputs/keyboard-training/self-capture-smoke --out outputs/keyboard-training/eval-bbox-gpu-v1
```

So sánh IoU và excess giữa hai kết quả. Nếu IoU tăng và excess giảm rõ, kết quả phù hợp với H1 (train chưa đủ), chưa cần sửa nhãn. Nếu box vẫn lỏng trên laptop và contact sheet audit cho thấy cách gán box laptop không nhất quán, H2/H3 còn có thể giải thích kết quả; khi đó cần thêm nhãn nhất quán từ ảnh tự chụp. Kết quả chỉ so sánh theo cặp trên cùng một cảnh, không phải đánh giá độc lập; bộ 11 ảnh hiện có đều thuộc cùng một cảnh.

mAP trên valid/test2 Roboflow chỉ để giám sát, không phải kết quả đánh giá cuối. Ngưỡng IoU >= 0.7 là mốc tham khảo ban đầu.

## Giai đoạn sau (chưa thực thi)

Khi đã có đủ ảnh tự chụp từ các nhóm cảnh độc lập, có thể dùng tứ giác đã gán nhãn để sinh bbox nhất quán bằng hộp bao của bốn góc. Chia dữ liệu theo `group_id` để không cho nhóm đánh giá lọt vào train. Sau đó tạo dataset segmentation từ quad bằng `image-processing/scripts/keyboard/make_quad_dataset.py` và huấn luyện model segment, đặt tên theo quy ước, ví dụ `keyboard_quad_seg_yolov8n_v1.pt`. Không thực hiện các bước này trong lần chuẩn bị hiện tại.

Điều kiện đề xuất trước khi dùng để train/evaluate segmentation: ít nhất 40 ảnh có nhãn thuộc ít nhất 5 nhóm cảnh độc lập đã xác minh; dành nguyên nhóm cho validation/test và không để các nhóm đánh giá lọt vào train. Với nhóm hiện tại chưa xác định được, bộ nhãn chưa đạt điều kiện.

## YOLO segmentation cho Model 1 (Colab/Kaggle; chưa đủ dữ liệu để train)

Chỉ dùng sau khi đạt ít nhất 40 ảnh sạch thuộc ít nhất 5 nhóm độc lập, đã review overlay. Hiện 10 ảnh `self-capture/raw` cùng thuộc một group; chúng không đủ để tạo train/val/test và không được dùng để train.

1. Tạo bộ dữ liệu từ ảnh đã gán nhãn và provenance có `group_id`, chạy từ `image-processing/`:

   ```bash
   python -m scripts.keyboard.make_quad_dataset --real <raw-images> --provenance <provenance.csv> --out <quad-dataset>
   ```

   Pipeline chia nguyên nhóm, dành nhóm tự chụp cho val/test và dừng nếu không đủ ít nhất hai nhóm độc lập. Với 8 nhóm, `--val 0.125 --test 0.25` cho 5 train / 1 val / 2 test; kiểm tra kết quả split trước khi train.

2. Trên Colab hoặc Kaggle, cài PyTorch theo runtime GPU đang dùng, cài Ultralytics, đưa dataset lên máy và chọn accelerator GPU. Không chạy train trên máy phát triển:

   ```bash
   pip install ultralytics
   python -m scripts.keyboard.train_quad_localizer --data <quad-dataset>/data.yaml --device 0 --base yolo11n-seg.pt --output-name keyboard_quad_seg_yolo11n_v1.pt
   ```

   `--device 0` chọn GPU CUDA; dùng `--device cpu` chỉ để kiểm tra cấu hình nhỏ, không phải khuyến nghị train. Script nhận `--epochs`, `--imgsz`, `--batch`; PyTorch/CUDA phải tương thích với runtime. Trọng số tốt nhất được copy vào `image-processing/keyboard_vision/weights/keyboard_quad_seg_yolo11n_v1.pt`.

3. Khi triển khai, trỏ tới checkpoint có phiên bản bằng `KEYBOARD_QUAD_WEIGHTS`; không đổi tên checkpoint thành tên mặc định:

   ```powershell
   $env:KEYBOARD_QUAD_WEIGHTS = 'C:\path\to\keyboard_quad_seg_yolo11n_v1.pt'
   ```

   Nếu file không tồn tại hoặc thiếu Ultralytics, localizer sẽ cảnh báo rõ và dùng OpenCV baseline. Đây không phải kết quả của model segmentation.
