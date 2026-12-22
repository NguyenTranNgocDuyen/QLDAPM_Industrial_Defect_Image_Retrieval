import * as yauzl from "yauzl";
import { XMLParser, XMLValidator } from "fast-xml-parser";
import { BadRequestException } from "@nestjs/common";

export const uploadLimit = 5 * 1024 * 1024;
export const envelopeLimit = uploadLimit + 16 * 1024;
const expandedLimit = 24 * 1024 * 1024;
const bad = (message: string) => new BadRequestException(message);
const xml = new XMLParser({
  ignoreAttributes: false,
  attributeNamePrefix: "@_",
  removeNSPrefix: true,
  parseTagValue: false,
  parseAttributeValue: false,
  trimValues: false,
  textNodeName: "#text",
  processEntities: { enabled: true, maxTotalExpansions: 25_000 },
});
const wordXml = new XMLParser({
  ignoreAttributes: false,
  attributeNamePrefix: "@_",
  removeNSPrefix: true,
  parseTagValue: false,
  trimValues: false,
  preserveOrder: true,
  processEntities: { enabled: true, maxTotalExpansions: 25_000 },
});
const array = (v: any): any[] => (v == null ? [] : Array.isArray(v) ? v : [v]);
const scalar = (v: any): string =>
  typeof v === "string" ? v : String(v?.["#text"] ?? "");
function parse(buf: Buffer, word = false): any {
  const s = buf.toString("utf8").replace(/^\ufeff/, "");
  if (/<!(?:DOCTYPE|ENTITY)/i.test(s) || XMLValidator.validate(s) !== true)
    throw bad("Tệp Office chứa XML không hợp lệ.");
  try {
    return (word ? wordXml : xml).parse(s);
  } catch {
    throw bad("Không đọc được XML trong tệp Office.");
  }
}
export function openOffice(
  buf: Buffer,
  names: Set<string>,
): Promise<Map<string, Buffer>> {
  return new Promise((resolve, reject) => {
    if (!buf?.length || buf.length > uploadLimit)
      return reject(bad("Tệp trống hoặc vượt 5 MiB."));
    yauzl.fromBuffer(
      buf,
      { lazyEntries: true, validateEntrySizes: true, strictFileNames: true },
      (err, zip) => {
        if (err || !zip) return reject(bad("Không đọc được tệp Office."));
        const parts = new Map<string, Buffer>();
        const seen = new Set<string>();
        let total = 0,
          abandoned = false;
        const abort = () => {
          if (!abandoned) {
            abandoned = true;
            zip.close();
            reject(
              bad("Tệp Office không hợp lệ hoặc vượt giới hạn sau giải nén."),
            );
          }
        };
        zip.on("error", abort);
        zip.once("end", () => {
          if (!abandoned) resolve(parts);
        });
        zip.on("entry", (entry: yauzl.Entry) => {
          total += entry.uncompressedSize;
          if (
            abandoned ||
            seen.has(entry.fileName) ||
            total > expandedLimit ||
            seen.size >= 500 ||
            entry.isEncrypted()
          )
            return abort();
          seen.add(entry.fileName);
          if (!names.has(entry.fileName)) {
            zip.readEntry();
            return;
          }
          zip.openReadStream(entry, (error, stream) => {
            if (error || !stream) return abort();
            const chunks: Buffer[] = [];
            let n = 0;
            stream.on("error", abort);
            stream.on("data", (part: Buffer) => {
              n += part.length;
              if (n > entry.uncompressedSize || n > expandedLimit) {
                stream.destroy();
                abort();
              } else chunks.push(part);
            });
            stream.once("end", () => {
              if (abandoned) return;
              parts.set(entry.fileName, Buffer.concat(chunks, n));
              zip.readEntry();
            });
          });
        });
        zip.readEntry();
      },
    );
  });
}
export type Section = { path: string; text: string };
const wchild = (v: any[], k: string): any[] => v.find((x) => k in x)?.[k] ?? [];
function wordText(a: any[]): string {
  return a
    .map((node) => {
      if ("#text" in node) return node["#text"];
      if ("tab" in node || "br" in node) return " ";
      return Object.entries(node)
        .filter(([k]) => k !== ":@")
        .map(([, v]) => (Array.isArray(v) ? wordText(v) : ""))
        .join("");
    })
    .join("");
}
export async function readDocx(
  buf: Buffer,
): Promise<{ sections: Section[]; warnings: string[] }> {
  const parts = await openOffice(buf, new Set(["word/document.xml"]));
  const part = parts.get("word/document.xml");
  if (!part) throw bad("Thiếu nội dung Word.");
  const body = wchild(wchild(parse(part, true), "document"), "body");
  const sections: Section[] = [];
  const warnings = new Set<string>();
  const heading: string[] = [];
  let section = "Nội dung";
  for (const node of body) {
    if (node.p) {
      const para = wordText(node.p).trim();
      const style = node.p
        .find((o: any) => "pPr" in o)
        ?.pPr?.find((o: any) => "pStyle" in o)?.[":@"]?.["@_val"];
      const level =
        typeof style === "string"
          ? /^(?:Heading|Tiêuđề)([1-9])$/i.exec(style)
          : null;
      if (para && level) {
        const n = Number(level[1]) - 1;
        heading.length = Math.min(heading.length, n);
        heading[n] = para.slice(0, 150);
        section = heading.filter(Boolean).join(" / ");
      } else if (para) sections.push({ path: section, text: para });
      if (JSON.stringify(node.p).match(/"(?:drawing|pict|object)"\s*:/))
        warnings.add("Đã bỏ qua ảnh hoặc đối tượng nhúng.");
    } else if (node.tbl) {
      const all = array(node.tbl).filter((x) => x.tr);
      const rows = all.map((r: any) =>
        array(r.tr)
          .filter((c: any) => c.tc)
          .map((c: any) =>
            array(c.tc)
              .filter((p) => p.p)
              .map((p) => wordText(p.p).trim())
              .join(" "),
          ),
      );
      const hdr = rows.shift();
      if (
        !hdr ||
        rows.some((r) => r.length !== hdr.length) ||
        JSON.stringify(node.tbl).match(
          /"(?:gridSpan|vMerge|drawing|pict|object)"\s*:/,
        )
      ) {
        warnings.add("Đã bỏ qua bảng ô gộp hoặc cấu trúc phức tạp.");
        continue;
      }
      for (const row of rows) {
        const text = row.map((v, i) => hdr[i] + ": " + v).join(" | ");
        if (row.some(Boolean)) sections.push({ path: section, text });
      }
    }
  }
  if (
    !sections.length ||
    sections.length > 800 ||
    sections.reduce((a, s) => a + s.text.length, 0) > 100_000
  )
    throw bad("Word không có nội dung đọc được hoặc quá dài.");
  return { sections, warnings: [...warnings] };
}
export type PriceRow = {
  row: number;
  device: string;
  service: string;
  grade: string;
  partVnd: number;
  laborVnd: number;
};
export type ImportError = { row: number; message: string };
export function norm(text: string) {
  return text
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .replace(/[đĐ]/g, "d")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}
export const rowKey = (r: Pick<PriceRow, "device" | "service" | "grade">) =>
  [r.device, r.service, r.grade].join("/");
export const packagePriceGrade = "TRON_GOI";
const defaultCatalog = {
  device: [
    "IPHONE_11",
    "IPHONE_12",
    "IPHONE_13",
    "IPHONE_13_PRO",
    "IPHONE_14",
    "IPHONE_15",
    "IPHONE_16",
    "REDMI_12",
    "REDMI_NOTE_12_4G",
    "REDMI_NOTE_13_4G",
    "REDMI_NOTE_13_PRO_5G",
    "SAMSUNG_A54",
  ],
  service: [
    "THAY_PIN",
    "THAY_MAN_HINH",
    "THAY_CONG_SAC",
    "THAY_CAMERA",
    "THAY_LOA",
  ],
  grade: ["LOAI_A", "LOAI_B", "CHINH_HANG", packagePriceGrade],
};
export type Catalog = typeof defaultCatalog;
const code = /^[A-Z][A-Z0-9_]{0,39}$/;
export function catalogFrom(raw?: string): Catalog {
  if (!raw) return defaultCatalog;
  const data = JSON.parse(raw);
  for (const k of Object.keys(defaultCatalog)) {
    if (
      !Array.isArray(data[k]) ||
      !data[k].length ||
      data[k].length > 100 ||
      data[k].some((v: unknown) => typeof v !== "string" || !code.test(v))
    )
      throw new Error("Invalid KNOWLEDGE_CATALOG_JSON");
  }
  return {
    device: [...new Set<string>(data.device)],
    service: [...new Set<string>(data.service)],
    grade: [...new Set<string>(data.grade)],
  };
}
const headers = [
  ["ma mau may", "device model code", "device"],
  ["ma dich vu", "service code", "service"],
  ["ma loai linh kien", "part grade code", "grade"],
  ["gia linh kien vnd", "part price vnd", "part vnd"],
  ["tien cong vnd", "labor price vnd", "labor vnd"],
];
const packageHeaders = [
  ["mau dien thoai"],
  ["loai sua chua"],
  ["gia tron goi vnd"],
];
const richText = (s: any): string =>
  s?.t == null
    ? array(s?.r)
        .map((r) => scalar(r.t))
        .join("")
    : scalar(s.t);
export async function readXlsx(
  buf: Buffer,
  catalog: Catalog,
): Promise<{ rows: PriceRow[]; errors: ImportError[] }> {
  const initial = await openOffice(
    buf,
    new Set([
      "xl/workbook.xml",
      "xl/_rels/workbook.xml.rels",
      "xl/sharedStrings.xml",
    ]),
  );
  if (
    !initial.has("xl/workbook.xml") ||
    !initial.has("xl/_rels/workbook.xml.rels")
  )
    throw bad("Thiếu workbook Excel.");
  const sheets = array(
    parse(initial.get("xl/workbook.xml")!).workbook?.sheets?.sheet,
  );
  if (sheets.length !== 1 || sheets[0]?.["@_name"] !== "BangGia")
    throw bad("Chỉ nhận một sheet tên BangGia.");
  const relation = array(
    parse(initial.get("xl/_rels/workbook.xml.rels")!).Relationships
      ?.Relationship,
  ).find((r) => r["@_Id"] === sheets[0]["@_id"]);
  const target = relation?.["@_Target"];
  if (
    typeof target !== "string" ||
    !/(?:^|\/)worksheet$/.test(relation?.["@_Type"] ?? "") ||
    relation?.["@_TargetMode"] === "External" ||
    !/^(?:\/xl\/)?worksheets\/[A-Za-z0-9_.-]+\.xml$/.test(target)
  )
    throw bad("Không đọc được dữ liệu sheet BangGia.");
  const name = target.startsWith("/") ? target.slice(1) : "xl/" + target;
  const sheet = (await openOffice(buf, new Set([name]))).get(name);
  if (!sheet) throw bad("Không tìm thấy sheet BangGia.");
  const rows = array(parse(sheet).worksheet?.sheetData?.row);
  if (rows.length < 2 || rows.length > 501)
    throw bad("Bảng giá phải có từ 1 đến 500 dòng.");
  const strings = initial.has("xl/sharedStrings.xml")
    ? array(parse(initial.get("xl/sharedStrings.xml")!).sst?.si).map(richText)
    : [];
  function cells(
    row: any,
  ): Map<string, { v: string; formula: boolean; numeric: boolean }> {
    return new Map(
      array(row.c).map((c) => {
        const col = String(c["@_r"] ?? "").replace(/\d+$/, "");
        const t = c["@_t"],
          v = scalar(c.v);
        return [
          col,
          {
            v:
              t === "s"
                ? (strings[Number(v)] ?? "")
                : t === "inlineStr"
                  ? richText(c.is)
                  : v,
            formula: Object.hasOwn(c, "f"),
            numeric: t == null || t === "n",
          },
        ];
      }),
    );
  }
  const head = cells(rows[0]);
  const headerColumns = (expected: string[][]) =>
    expected.map(
      (h) =>
        [...head].find(([, c]) => !c.formula && h.includes(norm(c.v)))?.[0] ?? "",
    );
  const packageColumns = headerColumns(packageHeaders);
  const isPackage =
    [...head.values()].filter((c) => c.v.trim() || c.formula).length === 3 &&
    packageColumns.every(Boolean);
  const columns = isPackage ? packageColumns : headerColumns(headers);
  if (columns.some((c) => !c) || new Set(columns).size !== columns.length)
    throw bad("BangGia cần mẫu 3 cột giá trọn gói hoặc mẫu 5 cột giá linh kiện và tiền công.");
  if (isPackage && !catalog.grade.includes(packagePriceGrade))
    throw bad("Danh mục linh kiện cần có mã TRON_GOI để nhập giá trọn gói.");

  function findCode(value: string, allowed: string[]) {
    const trimmed = value.trim();
    if (allowed.includes(trimmed)) return trimmed;
    if (!isPackage) return undefined;
    const label = norm(trimmed);
    const matches = allowed.filter((item) => norm(item) === label);
    return matches.length === 1 ? matches[0] : undefined;
  }
  const valid: PriceRow[] = [],
    errors: ImportError[] = [],
    used = new Set<string>();
  for (const [i, line] of rows.slice(1).entries()) {
    const c = cells(line);
    const row = Number(line["@_r"]) || i + 2;
    const fields = columns.map((col) => c.get(col));
    if (fields.every((x) => !x?.v && !x?.formula)) continue;
    const [a, b] = fields;
    const [g, p, l] = isPackage
      ? [undefined, fields[2], undefined]
      : fields.slice(2);
    const device = findCode(a?.v ?? "", catalog.device);
    const service = findCode(b?.v ?? "", catalog.service);
    const grade = isPackage ? packagePriceGrade : findCode(g?.v ?? "", catalog.grade);
    if (
      [a, b, g].some((x) => x?.formula) ||
      !device || !service || !grade
    ) {
      errors.push({
        row,
        message: "Mã mẫu máy, dịch vụ hoặc linh kiện không thuộc danh mục.",
      });
      continue;
    }
    if (
      (isPackage ? [p] : [p, l]).some(
        (x) =>
          !x?.numeric ||
          x?.formula ||
          !/^\d{1,10}$/.test(x.v) ||
          Number(x.v) > 1_000_000_000,
      )
    ) {
      errors.push({
        row,
        message:
          "Giá phải là số nguyên VND không âm và không dùng công thức.",
      });
      continue;
    }
    const item = {
      row,
      device,
      service,
      grade,
      partVnd: Number(p!.v),
      laborVnd: isPackage ? 0 : Number(l!.v),
    };
    const key = rowKey(item);
    if (used.has(key)) {
      errors.push({
        row,
        message: "Dòng trùng mã mẫu máy, dịch vụ và loại linh kiện.",
      });
      continue;
    }
    used.add(key);
    valid.push(item);
  }
  if (!valid.length && !errors.length)
    errors.push({ row: 1, message: "Không có dữ liệu giá." });
  return { rows: valid, errors };
}
