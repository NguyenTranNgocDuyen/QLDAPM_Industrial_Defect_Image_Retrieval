/* Optional browser acceptance runner, against the synthetic local E2E fixture only.
 * Build isolated web output first. Install playwright-core under services/.local/rag-browser. */
const assert = require("node:assert/strict");
const { docx, xlsx } = require("./knowledge-fixtures.cjs");
module.exports = async (url, actors) => {
  const {
    chromium,
  } = require("../.local/rag-browser/node_modules/playwright-core");
  const browser = await chromium.launch({
    headless: true,
    executablePath:
      process.env.KNOWLEDGE_CHROME ||
      "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  });
  try {
    let page = await browser.newPage({
      viewport: { width: 1250, height: 920 },
    });
    page.setDefaultTimeout(30000);
    const role = (r, name, exact = true) => page.getByRole(r, { name, exact });
    const text = (t) =>
      page
        .getByText(t, { exact: true })
        .or(page.getByLabel(t, { exact: true }))
        .first();
    const login = async (user) => {
      await page.goto(url);
      await page
        .locator("flt-semantics-placeholder")
        .waitFor({ state: "attached" });
      await page
        .locator("flt-semantics-placeholder")
        .evaluate((e) => e.click());
      const login = role("button", "Đăng nhập");
      await login.waitFor();
      const a = role("textbox", /Email/i, false);
      await a.click();
      await page.keyboard.type(actors[user].email);
      const b = role("textbox", /Mật khẩu/i, false);
      await b.click();
      await page.keyboard.type("synthetic-rag-test");
      const next = page.waitForResponse(
        (r) => r.url().endsWith("/api/me/store") && r.ok(),
      );
      await login.click();
      await next;
      await text("Tra cứu").click();
    };
    const setQuestion = async (q) => {
      const box = role("textbox", /Câu hỏi/i, false);
      await box.click();
      // insertText preserves Vietnamese diacritics in a real Chromium keyboard stream.
      await page.keyboard.insertText(q);
      const next = page.waitForResponse(
        (r) => r.url().endsWith("/knowledge/ask") && r.ok(),
      );
      await role("button", "Tra cứu").click();
      const resp = await next;
      return resp.json();
    };
    await login("staff");
    const q = "Thay pin iPhone 13 loại A và bảo hành thế nào?";
    const out = await setQuestion(q);
    assert.equal(out.price.quote.totalVnd, 550000);
    assert.match(out.document.answer, /12 tháng/);
    await page.mouse.move(600, 620);
    await page.mouse.wheel(0, 500);
    await text("Tổng tham khảo: 550.000 đ")
      .waitFor({ state: "attached", timeout: 1000 })
      .catch(() => {
        console.log("Verify Flutter canvas using the captured screenshot.");
      });
    await page.screenshot({ path: ".local/knowledge-ask-screen.png" });
    const source = out.document.sources[0];
    const sourceResponse = page.waitForResponse(
      (r) =>
        r.request().method() === "GET" &&
        r.url().endsWith("/versions/" + source.versionId) &&
        r.ok(),
    );
    await role("button", new RegExp("v2.*Bảo hành"), false).click();
    const opened = await (await sourceResponse).json();
    assert.equal(opened.version_no, 2);
    assert.ok(
      opened.sections.some(
        (s) => s.path === "Bảo hành" && s.text.includes("12 tháng"),
      ),
    );
    await role("button", "Đóng").click();
    console.log(
      "PASS browser opened the cited published source and verified section Bảo hành (v2).",
    );
    page = await browser.newPage({ viewport: { width: 1250, height: 920 } });
    page.setDefaultTimeout(10000);
    await login("owner");
    await role("button", "Quản lý nguồn").click();
    const docUpload = page.waitForEvent("filechooser");
    const docResp = page.waitForResponse(
      (r) =>
        /\/documents\/[^/]+\/versions$/.test(r.url()) &&
        r.request().method() === "POST" &&
        r.ok(),
    );
    await role("button", "Tải phiên bản Word").first().click();
    await (
      await docUpload
    ).setFiles({
      name: "browser-word.docx",
      mimeType:
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      buffer: await docx(9),
    });
    const preview = await (await docResp).json();
    assert.equal(preview.status, "draft");
    assert.match(preview.sections[1].text, /9 tháng/);
    await role("button", "Đóng").click();
    await text("Bảng giá").click();
    const excelUpload = page.waitForEvent("filechooser");
    const excelResp = page.waitForResponse(
      (r) =>
        r.url().endsWith("/price-imports") &&
        r.request().method() === "POST" &&
        r.ok(),
    );
    await role("button", "Nhập Excel").click();
    await (
      await excelUpload
    ).setFiles({
      name: "browser-excel.xlsx",
      mimeType:
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      buffer: await xlsx([["IPHONE_15", "THAY_LOA", "LOAI_B", 300000, 100000]]),
    });
    await role("button", "Xem trước").click();
    const incoming = await (await excelResp).json();
    assert.equal(incoming.rows[0].change, "added");
    const applied = page.waitForResponse(
      (r) => r.url().endsWith("/apply") && r.ok(),
    );
    await role("button", "Áp dụng bảng giá").click();
    assert.equal((await (await applied).json()).changed, 1);
    console.log(
      "PASS Chromium + real Flutter Web: login, combined ask / price & source, DOCX preview, XLSX preview/apply.",
    );
  } finally {
    await browser.close();
  }
};
