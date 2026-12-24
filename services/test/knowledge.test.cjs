const { test } = require("node:test"),
  assert = require("node:assert/strict");
const { docx, xlsx, office } = require("./knowledge-fixtures.cjs");
const {
  readDocx,
  readXlsx,
  catalogFrom,
  openOffice,
} = require("../dist/knowledge-files");
const {
  dateOf,
  documentQuestion,
  resolvePriceQuery,
  selection,
} = require("../dist/knowledge");
const { verifyQuotes, chunkSections, cosine } = require("../dist/knowledge-ai");
test("DOCX preserves section, split runs and meaningful row headers", async () => {
  const d = await readDocx(await docx(6));
  assert.equal(d.sections[0].path, "Bảo hành");
  assert.equal(d.sections[0].text, "Thay pin iPhone 13");
  assert.equal(d.sections[1].text, "Linh kiện: Pin loại A | Thời hạn: 6 tháng");
  assert.match(chunkSections(d.sections)[0].text, /iPhone 13\nLinh kiện/);
});
test("Word rejects DTDs and oversized expanded archives", async () => {
  await assert.rejects(
    readDocx(
      await office({
        "word/document.xml": '<!DOCTYPE document SYSTEM "not-read"><document/>',
      }),
    ),
  );
  await assert.rejects(
    openOffice(
      await office({ "large.txt": "x".repeat(25 * 1024 * 1024) }),
      new Set(),
    ),
  );
});
test("XLSX keeps valid decimal-free VND, flags duplicates and formulas", async () => {
  const f = await readXlsx(
    await xlsx([
      ["IPHONE_13", "THAY_PIN", "LOAI_A", 450000, 100000],
      ["IPHONE_13", "THAY_PIN", "LOAI_A", 460000, 100000],
      ["IPHONE_13", "THAY_PIN", "LOAI_B", { formula: "1+2", value: 3 }, 100000],
      ["UNEXPECTED", "THAY_PIN", "LOAI_A", 450000, 100000],
    ]),
    catalogFrom(),
  );
  assert.equal(f.rows[0].partVnd + f.rows[0].laborVnd, 550000);
  assert.deepEqual(
    f.errors.map((e) => e.row),
    [3, 4, 5],
  );
});
test("compact XLSX resolves Redmi display labels and validates package prices", async () => {
  const f = await readXlsx(
    await xlsx(
      [
        ["Redmi Note 13 Pro 5G", "Thay pin", 530000],
        ["REDMI_NOTE_13_PRO_5G", "THAY_PIN", 550000],
        ["Redmi Note 13 4G", "Thay màn hình", { formula: "1+2", value: 3 }],
        ["Redmi Note 13 Pro Max", "Thay pin", 550000],
      ],
      ["Mẫu điện thoại", "Loại sửa chữa", "Giá trọn gói (VND)"],
    ),
    catalogFrom(),
  );
  assert.deepEqual(f.rows, [
    {
      row: 2,
      device: "REDMI_NOTE_13_PRO_5G",
      service: "THAY_PIN",
      grade: "TRON_GOI",
      partVnd: 530000,
      laborVnd: 0,
    },
  ]);
  assert.deepEqual(f.errors.map((e) => e.row), [3, 4, 5]);
  assert.deepEqual(selection("Thay pin Redmi Note 13 Pro 5G giá trọn gói"), {
    device: "REDMI_NOTE_13_PRO_5G",
    service: "THAY_PIN",
    grade: "TRON_GOI",
  });
  assert.equal(selection("Thay pin Redmi Note 13 Pro Max").device, undefined);
});
test("explicit variants clarify, nested single device resolves, invalid calendar dates fail", () => {
  assert.deepEqual(selection("Thay pin iPhone 13 Pro loại A", null), {
    device: "IPHONE_13_PRO",
    service: "THAY_PIN",
    grade: "LOAI_A",
  });
  assert.equal(
    selection("Thay pin iPhone 13 hoặc iPhone 13 Pro loại A", null).device,
    undefined,
  );
  assert.equal(dateOf("2028-02-29"), "2028-02-29");
  for (const suffix of ["mini", "Pro Max", "ProMax", "Ultra", "Plus"])
    assert.equal(
      selection("Thay pin iPhone 13 " + suffix + " loại A").device,
      undefined,
    );
  assert.equal(
    selection("Thay pin iPhone 13 mini loại A", { device: "IPHONE_13_PRO" })
      .device,
    "IPHONE_13_PRO",
  );
  assert.throws(() => dateOf("2026-02-29"));
});
test("partial device queries use catalog families and still require a model", () => {
  const { device } = catalogFrom();
  for (const family of ["REDMI", "IPHONE", "SAMSUNG"]) {
    const candidates = device.filter((code) => code.startsWith(family + "_"));
    const query = resolvePriceQuery(`giá ${family}`, {});
    assert.deepEqual(query.familyDevices, candidates);
    assert.equal(query.selected.device, undefined);
  }
  assert.deepEqual(resolvePriceQuery("giá xredmi", {}).familyDevices, []);
  const explicit = resolvePriceQuery("giá iPhone", { device: "REDMI_12" });
  assert.equal(explicit.selected.device, "REDMI_12");
  assert.deepEqual(explicit.familyDevices, []);
});
test("demo files round-trip through both Office parsers", async () => {
  const { demoFiles, prices } = require("./knowledge-demo.cjs");
  const { documents, workbook } = await demoFiles();
  assert.equal(documents.length, 9);
  for (const d of documents)
    for (const bytes of d.versions) {
      const data = await readDocx(bytes);
      assert.deepEqual(data.warnings, []);
      assert.ok(data.sections.length >= 2);
    }
  const parsed = await readXlsx(workbook, catalogFrom());
  assert.deepEqual(parsed.errors, []);
  assert.equal(parsed.rows.length, prices.length);
});
test("mixed questions distinguish policy requests from the price clause", () => {
  for (const [input, expected] of [
    [
      "Thay pin iPhone 13 loại A bao nhiêu và có hỗ trợ tiền ăn trưa không?",
      "có hỗ trợ tiền ăn trưa không?",
    ],
    [
      "Thay pin iPhone 13 loại A bao nhiêu và bảo hành mấy tháng?",
      "bảo hành mấy tháng?",
    ],
    [
      "Thay cổng sạc chính hãng Samsung A54 giá bao nhiêu, điều kiện bảo hành là gì?",
      "điều kiện bảo hành là gì?",
    ],
    [
      "Cửa hàng hỗ trợ tiền ăn bao nhiêu tiền và đổi ca cần báo trước bao lâu?",
      "Cửa hàng hỗ trợ tiền ăn bao nhiêu tiền và đổi ca cần báo trước bao lâu?",
    ],
  ]) {
    assert.equal(documentQuestion(input, selection(input, null)), expected);
  }
});
test("grounding returns only exact excerpts from current eligible set", () => {
  assert.deepEqual(
    verifyQuotes(
      [
        { id: "outside", quote: "Bảo hành 12 tháng" },
        { id: "x", quote: "Bảo hành 12 tháng" },
        { id: "x", quote: "Bảo hành 6 tháng" },
      ],
      [{ id: "x", content: "Pin loại A: Bảo hành 6 tháng." }],
    ),
    [{ id: "x", quote: "Bảo hành 6 tháng" }],
  );
  assert.equal(cosine([1, 0], [2, 0]), 1);
});
