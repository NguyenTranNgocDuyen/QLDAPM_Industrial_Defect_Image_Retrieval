# Model 1: Định vị và nắn phối cảnh bàn phím

## 1. Mục tiêu

Từ một ảnh đầu vào, tìm vùng ngoài của bàn phím, xác định bốn góc theo thứ tự
`top-left → top-right → bottom-right → bottom-left`, rồi dùng homography để
biến vùng đó thành ảnh chữ nhật nhìn gần chính diện.

Đầu ra tối thiểu cần có:

- trạng thái phát hiện thành công hoặc không đủ bằng chứng;
- bốn góc trên ảnh nguồn, theo một quy ước thứ tự cố định;
- ảnh đã nắn phối cảnh;
- ảnh debug vẽ tứ giác và nhãn bốn góc;
- confidence/điểm chất lượng có thể giải thích và thời gian xử lý.

Model 1 chỉ giải quyết định vị bàn phím và hiệu chỉnh phối cảnh. Nó không kết
luận phím hỏng, thiếu phím hoặc sai layout.

## 2. Hiện trạng trong repository

- `image-processing/defect_vision/perspective.py` đã có `order_corners()` và
  `correct_perspective()` để kiểm tra/sắp xếp bốn góc và thực hiện warp.
- `docs/phase-02-perspective-correction.md` hướng dẫn thử phép warp với bốn điểm
  nhập thủ công. Tài liệu chọn manual points làm baseline trước khi bật tìm góc
  tự động.
- `image-processing/keyboard_vision/pipeline.py` có
  `ContourKeyboardLocalizer`, nhưng nó chỉ lấy crop hình chữ nhật; nó không trả
  về tứ giác phối cảnh.
- `image-processing/keyboard_vision/keyboard_api.py` hiện lưu crop này thành
  `rectified.png`. Đây chưa phải ảnh được hiệu chỉnh bằng homography.
- `keyboard_api.py` ghi rõ worker không import phone-damage code. Các primitive
  tổng quát hiện nằm trong `image-processing/shared_vision/perspective.py`; worker
  bàn phím dùng package này để giữ ranh giới với phone-damage code.
- `image-processing/_proto_body_corners.py` là prototype ghi rõ dùng thử cho
  thân điện thoại. Chỉ tham khảo cách xử lý contour/tứ giác; không dùng nguyên
  prototype làm bộ phát hiện bàn phím.
- Dataset BSX/RSI hiện có nhãn hư hỏng `dameged-keys`, không có nhãn bốn góc
  ngoài bàn phím. RSI là tập con ảnh của BSX. Thư mục
  `keyboard-key-detection/dataset_final` hiện trống. Không thể dùng các nhãn
  hư hỏng này để huấn luyện trực tiếp corner detector.

Vì chưa có nhãn góc, nên bắt đầu bằng OpenCV contour baseline. Nếu yêu cầu cuối
cùng bắt buộc phải là model học sâu, cần bổ sung và kiểm duyệt nhãn góc/tứ giác
cho ảnh trước khi huấn luyện.

## Quy ước góc

**Đối tượng gán nhãn: viền ngoài của toàn bộ cụm phím**, bao gồm tất cả các phím,
hàng chức năng trên cùng và numpad nếu có. Không gồm màn hình, palm rest,
touchpad, bản lề hay viền thân máy. Với bàn phím rời, lấy viền ngoài của cụm
phím theo cùng quy ước.

Bốn góc có thứ tự cố định TL → TR → BR → BL theo vị trí trên ảnh nguồn (không
theo hướng chữ trên phím). Tứ giác phải theo ranh giới ngoài của cụm phím.

- NumPad có/không có: lấy toàn bộ cụm phím hiện hữu; không mở rộng sang phần thân máy.
- Hàng chức năng trên cùng: tính vào cụm phím. Phím nguồn chỉ tính nếu nằm trong
  cụm phím theo thiết kế; phím nguồn riêng biệt trên thân máy không tính.
- Bàn phím nghiêng: lần theo ranh giới ngoài nhìn thấy của cụm phím, không suy
  ra hình chữ nhật theo hướng chữ hoặc theo cạnh laptop.
- Góc bị che hoặc nằm ngoài khung: loại ảnh khỏi train/val/test; không ước lượng,
  không đoán. Ảnh mờ hoặc không nhìn thấy đủ cả bốn góc cũng bị loại.
- Nhiều bàn phím: chỉ gán một bàn phím mục tiêu đã xác định trước và ghi `multi`;
  nếu không thể xác định nhất quán thì loại ảnh.

## 3. Quyết định phải thống nhất trước khi code

1. Ranh giới ngoài của cụm phím là đối tượng, không phải thân laptop.
2. Bốn góc thuộc tọa độ ảnh nguồn, theo TL, TR, BR, BL.
3. Khi thiếu bằng chứng cho đủ bốn góc, trả `insufficient_evidence`; không warp
   theo tứ giác đoán bừa.
4. Bàn giao ảnh đã nắn qua asset `rectifiedKeyboardImage`. Không đổi âm thầm
   tọa độ `displayImage` hay defect boxes hiện có.
5. Nếu một bước sau chạy detection trên ảnh đã nắn, cần xác định rõ bbox thuộc
   tọa độ ảnh nào; hoặc biến đổi bbox ngược về ảnh nguồn trước khi trả API.

## 4. Các bước triển khai

### Bước A — Tạo baseline ảnh thủ công

Làm việc từ thư mục `image-processing`. Chạy CLI hiện có trên một ảnh thật và
chọn bốn góc bằng pixel trên ảnh gốc:

```powershell
python -m defect_vision.perspective_cli `
  --input path\to\keyboard.jpg `
  --points "118,74;1060,93;1108,676;82,651" `
  --output-dir outputs\thuy-model1-manual
```

Thay điểm ví dụ bằng điểm của ảnh bạn dùng. `--points` chấp nhận bốn cặp `x,y`
phân tách bằng dấu chấm phẩy; hàm `order_corners()` tự sắp thứ tự trước khi
warp. Nếu cần xem các tham số CLI:

```powershell
python -m defect_vision.perspective_cli --help
```

Mở ảnh gốc, preview bốn góc và ảnh `corrected`/`before-after` trong output.
Xác nhận phép warp đúng trước khi làm thuật toán tự tìm góc. CLI này còn có
nhánh `--auto`/segmentation dành cho pipeline điện thoại; không coi model điện
thoại đó là keyboard detector.

### Bước B — Tạo bộ ảnh đánh giá và ground truth

Chọn ảnh bàn phím đa dạng: chính diện, nghiêng nhẹ/vừa/mạnh, nền rối, bóng,
phản sáng, bị che một phần và ảnh chất lượng thấp. Với mỗi ảnh đánh giá, ghi
4 góc ngoài bằng tọa độ pixel ảnh nguồn theo cùng thứ tự TL/TR/BR/BL. Có thể
ghi vào CSV, ví dụ:

```csv
image,tl_x,tl_y,tr_x,tr_y,br_x,br_y,bl_x,bl_y,notes
sample_001.jpg,118,74,1060,93,1108,676,82,651,front-right-oblique
```

Giữ ground truth/debug output trong `outputs/` hoặc thư mục local bị ignore;
không commit ảnh dataset hay ZIP lên Git. Nếu chưa có số lượng ảnh được nhóm
quy định, chọn một tập nhỏ đại diện để phát triển rồi mở rộng trước khi kết
luận.

### Bước C — Viết bộ định vị tứ giác bàn phím

Đặt thuật toán bàn phím trong `image-processing/keyboard_vision/`, tách khỏi
phone pipeline. Gợi ý chia thành `KeyboardQuad`/kết quả định vị và một
`KeyboardQuadLocalizer` riêng, để có thể thay đổi thuật toán mà không viết lại
warp.

Baseline contour có thể theo thứ tự sau:

1. Kiểm tra ảnh đầu vào, chuyển grayscale và resize tạm thời nếu ảnh quá lớn;
   nhớ giữ hệ số để quy đổi góc về độ phân giải ảnh nguồn.
2. Tạo cạnh bằng blur nhẹ + Canny và/hoặc các ngưỡng sáng/tối phù hợp. Đóng
   morphology để nối cạnh bàn phím bị đứt.
3. Lấy contour ngoài, convex hull và xấp xỉ đa giác bằng `approxPolyDP`.
4. Chỉ giữ tứ giác lồi, có bốn đỉnh phân biệt, diện tích/tỷ lệ hợp lý, không
   suy biến và nằm trong ảnh. Dùng `order_corners()` để chuẩn hóa thứ tự.
5. Xếp hạng ứng viên bằng nhiều tín hiệu: diện tích, tỷ lệ bàn phím, độ lồi,
   độ gần với cạnh quan sát được và mức phủ của vùng phím. Tránh chọn contour
   lớn nhất mà không kiểm tra; nền/bàn/khung ảnh có thể lớn hơn bàn phím.
6. Trả góc + confidence + lý do/debug. Nếu tứ giác sai hình học hoặc điểm thấp,
   từ chối phát hiện và yêu cầu xem lại.

Đưa ngưỡng thay đổi được vào `image-processing/keyboard_vision/config.py` và
tăng `CONFIG["version"]` khi đổi bộ ngưỡng để kết quả có thể truy vết. Không
hard-code nhiều hằng số rải rác trong localizer.

### Bước D — Gọi perspective correction

Khi đã có tứ giác hợp lệ, dùng các primitive trong
`image-processing/shared_vision/perspective.py`. Không import
`defect_vision.perspective` vào keyboard worker vì việc đó có thể kéo theo
`phone_segmenter`. Không đưa `PhoneSegmenter`, model phone hay corner expansion
vào worker bàn phím.

Ví dụ sau minh họa API phép toán sau khi đã đặt nó ở package dùng chung phù
hợp:

```python
from shared_vision.perspective import correct_perspective, draw_corners

preview = draw_corners(image, corners)
rectified = correct_perspective(image, corners)
rectified_image = rectified.image
```

`rectified` cũng chứa `ordered_corners`, `transform_matrix`, kích thước output
và thời gian warp. Ghi ảnh preview và ảnh nắn để xem xét. Tôn trọng lỗi
`PerspectiveCorrectionError`; lỗi này nên dẫn tới trạng thái không đủ bằng
chứng, không nên biến thành HTTP 500 chung nếu đầu vào chỉ không tạo được tứ
giác hợp lệ.

### Bước E — Tích hợp vào keyboard worker/API

Trong `keyboard_api.py`, thay luồng `roi, confidence, origin` bằng kết quả có
bốn góc. Sau đó:

1. Lưu `source.png` như hiện tại.
2. Lưu ảnh có góc đánh dấu để debug.
3. Lưu `rectified.image` thành asset `rectified.png` và trả URL qua trường
   `assets.rectifiedKeyboardImage` đang có trong contract.
4. Đưa ảnh đã nắn tới bước tiếp theo chỉ khi bước đó cần góc nhìn chuẩn.
5. Giữ defect bbox ở tọa độ nguồn theo schema hiện tại, hoặc viết và ghi rõ
   phép chiếu ngược nếu detector chạy trên ảnh nắn.
6. Không tự thêm trường API mới nếu chưa cập nhật
   `contracts/keyboard-inspection-result.schema.json`, backend/client và tài
   liệu tích hợp cùng lúc. Nếu chỉ cần thể hiện góc cho demo, ảnh debug có thể
   là bằng chứng ban đầu.

`keyboard_api.py` hiện đặt `displayImage.coordinateSpace` là `processed` và
schema định nghĩa bbox là `source`. Giữ ranh giới tọa độ rõ ràng khi tích hợp;
đây là chỗ dễ khiến overlay bị lệch sau warp.

### Bước F — Đánh giá và tinh chỉnh

Chạy cùng thuật toán trên các ảnh ground truth ở Bước B. Xem bằng mắt từng
preview và ghi nhận lỗi theo nhóm: không tìm thấy, nhầm vật thể, corner lệch,
bị cắt mất bàn phím, warp sai hướng hoặc thất bại do che khuất/nền.

Để so sánh định lượng, dùng sai số góc chuẩn hóa theo đường chéo ảnh:

```text
mean_corner_error = mean(distance(predicted_corner, true_corner)) / image_diagonal
```

Ghi thêm tỷ lệ ảnh tìm được tứ giác hợp lệ, tỷ lệ warp dùng được theo review,
thời gian định vị/warp và các trường hợp lỗi. Chọn ngưỡng chấp nhận cùng nhóm;
không tự kết luận chất lượng chỉ từ một ảnh demo. So sánh thêm với baseline
manual warp để tách lỗi tìm góc khỏi lỗi homography.

### Prototype xử lý ảnh cổ điển

Các primitive dùng chung nằm trong `image-processing/keyboard_vision/rectify.py`:
`find_corners()`, `order_points()` và `warp()`. CLI chạy đệ quy qua thư mục ảnh
nằm trong `image-processing/scripts/run_rectify_classic.py`. Từ thư mục
`image-processing`, chạy trên một thư mục mẫu đã chọn:

```powershell
python -m scripts.run_rectify_classic --input path\to\sample-images
```

Mặc định kết quả vào `outputs/keyboard-classic/`; có thể đổi bằng `--output`.
`summary.csv` ghi `approx4`, `minarearect` hoặc `fail`. `approx4` chỉ cho biết
thuật toán tìm được ứng viên có bốn đỉnh, không xác nhận đó là đúng mép bàn
phím. `minarearect` là hình chữ nhật xoay dự phòng, không phải tứ giác phối
cảnh chính xác. Cần xem các ảnh `*_compare.jpg` bằng mắt trước khi kết luận.

### VOC sang YOLO cho detector bbox thử nghiệm

`scripts/voc_to_yolo.py` chuyển riêng bộ Roboflow
`KEYBOARD.v1i.voc` từ Pascal VOC sang YOLO detection, tạo `data.yaml`,
`report.txt`, `source_map.csv` và `duplicate_review.csv`. Chạy từ thư mục gốc repo:

```powershell
python scripts/voc_to_yolo.py `
  --src "C:\Users\Admin\Pictures\keyboard\KEYBOARD.v1i.voc" `
  --dst "data\keyboard_yolo" `
  --duplicate-decisions "outputs\keyboard-training\keyboard_duplicate_review.csv" `
  --splits train valid test2
```

Trong CSV review, điền `drop_train` cho ảnh train đã xác nhận trùng,
`keep_train` cho cặp không trùng; các dòng `review` chưa bị loại. Chạy lại với
`--drop-duplicates` để chỉ bỏ bản train đã duyệt khỏi dataset YOLO. Ảnh VOC gốc
không bị xóa; report và `source_map.csv` ghi trạng thái loại.

Ảnh đầu vào có tên dài; ảnh bản sao trong dataset YOLO dùng tên ngắn và
`source_map.csv` giữ ánh xạ về tên nguồn. `data/keyboard_yolo/` bị Git bỏ qua.
Dataset này chỉ cung cấp bbox cho detector/cropper, không huấn luyện trực tiếp
được model bốn góc. Split `valid` Roboflow có thể dùng tạm để chọn checkpoint
hoặc early stopping cho thử nghiệm bbox; không báo cáo nó như kết quả đánh giá
cuối. `test2` Roboflow không thay thế đánh giá cuối trên ảnh tự chụp thuộc các
nhóm độc lập. Nguồn và giấy phép CC BY 4.0 được ghi trong
`datasets/keyboard/DATASET_CARD.md`.

## 5. Cách chạy worker để xem tích hợp

Từ thư mục `image-processing`:

```powershell
python -m keyboard_vision.keyboard_api --port 8001
```

Gửi ảnh qua backend theo luồng đã có hoặc gọi worker trực tiếp theo hướng dẫn
trong `docs/KEYBOARD_INSPECTION.md`. Kiểm tra response có asset rectified, mở
được ảnh đó, và ảnh nguồn vẫn được lưu nguyên vẹn.

## 6. Tiêu chí hoàn thành

- Bốn góc đầu ra đúng thứ tự, tọa độ thuộc ảnh nguồn và tạo thành tứ giác lồi
  hợp lệ.
- Ảnh đầu ra được warp từ đúng bốn góc bằng module perspective dùng chung.
- Có preview góc và ảnh rectified để người khác kiểm tra.
- Các ca góc không rõ được từ chối an toàn, kèm lý do.
- Đánh giá trên tập ảnh đại diện có ground truth; báo cáo sai số, tỷ lệ thành
  công, latency và failure cases.
- Contract/API và hệ tọa độ bbox không bị mơ hồ hoặc lệch sau hiệu chỉnh.
- Dataset và ảnh đánh giá bị ignore không được thêm vào commit.
- Tóm tắt thay đổi, lệnh chạy và giới hạn được ghi trong pull request.

## 7. Git workflow trên nhánh `thuy`

Bạn đang làm trên nhánh `thuy`. Trước và sau mỗi giai đoạn kiểm tra:

```powershell
git status --short --branch
```

Chỉ stage mã nguồn/tài liệu liên quan, không dùng `git add .` khi đang có
dataset local. Ví dụ khi đã hoàn tất:

```powershell
git add image-processing/keyboard_vision docs/MODEL1_KEYBOARD_RECTIFICATION.md
git commit -m "feat(keyboard): detect corners and rectify image"
git push -u origin thuy
```

Repository có tài liệu Jira cũ ghi Train Keyboard đang `On Hold`/`Unassigned`.
Do bạn đã được giao Model 1, hãy để người phụ trách dự án cập nhật trạng thái
phạm vi/Jira nếu cần; không mở rộng task này sang huấn luyện toàn bộ model lỗi
bàn phím nếu chưa được giao.

## 8. File tham khảo

- [`image-processing/defect_vision/perspective.py`](../image-processing/defect_vision/perspective.py)
- [`image-processing/defect_vision/perspective_cli.py`](../image-processing/defect_vision/perspective_cli.py)
- [`image-processing/keyboard_vision/pipeline.py`](../image-processing/keyboard_vision/pipeline.py)
- [`image-processing/keyboard_vision/keyboard_api.py`](../image-processing/keyboard_vision/keyboard_api.py)
- [`contracts/keyboard-inspection-result.schema.json`](../contracts/keyboard-inspection-result.schema.json)
- [`docs/phase-02-perspective-correction.md`](phase-02-perspective-correction.md)
- [`docs/KEYBOARD_INSPECTION.md`](KEYBOARD_INSPECTION.md)
- [`docs/JIRA_WORKFLOW_AND_PLAN.md`](JIRA_WORKFLOW_AND_PLAN.md)

## 9. YOLO-seg Model 1 — current runtime (2026-12-06)

> The default runtime is promoted to `model1_keyboard_rectification.pt` (renamed from `keyboard_quad_seg_yolo11n_abc_run800_20261206.pt`) with profile `ab_run800_staging` and `imgsz=640`. OpenCV fallback is disabled for this profile; missing weights, initialization errors, or guard rejection fail closed as `insufficient_evidence`. The user explicitly requested promotion after the earlier A+B checkpoint failed its one-time holdout. That holdout result does not evaluate the current A+B+C checkpoint. The holdout is consumed; the promoted checkpoint has no independent blind holdout result.

Model 1 uses YOLO-seg to predict a keyboard mask and convert it to a validated quadrilateral, then applies the shared homography in `shared_vision.perspective`. The promoted checkpoint and evidence are documented in [`MODEL1_PROMOTION_20261206_VI.md`](MODEL1_PROMOTION_20261206_VI.md).

### Data preparation and training

Training instructions below describe how to reproduce or extend the model; they do not imply that no checkpoint is available. Set `KEYBOARD_QUAD_WEIGHTS` only to select a different version. The production default is configured in `image-processing/keyboard_vision/runtime_config.py`.

## 10. Pilot gán nhãn, provenance và chia tập

Chạy công cụ từ thư mục `image-processing`. Danh sách pilot có thể giới hạn bằng `--list-file`; không dùng nhãn XML `computer-keyboard` hoặc `dameged-keys` làm nhãn góc. Mỗi nhãn góc phải được người gán kiểm tra và xác nhận bằng Enter. Công cụ tạo YOLO-seg `.txt` cạnh ảnh và cập nhật `gt.csv`.

```powershell
python -m scripts.keyboard.label_quad <keyboard-folder> `
  --list-file ..\outputs\keyboard-training\pilot10.txt `
  --csv <keyboard-folder>\gt.csv `
  --provenance ..\outputs\keyboard-training\provenance.csv
```

Ground truth lưu tọa độ pixel ảnh gốc. Khi đã gán nhãn, kiểm tra overlay trên mẫu 10%:

```powershell
python -m scripts.keyboard.check_quad_labels `
  --csv <keyboard-folder>\gt.csv `
  --images <keyboard-folder> `
  --out ..\outputs\label-check `
  --fraction 0.10
```

Overlay đánh dấu tứ giác đáng ngờ như góc ngoài ảnh, tứ giác lõm/giao chéo, thứ tự lật hoặc không theo TL/TR/BR/BL. Người gán vẫn cần xem ảnh đầu ra bằng mắt.

Ghi từng ảnh vào `provenance.csv` với nguồn, giấy phép, `group_id`, quyết định và ghi chú. Ảnh Roboflow CC BY 4.0 chỉ dùng train và cần ghi tác giả/nguồn; nhãn gốc VOC chỉ là bbox/class. Ảnh tải web hoặc screenshot chưa xác minh nguồn/quyền phải để `hold`, không gán nhãn. Ảnh sản phẩm/crop chỉ có thể vào train. Chỉ ảnh tự chụp có nguồn rõ mới đủ điều kiện val/test. Mỗi ảnh trong cùng laptop/cảnh hoặc chuỗi gần trùng phải giữ cùng `group_id` và cùng một split.

Chạy kiểm thử chuyển đổi tọa độ từ thư mục `image-processing`:

```powershell
python -m pytest tests/test_label_quad.py -q
```

Label status is updated only after a human confirms an image with Enter. The tool changes `label_status` from `unlabeled` to `labeled` and preserves `decision`, including `hold`. A `--list-file` may include hold images; these labels remain held out of dataset generation by default.

Dataset generation requires `--provenance`. It excludes `hold` rows by default and accepts them only with `--include-hold`, placing them in train only. Roboflow `train_only` images also stay in train. Validation and test are created only from labeled `val_test_candidate` images with independent self-captured `group_id` values; all images in a group stay together. The generator requires at least two such groups and keeps synthetic images in train.

```powershell
python -m scripts.keyboard.make_quad_dataset --real <keyboard-folder> `
  --provenance ..\outputs\keyboard-training\provenance.csv `
  --out ..\datasets\keyboard\quad_dataset

# Opt in to labeled hold images; these still enter train only.
python -m scripts.keyboard.make_quad_dataset --real <keyboard-folder> `
  --provenance ..\outputs\keyboard-training\provenance.csv `
  --include-hold --out ..\datasets\keyboard\quad_dataset-with-hold
```

### Checkpoint có phiên bản và ngưỡng đánh giá

Chưa đủ dữ liệu để huấn luyện segmentation hiện tại; xem quy trình Colab/Kaggle
trong [KEYBOARD_BBOX_RETRAIN.md](KEYBOARD_BBOX_RETRAIN.md). Dùng tên checkpoint
có phiên bản, ví dụ `keyboard_quad_seg_yolo11n_v1.pt`, và trỏ tới nó bằng
`KEYBOARD_QUAD_WEIGHTS` thay vì đổi tên file thành tên mặc định. Nếu checkpoint
không tồn tại hoặc thiếu `ultralytics`, localizer cảnh báo rõ và dùng OpenCV
baseline.

`eval_keyboard_quad.py` nhận `group_id` từ CSV và ghi metric theo nhóm cùng
overlay và ảnh warp. `--ok-error` (sai góc / đường chéo ảnh) và `--min-iou` là
tham số cấu hình để nhóm duyệt; giá trị mặc định chỉ để khởi động, chưa phải
ngưỡng đạt đã chốt. Báo cáo thêm tỷ lệ pipeline không tạo được tứ giác.



## 11. Contract Model 1 và quy tắc tích hợp

Contract chuẩn là `contracts/keyboard-inspection-result.schema.json`. Kết quả định vị Model 1 nằm trong object `localization`; đây là nguồn trạng thái chuẩn. `keyboard.detected` là mirror tương thích và `keyboard.confidence` là alias của confidence định vị.

### Trạng thái định vị

- `localization.status = detected` khi có đủ bốn góc tạo thành tứ giác hợp lệ. `localization.corners` có đúng bốn phần tử theo thứ tự `TL`, `TR`, `BR`, `BL`.
- `localization.status = insufficient_evidence` khi không tạo được tứ giác hợp lệ. Khi đó `corners` là `null`; không warp từ góc ước lượng. `rejectionReasons` giải thích nguyên nhân. Định vị có thể `detected` trong khi kết quả kiểm tra tổng thể vẫn `insufficient_evidence` nếu bước sau thiếu bằng chứng, ví dụ thiếu lưới phím.
- Các góc là tọa độ pixel có thể là số thực trên ảnh đã chuẩn hóa hướng EXIF được trả bởi `sourceImage`. Gốc `(0,0)` ở góc trên trái; `x` tăng sang phải, `y` tăng xuống dưới; miền hợp lệ là `0..width-1` và `0..height-1`. Tọa độ không chuẩn hóa theo tỷ lệ. `coordinateSpace` luôn là `source`.
- `TL/TR/BR/BL` là nhãn theo vị trí trên ảnh nguồn, không theo chiều đọc của bàn phím. Mảng có thứ tự cố định và mỗi phần tử cũng mang `label` tường minh.

### Quy tắc tứ giác hợp lệ

Tứ giác phải có bốn điểm hữu hạn trong giới hạn ảnh, lồi, không tự giao, diện tích dương và sắp xếp được bằng `order_corners()` thành TL/TR/BR/BL. Với YOLO-seg, polygon mask được lấy convex hull và xấp xỉ thành bốn đỉnh; sau đó phải qua kiểm tra diện tích và góc theo cấu hình `CONFIG["quad"]`. OpenCV áp dụng các kiểm tra hình học, tỷ lệ diện tích, tỷ lệ cạnh và ngưỡng confidence heuristic trong cùng cấu hình. Không dùng bbox chữ nhật thay cho tứ giác hợp lệ.

### Ảnh và asset

- `sourceImage` trỏ tới ảnh đầu vào đã giải mã và áp dụng hướng EXIF; đây là hệ tọa độ của `localization.corners`.
- `assets.rectifiedKeyboardImage` trỏ tới ảnh homography được tạo từ chính bốn góc trên ảnh nguồn. URL là `null` nếu ảnh nắn chưa được lưu thành asset, chẳng hạn homography thất bại hoặc pipeline dừng trước bước lưu ảnh. Kích thước ảnh nắn không làm thay đổi tọa độ góc đã trả.
- `assets.localizationDebugImage` là ảnh PNG trong hệ ảnh nguồn, vẽ tứ giác và nhãn góc khi định vị `detected`; nếu định vị bị từ chối, asset có thể là ảnh nguồn không chú thích. Asset có thể `null` nếu không được tạo.
- `assets.annotatedImage` là ảnh hiển thị/đánh dấu kết quả kiểm tra. `assets.keyGridDebugImage` là ảnh debug lưới trên ảnh đã nắn. Hai ảnh này không phải hệ tọa độ cho `localization.corners`.
- URL asset có thể vắng (`null`) trước khi bước tương ứng tạo ảnh. `displayImage.coordinateSpace` mô tả ảnh hiển thị, không thay thế `localization.coordinateSpace`.

### Confidence, lý do và thời gian

- `localization.confidence` nằm trong `[0,1]`. `confidenceMeaning` xác định cách hiểu: `opencv_geometric_heuristic` là điểm heuristic tổng hợp, không phải xác suất đã hiệu chuẩn; `yolo_seg_model_score` là confidence của instance YOLO-seg được chọn, không khẳng định đã hiệu chuẩn; `not_available` dùng khi quality gate từ chối ảnh trước khi chạy localizer. Không so sánh trực tiếp hai loại điểm khác nghĩa.
- `rejectionReasons` là mảng chuỗi; rỗng khi định vị thành công, có ít nhất một lý do khi `insufficient_evidence`.
- `localization.elapsedMs` là mili giây đo bằng đồng hồ monotonic cho toàn bước định vị. Khi YOLO-seg gọi fallback, thời gian gồm lượt YOLO và OpenCV. `processing.totalMs` là tổng thời gian xử lý request tính bằng mili giây.

### Fallback YOLO-seg → OpenCV

Dùng OpenCV khi YOLO-seg không có mask, polygon mask không chuyển được thành tứ giác hợp lệ, hoặc inference YOLO-seg phát sinh lỗi. OpenCV phải tự thỏa điều kiện tứ giác hợp lệ ở trên. Nếu OpenCV thành công, trả `status: detected`, góc từ OpenCV, `source: opencv_fallback` và confidence theo heuristic OpenCV; `rejectionReasons` rỗng vì kết quả cuối cùng hợp lệ. Nếu OpenCV không tìm được tứ giác, trả `insufficient_evidence`, `corners: null`, `source: opencv_fallback` và lý do từ chối của OpenCV; không trả góc YOLO không hợp lệ. Nếu thiếu YOLO weights/Ultralytics khi khởi tạo, worker chọn OpenCV làm localizer chính (`source: opencv`), không gọi đây là fallback cho request.

### Ví dụ response (rút gọn)

```json
{
  "status": "insufficient_evidence",
  "sourceImage": {"url": "/api/keyboard-inspections/<id>/assets/source.png", "width": 1280, "height": 720, "coordinateSpace": "source"},
  "localization": {
    "status": "detected",
    "corners": [
      {"label": "TL", "x": 120.5, "y": 80},
      {"label": "TR", "x": 1160, "y": 92},
      {"label": "BR", "x": 1172, "y": 650},
      {"label": "BL", "x": 105, "y": 638}
    ],
    "coordinateSpace": "source",
    "confidence": 0.87,
    "confidenceMeaning": "opencv_geometric_heuristic",
    "rejectionReasons": [],
    "source": "opencv_fallback",
    "elapsedMs": 42.7
  },
  "assets": {
    "rectifiedKeyboardImage": null,
    "localizationDebugImage": "/api/keyboard-inspections/<id>/assets/localization_debug.png",
    "keyGridDebugImage": null
  }
}
```

Ví dụ minh họa định vị thành công nhưng bước kiểm tra tiếp theo thiếu bằng chứng; `status` cấp response không đồng nghĩa `localization.status`. Backend Java lưu/chuyển tiếp JSON worker nguyên dạng trong `analysisJson`; client đọc schema để phân biệt hai trạng thái và hệ tọa độ.


## 12. Quy ước tích hợp worker → backend → Flutter

- URL trong `sourceImage.url`, `displayImage.url` và mọi asset khác `null` đều là URL công khai của backend: `/api/keyboard-inspections/{inspectionId}/assets/{filename}`. Backend phục vụ route này và proxy nội bộ tới worker `/api/keyboard-assets/{inspectionId}/{filename}`. Flutter chỉ ghép URL công khai với `baseUrl` backend; URL worker cũ trong history được chuyển đổi sang route công khai.
- Ảnh đã nắn và ảnh debug được lưu trước khi worker trả URL. Nếu file chưa được tạo, asset tương ứng là `null`. Worker coi lỗi ghi ảnh là lỗi xử lý, không trả URL giả.
- `localization.status` là trạng thái định vị chuẩn. `keyboard.detected` được giữ để tương thích và phải bằng `localization.status == detected` trên mọi response kết quả, kể cả khi warp lỗi hoặc lưới phím thiếu. `keyboard.confidence` là alias có cùng giá trị với `localization.confidence`; cách diễn giải chỉ lấy từ `localization.confidenceMeaning`.
- `/health` khởi tạo hoặc đọc localizer đang cache để báo trạng thái thực tế. Nếu file weights có nhưng import, checkpoint hoặc khởi tạo YOLO lỗi, worker cảnh báo, chọn OpenCV; `/health` báo `opencv_contour_baseline`.
- YOLO-seg sắp mask theo confidence giảm dần và thử lần lượt. Dùng mask đầu tiên tạo được tứ giác hợp lệ. Chỉ fallback OpenCV khi không mask nào hợp lệ hoặc inference/hậu xử lý lỗi. Confidence không hữu hạn hoặc ngoài `[0,1]` không được dùng làm kết quả.
- `processing.preprocessingMs` đo decode, chuẩn hóa EXIF, lưu source và quality gate; `inferenceMs` đo localizer cùng phát hiện/lập hàng phím; `postprocessingMs` đo warp, hình học, vẽ và lưu asset; `totalMs` đo từ đầu xử lý worker đến lúc dựng xong response, không gồm truyền HTTP. Mọi giá trị tính bằng mili giây, dùng đồng hồ monotonic. `localization.elapsedMs` gồm chọn/khởi tạo localizer và bước định vị.
- Kết quả nghiệp vụ dùng `contracts/keyboard-inspection-result.schema.json`. HTTP lỗi dùng `contracts/keyboard-inspection-error.schema.json` với `{success:false,error,message,timestamp}`. Worker trả 400 cho request rỗng/sai Content-Length, 413 cho file quá lớn, 422 cho bytes không phải ảnh hợp lệ, 404 cho endpoint/asset không tồn tại và 500 cho lỗi xử lý. Backend giữ HTTP status và chuyển lỗi về cùng cấu trúc; Flutter ném `KeyboardInspectionException` gồm status, mã lỗi và message thay vì parse nhầm thành kết quả.
- Response cũ trong history có thể thiếu `localization` và asset mới; Flutter giữ các trường này optional để đọc dữ liệu cũ. Schema kết quả áp dụng cho response thành công mới, schema lỗi áp dụng cho error envelope.
