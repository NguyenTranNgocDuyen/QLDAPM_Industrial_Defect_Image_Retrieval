const { docx, policyDocx, xlsx } = require("./knowledge-fixtures.cjs");

const policies = [
  [
    "bao-hanh-pin",
    "Bảo hành thay pin iPhone 13",
    "Bảo hành",
    [
      ["Pin loại B", "Thời hạn bảo hành là 6 tháng tính từ ngày bàn giao máy."],
      [
        "Pin chính hãng",
        "Thời hạn bảo hành là 18 tháng tính từ ngày bàn giao máy.",
      ],
    ],
  ],
  [
    "bao-hanh-man",
    "Bảo hành màn hình iPhone 13",
    "Bảo hành",
    [
      [
        "Màn hình loại A",
        "Bảo hành lỗi cảm ứng trong 9 tháng kể từ ngày thay màn hình.",
      ],
      [
        "Màn hình loại B",
        "Bảo hành lỗi cảm ứng trong 3 tháng kể từ ngày thay màn hình.",
      ],
    ],
  ],
  [
    "noi-quy",
    "Nội quy ca làm việc",
    "Nội quy",
    [
      ["Chấm công", "Nhân viên chấm công tại quầy trước 08 giờ 15 mỗi sáng."],
      ["Đổi ca", "Gửi yêu cầu đổi ca cho quản lý trước ít nhất 24 giờ."],
    ],
  ],
  [
    "tiep-nhan",
    "Tiếp nhận thiết bị",
    "Quy trình",
    [
      [
        "Ảnh hiện trạng",
        "Chụp đủ 4 ảnh gồm mặt trước, mặt sau, cạnh trái và cạnh phải khi nhận máy.",
      ],
      [
        "Phụ kiện gửi kèm",
        "Ghi từng phụ kiện vào phiếu tiếp nhận và mời khách ký xác nhận.",
      ],
    ],
  ],
  [
    "ban-giao",
    "Bàn giao máy sau sửa chữa",
    "Quy trình",
    [
      [
        "Đối chiếu thiết bị",
        "Đối chiếu số IMEI trên máy với phiếu tiếp nhận trước khi trả máy.",
      ],
      [
        "Xác nhận bàn giao",
        "Mời khách kiểm tra chức năng đã sửa và ký biên bản bàn giao.",
      ],
    ],
  ],
  [
    "linh-kien",
    "Quản lý linh kiện",
    "Kho",
    [
      [
        "Linh kiện lỗi",
        "Dán tem đỏ và chuyển linh kiện lỗi vào khay cách ly K03.",
      ],
      ["Kiểm kê kho", "Kiểm kê kho linh kiện vào 17 giờ mỗi thứ Sáu."],
    ],
  ],
  [
    "du-lieu",
    "Bảo vệ dữ liệu khách hàng",
    "Nội quy",
    [
      [
        "Sao lưu dữ liệu",
        "Chỉ sao lưu dữ liệu sau khi khách ký phiếu đồng ý sao lưu.",
      ],
      [
        "Bản sao tạm",
        "Xóa bản sao tạm ngay sau khi khách xác nhận đã nhận đủ dữ liệu.",
      ],
    ],
  ],
  [
    "cong-sac",
    "Bảo hành cổng sạc Samsung A54",
    "Bảo hành",
    [
      [
        "Cổng sạc chính hãng",
        "Bảo hành cổng sạc chính hãng trong 8 tháng nếu máy không bị vào nước.",
      ],
      [
        "Cổng sạc loại A",
        "Bảo hành cổng sạc loại A trong 4 tháng nếu máy không bị vào nước.",
      ],
    ],
  ],
];
const prices = [
  ["IPHONE_13", "THAY_PIN", "LOAI_A", 450000, 100000],
  ["IPHONE_13", "THAY_PIN", "LOAI_B", 300000, 100000],
  ["IPHONE_13", "THAY_PIN", "CHINH_HANG", 800000, 120000],
  ["IPHONE_13", "THAY_MAN_HINH", "LOAI_A", 1050000, 120000],
  ["IPHONE_13", "THAY_MAN_HINH", "LOAI_B", 850000, 120000],
  ["SAMSUNG_A54", "THAY_CONG_SAC", "CHINH_HANG", 380000, 90000],
  ["IPHONE_13_PRO", "THAY_PIN", "LOAI_A", 530000, 110000],
  ["IPHONE_12", "THAY_PIN", "LOAI_A", 390000, 90000],
  ["IPHONE_11", "THAY_PIN", "LOAI_B", 250000, 80000],
  ["IPHONE_14", "THAY_CAMERA", "CHINH_HANG", 1650000, 150000],
  ["IPHONE_15", "THAY_LOA", "LOAI_A", 470000, 110000],
  ["IPHONE_16", "THAY_MAN_HINH", "CHINH_HANG", 3900000, 200000],
  ["SAMSUNG_A54", "THAY_PIN", "LOAI_A", 320000, 80000],
  ["IPHONE_12", "THAY_CONG_SAC", "LOAI_B", 220000, 80000],
  ["IPHONE_11", "THAY_PIN", "LOAI_A", 330000, 80000],
  ["IPHONE_12", "THAY_PIN", "LOAI_B", 260000, 90000],
  ["IPHONE_13_PRO", "THAY_PIN", "CHINH_HANG", 920000, 120000],
  ["IPHONE_14", "THAY_PIN", "LOAI_A", 540000, 110000],
  ["IPHONE_15", "THAY_PIN", "LOAI_A", 620000, 120000],
  ["IPHONE_16", "THAY_PIN", "LOAI_A", 690000, 130000],
  ["IPHONE_13", "THAY_LOA", "LOAI_A", 310000, 100000],
  ["IPHONE_13", "THAY_CAMERA", "LOAI_A", 920000, 130000],
  ["SAMSUNG_A54", "THAY_CONG_SAC", "LOAI_A", 260000, 90000],
  ["SAMSUNG_A54", "THAY_MAN_HINH", "LOAI_B", 680000, 90000],
];

async function demoFiles() {
  const documents = policies.map(([name, title, category, sections]) => ({
    name,
    title,
    category,
    versions: [policyDocx(sections)],
  }));
  documents.push({
    name: "quy-dinh-bao-hanh",
    title: "Chính sách bảo hành",
    category: "Bảo hành",
    versions: [docx(6), docx(12)],
  });
  for (const d of documents) d.versions = await Promise.all(d.versions);
  return { documents, workbook: await xlsx(prices) };
}

module.exports = { demoFiles, prices };
