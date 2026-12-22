const { ZipFile } = require("yazl");
async function office(parts) {
  const z = new ZipFile();
  for (const [key, value] of Object.entries(parts))
    z.addBuffer(Buffer.from(value, "utf8"), key);
  const output = [];
  z.end();
  for await (const b of z.outputStream) output.push(b);
  return Buffer.concat(output);
}
const escape = (s) =>
  s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
function wordFile(body) {
  return office({
    "[Content_Types].xml":
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
    "_rels/.rels":
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
    "word/document.xml": `<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${body}</w:body></w:document>`,
  });
}
function policyDocx(sections) {
  return wordFile(
    sections
      .map(
        ([heading, paragraph]) => `
    <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:rPr><w:b/><w:color w:val="006960"/><w:sz w:val="30"/></w:rPr><w:t>${escape(heading)}</w:t></w:r></w:p>
    <w:p><w:r><w:t>${escape(paragraph)}</w:t></w:r></w:p>`,
      )
      .join(""),
  );
}
function docx(month = 6, extra = "") {
  return wordFile(`
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Bảo hành</w:t></w:r></w:p>
<w:p><w:r><w:t xml:space="preserve">Thay pin </w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>iPhone 13</w:t></w:r></w:p>
<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid><w:tr><w:tc><w:p><w:r><w:t>Linh kiện</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Thời hạn</w:t></w:r></w:p></w:tc></w:tr>
<w:tr><w:tc><w:p><w:r><w:t>Pin loại A</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>${month} tháng</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
${extra ? `<w:p><w:r><w:t>${escape(extra)}</w:t></w:r></w:p>` : ""}
`);
}
function xlsx(
  lines = [["IPHONE_13", "THAY_PIN", "LOAI_A", 450000, 100000]],
  head = [
    "Mã mẫu máy",
    "Mã dịch vụ",
    "Mã loại linh kiện",
    "Giá linh kiện (VND)",
    "Tiền công (VND)",
  ],
) {
  const xml = [head, ...lines]
    .map(
      (r, i) =>
        `<row r="${i + 1}">${r
          .map((v, j) => {
            const ref = String.fromCharCode(65 + j) + (i + 1);
            return typeof v === "number"
              ? `<c r="${ref}"><v>${v}</v></c>`
              : typeof v === "object"
                ? `<c r="${ref}"><f>${v.formula}</f><v>${v.value}</v></c>`
                : `<c r="${ref}" t="inlineStr"><is><t>${escape(v)}</t></is></c>`;
          })
          .join("")}</row>`,
    )
    .join("");
  return office({
    "[Content_Types].xml":
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
    "_rels/.rels":
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
    "xl/workbook.xml":
      '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="BangGia" sheetId="1" r:id="rId1"/></sheets></workbook>',
    "xl/_rels/workbook.xml.rels":
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
    "xl/worksheets/sheet1.xml":
      '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><cols><col min="1" max="5" width="25" customWidth="1"/></cols><sheetData>' +
      xml +
      "</sheetData></worksheet>",
  });
}
module.exports = { office, docx, xlsx, policyDocx };
