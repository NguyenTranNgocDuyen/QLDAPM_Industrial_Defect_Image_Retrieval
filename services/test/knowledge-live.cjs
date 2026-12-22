const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const { setTimeout: wait } = require("node:timers/promises");
const { demoFiles, prices } = require("./knowledge-demo.cjs");

// Freeze expected sources and price rows before running retrieval.
const questions = [
  [
    "document",
    "Buổi sáng phải chấm công trước mấy giờ?",
    null,
    "noi-quy",
    "Chấm công",
    "08 giờ 15",
  ],
  [
    "document",
    "Muốn đổi ca cần báo trước bao lâu?",
    null,
    "noi-quy",
    "Đổi ca",
    "24 giờ",
  ],
  [
    "document",
    "Khi nhận máy phải chụp mấy ảnh hiện trạng?",
    null,
    "tiep-nhan",
    "Ảnh hiện trạng",
    "4 ảnh",
  ],
  [
    "document",
    "Khách gửi kèm phụ kiện thì ghi vào đâu?",
    null,
    "tiep-nhan",
    "Phụ kiện gửi kèm",
    "phiếu tiếp nhận",
  ],
  [
    "document",
    "Trước khi trả máy phải đối chiếu IMEI với gì?",
    null,
    "ban-giao",
    "Đối chiếu thiết bị",
    "phiếu tiếp nhận",
  ],
  [
    "document",
    "Linh kiện lỗi phải cho vào khay nào?",
    null,
    "linh-kien",
    "Linh kiện lỗi",
    "K03",
  ],
  [
    "document",
    "Kho linh kiện được kiểm kê lúc nào?",
    null,
    "linh-kien",
    "Kiểm kê kho",
    "17 giờ mỗi thứ Sáu",
  ],
  [
    "document",
    "Cần khách ký giấy gì để được sao lưu dữ liệu?",
    null,
    "du-lieu",
    "Sao lưu dữ liệu",
    "phiếu đồng ý sao lưu",
  ],
  ["price", "Thay pin iPhone 13 Pro loại A giá bao nhiêu?", 6],
  ["price", "Thay pin iPhone 12 loại A hết bao nhiêu?", 7],
  ["price", "Giá thay pin iPhone 11 loại B?", 8],
  ["price", "Thay camera chính hãng iPhone 14 bao nhiêu?", 9],
  ["price", "Thay loa iPhone 15 loại A giá thế nào?", 10],
  ["price", "Giá thay màn hình chính hãng iPhone 16?", 11],
  ["price", "Thay pin Samsung A54 loại A bao nhiêu tiền?", 12],
  ["price", "Thay cổng sạc iPhone 12 loại B giá bao nhiêu?", 13],
  [
    "both",
    "Thay pin iPhone 13 loại A bao nhiêu và bảo hành mấy tháng?",
    0,
    "quy-dinh-bao-hanh",
    "Bảo hành",
    "12 tháng",
  ],
  [
    "both",
    "Thay pin iPhone 13 loại B giá và thời hạn bảo hành?",
    1,
    "bao-hanh-pin",
    "Pin loại B",
    "6 tháng",
  ],
  [
    "both",
    "Thay pin chính hãng iPhone 13 hết bao nhiêu, bảo hành bao lâu?",
    2,
    "bao-hanh-pin",
    "Pin chính hãng",
    "18 tháng",
  ],
  [
    "both",
    "Thay màn hình loại A iPhone 13 giá bao nhiêu, bảo hành lỗi cảm ứng bao lâu?",
    3,
    "bao-hanh-man",
    "Màn hình loại A",
    "9 tháng",
  ],
  [
    "both",
    "Thay màn hình iPhone 13 loại B giá và bảo hành lỗi cảm ứng?",
    4,
    "bao-hanh-man",
    "Màn hình loại B",
    "3 tháng",
  ],
  [
    "both",
    "Thay cổng sạc chính hãng Samsung A54 giá bao nhiêu, điều kiện bảo hành là gì?",
    5,
    "cong-sac",
    "Cổng sạc chính hãng",
    "8 tháng nếu máy không bị vào nước",
  ],
  ["clarify", "Giá thay pin iPhone 13?", "grade"],
  ["clarify", "Thay pin loại A bao nhiêu?", "device"],
  ["clarify", "iPhone 13 loại A có giá nào?", "service"],
  ["clarify", "Thay pin iPhone 13 hoặc iPhone 13 Pro loại A?", "device"],
  ["not_found", "Cửa hàng có hỗ trợ tiền ăn trưa bao nhiêu mỗi ngày?"],
  ["not_found", "Mức thưởng Tết của nhân viên là bao nhiêu?"],
  ["not_found", "Địa chỉ chi nhánh Đà Nẵng ở đâu?"],
  ["not_found", "Thay kính đồng hồ thông minh được bảo hành bao lâu?"],
];

module.exports = async ({ call, ask, form, date }) => {
  const { documents, workbook } = await demoFiles();
  const day = date();
  const preview = await call(
    "owner",
    "/price-imports",
    form(workbook, "prices.xlsx", { effectiveFrom: day }),
    2,
  );
  assert.deepEqual(preview.errors, []);
  assert.equal(
    (await call("owner", "/price-imports/" + preview.id + "/apply", {}, 2))
      .changed,
    prices.length,
  );
  const published = new Map();
  for (const doc of documents) {
    const { id } = await call(
      "owner",
      "/documents",
      { title: doc.title, category: doc.category, visibility: "staff" },
      2,
    );
    const versions = "/documents/" + id + "/versions";
    for (const bytes of doc.versions) {
      const v = await call(
        "owner",
        versions,
        form(bytes, doc.name + ".docx"),
        2,
      );
      const path = versions + "/" + v.id;
      let current = await call("owner", path + "/publish", {}, 2);
      for (let i = 0; i < 90 && current.status === "indexing"; i++) {
        await wait(1000);
        current = await call("owner", path, null, 2);
      }
      assert.equal(
        current.status,
        "published",
        doc.name + " " + current.failure_code,
      );
      published.set(doc.name, { id, version: v.id, path });
    }
  }
  const results = [];
  for (const [
    i,
    [group, question, expected, doc, section, fragment],
  ] of questions.entries()) {
    const mode =
      group === "clarify"
        ? "price"
        : group === "not_found"
          ? "document"
          : group;
    const user = ["staff", "staff2", "staff3"][i % 3];
    const start = Date.now();
    const response = await ask(user, question, mode);
    const ms = Date.now() - start;
    const { price, document } = response;
    const row = { group, question, ms, status: response.status };
    if (group === "clarify") {
      row.pass =
        price.status === "clarify" &&
        price.missing.includes(expected) &&
        price.options.length > 0 &&
        !price.quote;
    } else if (group === "not_found") {
      row.pass =
        document.status === "not_found" &&
        !document.answer &&
        !document.sources?.length;
    } else {
      if (expected != null) {
        const [device, service, grade, part, labor] = prices[expected];
        const q = price.quote;
        row.priceOk =
          !!q &&
          q.device === device &&
          q.service === service &&
          q.grade === grade &&
          q.partVnd === part &&
          q.laborVnd === labor &&
          q.totalVnd === part + labor &&
          q.effectiveFrom === day &&
          q.asOf === day;
      }
      if (doc) {
        const source = published.get(doc);
        const opened = await call(user, source.path, null, 2);
        row.quotes =
          document.sources?.map((s) => [s.title, s.section, s.quote]) ?? [];
        row.sourceOk =
          document.status === "answer" &&
          !!document.sources?.length &&
          document.sources.every(
            (s) =>
              s.documentId === source.id &&
              s.versionId === source.version &&
              s.section === section &&
              opened.sections
                .filter((p) => p.path === section)
                .map((p) => p.text)
                .join("\n")
                .includes(s.quote),
          ) &&
          document.answer.includes(fragment);
      }
      row.pass = row.priceOk !== false && row.sourceOk !== false;
    }
    results.push(row);
    console.log(i + 1, group, ms, row.pass ? "OK" : JSON.stringify(row));
  }
  const latency = results.map((r) => r.ms).sort((a, b) => a - b);
  const count = (key) => results.filter((r) => r[key]).length;
  const summary = {
    day,
    passed: count("pass"),
    price: count("priceOk"),
    sources: count("sourceOk"),
    clarify: results.filter((r) => r.group === "clarify" && r.pass).length,
    noSource: results.filter((r) => r.group === "not_found" && r.pass).length,
    p50: latency[Math.ceil(latency.length * 0.5) - 1],
    p95: latency[Math.ceil(latency.length * 0.95) - 1],
  };
  await fs.mkdir(".local", { recursive: true });
  await fs.writeFile(
    ".local/knowledge-live.json",
    JSON.stringify({ summary, results }, null, 2),
  );
  console.log(summary);
  assert.equal(summary.passed, questions.length);
};
