# Ảnh QA cho DT-01, DT-02 và DT-03

Ảnh của Multicherry, chụp Nokia 5.1 Plus xanh từ hai phía, phát hành theo [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Tác giả đã chỉnh phối cảnh và lọc ảnh. Hai mặt trong ảnh đủ để đối chiếu đường đi của ảnh trong ứng dụng. [Bản gốc và thông tin tác giả](https://commons.wikimedia.org/wiki/File:HMD_Nokia_5.1_Plus_Blue_(front_and_rear).jpg)

Ảnh nguồn 1280 × 1280 có SHA-1 `44713b55f260219dcb7597cb4350048668fa44aa`. Lượt QA cắt mặt trước bên phải tại (645, 0, 1280, 1280), mặt sau bên trái tại (0, 0, 642, 1280) rồi lưu JPEG quality 96 bằng Pillow. Các bản cắt và ảnh dẫn xuất của chúng sử dụng cùng giấy phép CC BY-SA 4.0. Trên Pixel 9, album **QA-F** chứa mặt trước có hình Nokia 3310 trên màn hình. Album **QA-R** chứa mặt lưng với cụm camera dọc và cảm biến vân tay.

Để chạy lại, đưa hai tệp vào `/sdcard/Pictures/QA-F/` và `/sdcard/Pictures/QA-R/`, rồi phát `android.intent.action.MEDIA_SCANNER_SCAN_FILE` cho từng tệp. Sau khi lưu phiếu, so SHA-256 của từng ảnh thư viện tải lại từ `/api/receipts/photos/<id>` với tệp nguồn tương ứng. Ảnh chụp qua camera ảo có thêm quá trình dựng hình và nén JPEG, cần so nội dung trong ảnh xem lại.
