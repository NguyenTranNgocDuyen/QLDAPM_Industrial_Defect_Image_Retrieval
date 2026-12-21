# Model 3 — Phát hiện keycap lắp sai vị trí

Phần của **Khoa và Hân** kiểm tra 26 ô phím chữ trên cụm **US ANSI QWERTY**. Hỗ trợ full-size, TKL và compact dùng cụm chính 15u hoặc biến thể 14,5u có phím cuối mỗi hàng hẹp hơn 0,5u. Hai mẫu giữ nguyên vị trí của 26 ô chữ. Phát hiện được báo ở cấp từng ô, ví dụ ô dành cho `Q` đọc được `W`. Vùng đánh dấu nằm trên ảnh gốc để người dùng đối chiếu.

## 1. Phương pháp

1. **Đầu vào.** Ảnh BGR sau nắn phối cảnh, ma trận 3×3 quy đổi từ ảnh đã nắn về ảnh gốc và box của từng phím trên ảnh đã nắn. Mỗi box mang độ tin cậy và trạng thái từ bộ phát hiện. Hai adapter hiện có là OpenCV tìm vùng và OpenCV tìm box phím. Kiểm thử độc lập dùng ảnh và box gán nhãn để khảo sát chất lượng riêng của Model 3.
2. **Khớp layout.** Template gồm hàng số và ba hàng chữ, biểu diễn kích thước theo đơn vị pitch của phím chữ. Các phím rộng hai bên giúp xác định mép cụm chính. Bộ ghép loại box trùng và dùng Hungarian matching để ghép một-một theo sai số tâm và độ rộng. Các phím thiếu để ô trống. Phép ghép cần ít nhất 20 trong 26 ô chữ, 5 ô mỗi hàng chữ, và các mốc phù hợp ở hai bên. Nếu hai nghiệm gần nhau nhưng gán các phím vào ô khác nhau hoặc đại diện cho hai bàn phím khác nhau, hệ thống yêu cầu kiểm tra lại.
3. **Đọc ký tự.** Tách vùng chữ từ từng keycap theo độ tương phản so với nền, xử lý cả chữ sáng trên nền tối và chiều ngược lại. Khi không tách được chữ, thử cắt sâu hơn vào mặt phím để giảm ảnh hưởng của viền và bóng. EasyOCR tiếng Anh chạy cục bộ. Lượt thứ nhất dùng crop gốc, lượt thứ hai dùng CLAHE. Cả hai lượt phải cùng đọc một chữ A–Z với confidence từ 0,80. Bộ nhận dạng giới hạn trong bảng chữ cái của bài toán, nên các glyph tương tự giữa chữ và số có thể khó phân biệt. Giá trị confidence là điểm của OCR, chưa được hiệu chuẩn thành xác suất đúng. [EasyOCR](https://www.jaided.ai/easyocr/documentation/) · [SciPy linear sum assignment](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.linear_sum_assignment.html)
4. **Đối chiếu.** Ký tự được so với nhãn chuẩn đúng ô. Hệ thống chiếu cả bốn góc của box về ảnh gốc rồi cắt theo biên ảnh. Ô thiếu hoặc chữ không rõ để ở trạng thái chưa kiểm tra. Một ô chưa xác nhận vẫn giữ nguyên các lỗi đã có bằng chứng ở ô khác.

### Tích hợp với Model 1 và Model 2

Model 1 của Thủy triển khai `RectifiedKeyboardLocalizer.localize(source_bgr)`, trả `RectifiedKeyboard(image, confidence, rectified_to_source)` hoặc `None` khi thiếu bằng chứng. Nếu lưu homography từ ảnh gốc sang ảnh đã nắn thì nghịch đảo trước khi bàn giao. Model 2 của Duyên triển khai `KeyDetector.detect(rectified_bgr)`, trả danh sách `KeyCandidate(x, y, w, h, angle, confidence, status=...)`. Tọa độ theo pixel trên ảnh đã nắn. Dùng `missing` hoặc `key_missing` để bỏ qua vùng thiếu phím ở bước OCR.

Hai adapter có thể truyền vào `KeyboardWorker(localizer=..., detector=..., profile="ansi_qwerty", reader=...)`. `POST /analyze` vẫn nhận bytes ảnh và trả kết quả cùng đường dẫn asset theo contract bàn phím. Khi có lỗi lắp sai, `keyLabel` là chữ dự kiến và `observedKeyLabel` là chữ đọc được. `keyboard.positionCheck` chứa profile, số ô đã kiểm tra và trạng thái `completed`, `partial` hoặc `insufficient_evidence`. Khi chế độ này tắt, API tiếp tục trả kết quả OpenCV baseline.

## 2. Cài đặt và chạy lại

Để bấm thử trên Windows, mở [Start-Model3-Demo.cmd](../tools/model3_demo/Start-Model3-Demo.cmd). Có thể chọn ba ảnh mẫu, tải ảnh khác hoặc chọn 1–13 cặp và bấm **Đổi phím ngẫu nhiên** để tạo ca mới. Mỗi chữ chỉ xuất hiện trong một cặp. Mục **Xem đáp án ảnh ngẫu nhiên** liệt kê các cặp đã đổi. Sau khi kiểm tra, kết quả cho biết Model 3 khớp bao nhiêu ô. Lần đầu có thể tải thư viện và trọng số. Giữ cửa sổ lệnh mở trong lúc dùng demo.

Chạy PowerShell từ thư mục gốc repo trong môi trường Python dành cho bàn phím.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r image-processing/requirements-keyboard-model3.txt
python -m pip install "pytest>=8,<9" "jsonschema>=4,<5"
$env:PYTHONPATH = "image-processing"
$env:KEYBOARD_OCR_MODEL_DIR = Join-Path $env:LOCALAPPDATA "QLDAPM\model3-ocr"
$env:OMP_NUM_THREADS = "4"
python -c "import os; from keyboard_vision.positions import EasyOCRKeycapReader; EasyOCRKeycapReader(os.environ['KEYBOARD_OCR_MODEL_DIR'], download=True)"
python -m pytest image-processing/keyboard_vision/tests -q
```

Lệnh chuẩn bị tải trọng số nhận diện tiếng Anh một lần. Worker và bộ đánh giá đọc trọng số từ thư mục cục bộ khi chạy.

```powershell
$env:KEYBOARD_LAYOUT_PROFILE = "ansi_qwerty"
python -m keyboard_vision.keyboard_api --port 8001 --model3-only
```

Kiểm tra `GET http://127.0.0.1:8001/health` có `models.keyPosition.ocr=ready`. Từ terminal khác, gửi bytes ảnh bằng `curl.exe -H "Content-Type: application/octet-stream" --data-binary "@keyboard.png" http://127.0.0.1:8001/analyze`. Đường dẫn trong `assets.annotatedImage` tải bằng chính worker.

Cờ `--model3-only` giới hạn kết quả vào lỗi lắp sai để chạy độc lập. Chạy worker với profile và lược cờ này sẽ đồng thời trả các lỗi hình học từ baseline. Trong lần thử kết hợp, baseline đã báo nhầm một số phím rộng hoặc vùng cách quãng giữa các cụm phím thành lỗi hình học. Bảng đánh giá bên dưới chỉ đo nhãn `wrong_keycap`.

Ở chế độ độc lập với bộ tìm vùng OpenCV mặc định, ảnh chụp chính diện có thể crop sát bàn phím. Khi không tìm thấy viền ngoài, worker thử ghép trực tiếp lưới phím trên ảnh gốc. Nếu lưới chưa khớp và ảnh có cạnh dài hơn 850 px, worker thử lại trên bản thu nhỏ. Worker chỉ đọc chữ khi lưới vượt qua kiểm tra mốc và độ phủ ANSI, sau đó quy đổi box về kích thước ảnh gốc. Trường `assets.rectifiedKeyboardImage` để trống nếu dùng trực tiếp lưới trên ảnh gốc.

### Bộ đánh giá và demo độc lập

```powershell
$bundle = Join-Path (Split-Path (Get-Location) -Parent) "Model3_BanGiao"
$synthetic = Join-Path $bundle "synthetic"
python scripts/keyboard/make_model3_fixtures.py --output-dir $synthetic
$manifest = Join-Path $synthetic "manifest.json"
python scripts/keyboard/evaluate_wrong_keycap.py --manifest $manifest --mode reference --output-dir (Join-Path $bundle "synthetic_reference")
python scripts/keyboard/evaluate_wrong_keycap.py --manifest $manifest --mode pipeline --output-dir (Join-Path $bundle "synthetic_pipeline")
python scripts/keyboard/evaluate_wrong_keycap.py --manifest $manifest --mode reference --ids synthetic-01-03 synthetic-01-07 synthetic-01-12 --save-overlays --output-dir (Join-Path $bundle "demo-reference")
```

`reference` dùng ảnh đã nắn và box có nhãn. `pipeline` nhận ảnh gốc và chạy qua worker với bộ tìm vùng và tìm box OpenCV hiện tại. Mỗi lượt xuất `summary.json`, `images.csv` và `keys.csv`. Tùy chọn `--split calibration` chạy tập hiệu chỉnh. Bộ demo gồm ảnh đúng, ảnh có bốn cặp phím bị đổi và ảnh mờ. Trên ảnh đổi bốn cặp, đáp án có tám ô sai. Cả ba ảnh đã được gửi qua HTTP đến worker chạy độc lập để xác minh JSON và ảnh PNG.

Để đo đúng chế độ của giao diện demo trên bộ 20 ảnh Internet, chạy từ gốc repo:

```powershell
python scripts/keyboard/evaluate_wrong_keycap.py --manifest ../Model3_AnhInternet/manifest.json --mode demo --split calibration --output-dir ../Model3_HieuChinh/chay-lai
```

Khi bộ ghép chưa tìm được lưới, demo thử tách mặt phím trên toàn ảnh theo độ sáng cục bộ. Nhánh dành cho mặt phím ít tương phản yêu cầu hai lần đọc đạt ít nhất 0,85. Ngưỡng mặc định ở các nhánh còn lại là 0,80. Khi ít hơn một phần tư số ô đọc được trên toàn mặt phím, OCR thử vùng góc trên bên trái. Nó chỉ chọn cách đọc này khi xác nhận được ít nhất tám chữ khác nhau trên cùng bàn phím.

Demo hiển thị cảnh báo khi độ sáng toàn ảnh vượt khoảng khuyến nghị và tiếp tục tìm phím. Ảnh quá mờ hoặc ảnh thiếu bằng chứng về vị trí và chữ vẫn được chuyển sang kiểm tra lại.

EasyOCR xác định kiểu chữ trên cả bàn phím bằng các ký tự có nét hoa và thường khác nhau rõ. Khi đủ phiếu đồng thuận, nhánh phân biệt I/L dùng bảng A–Z hoặc a–z tương ứng và kiểm tra chân ngang của chữ hoa hoặc dấu chấm trên thân chữ thường. Bước tách nét giữ cả nét dọc rất mảnh khi đủ cao và có đủ độ tương phản. Kết quả được quy về A–Z để so với vị trí phím.

Khi đọc lại bằng bộ lọc nền tần số cao, hai lượt phải cùng đọc một chữ với điểm từ ngưỡng OCR đang dùng, mặc định là 0,80. Các nhánh đọc lại khác dùng ngưỡng tối thiểu 0,95.

Nếu tăng tương phản cả ô làm bước tách nét mất vùng chữ, worker có thể dùng vùng chữ tách từ ảnh xám cho cả hai lượt. Lượt xác nhận tăng tương phản bên trong vùng chữ đó và áp dụng cùng ngưỡng đọc lại.

Nếu ảnh gốc tạo được crop khác với crop dùng để ghép lưới, worker có thể chiếu bốn góc từng phím về ảnh gốc và nắn riêng phím trước khi đọc lại. Phép đọc này bổ sung cho những ô chưa có kết quả khi cả hai lượt OCR cùng đọc một chữ với điểm từ 0,95.

### Tạo bộ ảnh chụp công khai

```powershell
$photoSources = Join-Path $bundle "photo_sources"
New-Item -ItemType Directory -Force -Path $photoSources | Out-Null
Get-Content datasets/keyboard/model3_public_sources.json -Raw | ConvertFrom-Json | ForEach-Object {
    Invoke-WebRequest -Uri $_.assetUrl -OutFile (Join-Path $photoSources $_.file)
}
$photos = Join-Path $bundle "photos"
python scripts/keyboard/prepare_model3_photos.py --source-dir $photoSources --output-dir $photos
python scripts/keyboard/evaluate_wrong_keycap.py --manifest (Join-Path $photos "manifest-reference.json") --mode reference --output-dir (Join-Path $bundle "photos_reference") --save-overlays
python scripts/keyboard/evaluate_wrong_keycap.py --manifest (Join-Path $photos "manifest.json") --mode pipeline --output-dir (Join-Path $bundle "photos_pipeline")
```

Manifest giữ tên bàn phím, nhóm bố cục, loại ca, nguồn, giấy phép và nhãn từng ô trong hệ tọa độ ảnh gốc. Hai ảnh ANSI IBM đã được gán box vùng mặt phím thủ công. Hai biến thể đổi phím ghép mặt của hai keycap trên ảnh đã nắn rồi chiếu lại về ảnh gốc. Lần đo cũ dùng ảnh Dell L100 ISO và Apple A1243 làm đối chứng vì cả hai khác mẫu 15u. Sau khi bổ sung mẫu 14,5u, demo đọc được 20/26 ô trên ảnh Apple A1243 và không phát hiện phím sai. Ảnh Dell L100 ISO vẫn không qua bước ghép lưới. SHA-256 và tọa độ nhãn nằm trong [metadata nguồn ảnh](../datasets/keyboard/model3_public_sources.json). [Deskthority Public Domain media](https://deskthority.net/wiki/Category:Public_Domain_media) · [Ảnh Dell L100, Daniel beardsmore](https://commons.wikimedia.org/wiki/File:Dell_L100_--_top.jpg)

Nguồn bổ sung để tuyển ảnh gồm [Kaggle Keyboard Key Detection](https://www.kaggle.com/datasets/farmermatzle/keyboard-key-detection) và [Roboflow Keyboard Keys Detection testing](https://universe.roboflow.com/keysdataset/keyboard-keys-detection-testing). Các bộ này phục vụ tìm và gán nhãn keycap. Với bài toán lắp sai, cần kiểm tra lại bố cục và gán riêng ô chuẩn, ký tự thực tế, nhóm thiết bị và cách tạo ca lỗi trước khi đưa vào phép đo.

## 3. Kết quả đánh giá của Model 3

Bảng dưới ghi lại lần đo trước khi bổ sung cách xử lý ảnh crop sát và tách lại chữ bên trong viền keycap.

Bộ tổng hợp gồm **100 ảnh nghiệm thu từ 8 cấu hình bàn phím dựng**, với 40 ảnh đúng, 30 ảnh lắp sai, 15 ảnh lỗi khác dễ nhầm và 15 ảnh không đủ bằng chứng. Tập hiệu chỉnh có 28 ảnh từ hai cấu hình dựng khác. Bộ ảnh chụp gồm bốn ảnh gốc công khai và hai biến thể ghép đổi phím. Phép đo dưới đây thực hiện trên CPU AMD Ryzen 5 6600H với Python 3.14.7, EasyOCR 1.7.2, SciPy 1.18.1, OpenCV 4.14.0, PyTorch 2.14.1 và `OMP_NUM_THREADS=4`.

Một phát hiện đúng phải khớp ô dự kiến, chữ thực tế và IoU box trên ảnh gốc ≥ 0,5. Phím sai bỏ qua trên ảnh đủ điều kiện vẫn tính là bỏ sót. Độ phủ OCR là số ô có chữ được chấp nhận chia cho 26 ô trên mỗi ảnh đủ điều kiện.

| Tập và đầu vào | TP / FP / FN | Precision | Recall | Ghép đúng ô | Độ phủ OCR | Báo nhầm trên ảnh đúng | p50 / p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Tổng hợp, box gán nhãn | 91 / 1 / 11 | 98,91% | 89,22% | 100% | 88,28% | 0/40 | 980 / 1.479 ms |
| Tổng hợp, đầu vào OpenCV | 77 / 1 / 25 | 98,72% | 75,49% | 87,06% | 74,80% | 0/40 | 1.438 / 1.965 ms |
| Ảnh chụp và ảnh ghép, box gán nhãn | 3 / 0 / 1 | 100% | 75% | 100% | 89,42% | 0/2 | 1.569 / 1.866 ms |
| Ảnh chụp và ảnh ghép, đầu vào OpenCV | 0 / 0 / 4 | — | 0% | 0% | 0% | 0/2 | 302 / 724 ms |

Trong bộ tổng hợp, chế độ box gán nhãn yêu cầu xem lại 93/100 ảnh vì chỉ cần một ô thiếu bằng chứng là kết quả sẽ mang cờ xem lại. Cả hai chế độ đều không báo lỗi lắp sai trên 15 ca thiếu bằng chứng. Chế độ dùng OpenCV đã từ chối đối chiếu trên cả sáu ca ảnh chụp/ghép, gồm hai ảnh đối chứng ngoài phạm vi. Với box gán nhãn, ca đổi Q/W trên IBM 1391401 bỏ sót ô W khi OCR không xác nhận được chữ Q.

Kiểm tra qua demo sau bản sửa crop sát trên hai ảnh do Khoa cung cấp, ảnh compact xám đọc 26/26 ô và ảnh Logitech full-size đọc 14/26 ô. Cả hai ảnh không có cảnh báo phím sai. Ảnh Logitech vẫn mang trạng thái cần kiểm tra lại vì còn 12 ô chưa xác nhận. Đây là hai ca kiểm tra bản sửa.

### Điều kiện để nghiệm thu trên dữ liệu thực tế

Bộ công khai hiện có hai ảnh ANSI gốc đủ nhãn và hai ca đổi phím ghép từ các ảnh đó. Cần thêm ảnh ANSI chụp trên nhiều thiết bị và **ảnh đổi keycap vật lý có đáp án** để đánh giá mục tiêu precision ≥ 95%, recall ≥ 90% và tỷ lệ ảnh đúng bị báo nhầm ≤ 5% trên ảnh thật. Giữ ảnh cùng một thiết bị và mọi biến thể của nó trong cùng split. Chạy lại cùng đầu ra thật của Model 1 và Model 2 khi nhóm bàn giao để đo riêng ảnh hưởng của lỗi nắn ảnh và lỗi tìm box. Bảng trên là số đo theo đúng các tập và chế độ đã ghi.

### Kiểm tra bốn hàng US ANSI trong demo

Chọn **4 hàng · 53 phím** để kiểm tra từ hàng số đến hàng Shift. Ảnh mẫu **Đổi phím trên 4 hàng** chứa ba cặp đổi vị trí (2 ↔ 3, [ ↔ ], Tab ↔ Enter). Chế độ 26 chữ vẫn dùng bộ đọc chữ ban đầu.

Worker hỗ trợ profile `ansi_qwerty_53`. Phép ghép hình học tạo tối đa 53 ô. Bộ đọc so sánh nét trên hai phiên bản ảnh với mẫu chữ, số, dấu và tên phím, rồi dùng EasyOCR khi cần. Hai ký tự in chồng trên một phím được đối chiếu theo cặp ký hiệu US. Hai phím Shift có cùng nhãn quan sát Shift. Chữ quá nhỏ, biểu tượng lạ hoặc các nét thiếu bằng chứng có thể dẫn đến ô vàng. Kết quả của profile này cần đánh giá riêng trên dữ liệu có nhãn cho cả 53 ô.
