import {
  BadRequestException,
  Body,
  ConflictException,
  Controller,
  Delete,
  ForbiddenException,
  Get,
  NotFoundException,
  Param,
  Patch,
  Post,
  Query,
  Req,
  UploadedFile,
  UseInterceptors,
  HttpException,
} from "@nestjs/common";
import { FileInterceptor } from "@nestjs/platform-express";
import { randomUUID } from "node:crypto";
import { Request } from "express";
import type { PoolClient } from "pg";
import {
  account,
  db,
  env,
  field,
  historyOffset,
  historyPageSize,
  requireActiveStore,
  transaction,
  uuid,
  type Account,
} from "./common";
import {
  catalogFrom,
  norm,
  packagePriceGrade,
  readDocx,
  readXlsx,
  rowKey,
  uploadLimit,
  type PriceRow,
} from "./knowledge-files";
import {
  chooseQuotes,
  chunkSections,
  embeddingProfile,
  providerConfigured,
  vectors,
} from "./knowledge-ai";

type Role = "owner" | "staff";
type Runner = Pick<PoolClient, "query">;
const no = () =>
  new ForbiddenException("Không có quyền truy cập kho tri thức.");
const missing = () => new NotFoundException("Không tìm thấy nguồn.");
const stale = () =>
  new ConflictException("Dữ liệu đã thay đổi. Hãy tải bản xem trước mới.");
const upload = FileInterceptor("file", {
  limits: {
    fileSize: uploadLimit,
    files: 1,
    fields: 1,
    fieldSize: 128,
    parts: 3,
  },
});
const cat = () => catalogFrom(env.KNOWLEDGE_CATALOG_JSON);
async function role(
  q: Runner,
  store: string,
  user: string,
  owner = false,
): Promise<Role> {
  const { rows } = await q.query(
    "select role from members where store=$1 and account=$2 and active",
    [store, user],
  );
  const r = rows[0]?.role;
  if ((r !== "owner" && r !== "staff") || (owner && r !== "owner")) throw no();
  return r;
}
async function access(req: Request, raw: string, owner = false) {
  const store = uuid(raw),
    user = await account(req);
  if (user.admin) throw no();
  return { store, user, role: await role(db, store, user.id, owner) };
}
type Access = Awaited<ReturnType<typeof access>>;
async function lock(c: PoolClient, store: string) {
  const r = await c.query("select status from stores where id=$1 for update", [
    store,
  ]);
  if (!r.rowCount) throw no();
  return r.rows[0];
}
function ownerWrite<T>(a: Access, f: (c: PoolClient) => Promise<T>) {
  return transaction(async (c) => {
    const store = await lock(c, a.store);
    await role(c, a.store, a.user.id, true);
    requireActiveStore(store);
    return f(c);
  });
}
function filename(file: Express.Multer.File | undefined, ext: string): string {
  if (!file?.buffer?.length || !file.originalname?.toLowerCase().endsWith(ext))
    throw new BadRequestException("Hãy chọn tệp " + ext + ".");
  return field(file.originalname.split(/[\\/]/).pop(), 180);
}
function today() {
  const p = new Intl.DateTimeFormat("en", {
    timeZone: "Asia/Ho_Chi_Minh",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts();
  return ["year", "month", "day"]
    .map((k) => p.find((x) => x.type === k)?.value)
    .join("-");
}
export function dateOf(raw: unknown): string {
  if (
    typeof raw !== "string" ||
    !/^\d{4}-\d{2}-\d{2}$/.test(raw) ||
    raw < "2000-01-01" ||
    raw > "2099-12-31"
  )
    throw new BadRequestException("Ngày phải có dạng YYYY-MM-DD.");
  const d = new Date(raw + "T00:00:00Z");
  if (!Number.isFinite(+d) || d.toISOString().slice(0, 10) !== raw)
    throw new BadRequestException("Ngày không hợp lệ.");
  return raw;
}
async function audit(
  c: PoolClient,
  store: string,
  user: Account,
  action: string,
  id: string,
) {
  await c.query(
    "insert into audit(store,actor,email,action,target) values($1,$2,$3,$4,$5)",
    [store, user.id, user.email, action, id],
  );
}
type PriceSnapshot = {
  id: string;
  from: string;
  partVnd: number;
  laborVnd: number;
};
type PriceChange = PriceRow & {
  baseline: PriceSnapshot | null;
  change: "added" | "changed" | "unchanged" | "conflict";
};
const SNAP_SQL = `select id, device, service, grade, part_vnd, labor_vnd, effective_from::text as from_day
 from repair_price_items where store_id=$1 and effective_to is null`;
async function compare(
  c: Runner,
  store: string,
  rows: PriceRow[],
  effective: string,
): Promise<PriceChange[]> {
  const { rows: active } = await c.query(SNAP_SQL, [store]);
  const map = new Map(
    active.map((x) => [
      rowKey(x),
      {
        id: x.id,
        from: x.from_day,
        partVnd: Number(x.part_vnd),
        laborVnd: Number(x.labor_vnd),
      },
    ]),
  );
  return rows.map((r) => {
    const baseline = map.get(rowKey(r)) ?? null;
    return {
      ...r,
      baseline,
      change: !baseline
        ? "added"
        : baseline.from >= effective
          ? "conflict"
          : baseline.partVnd === r.partVnd && baseline.laborVnd === r.laborVnd
            ? "unchanged"
            : "changed",
    };
  });
}
const mode = (m: unknown) => {
  if (m === "document" || m === "price" || m === "both") return m;
  throw new BadRequestException("Chọn chế độ tài liệu, bảng giá hoặc cả hai.");
};
type QueryPrice = { device?: string; service?: string; grade?: string };
const variantSuffix =
  /^(?:pro|max|promax|mini|plus|ultra|lite|fe|se|air|[45]g|edge|neo|prime|fold|flip|s|e)$/;
export function resolvePriceQuery(q: string, input: unknown) {
  if (input != null && (typeof input !== "object" || Array.isArray(input)))
    throw new BadRequestException("Lựa chọn không hợp lệ.");
  const all = cat(),
    words = norm(q).split(" "),
    selected: QueryPrice = {};
  let unknownVariant = false;
  for (const k of ["device", "service", "grade"] as const) {
    const explicit = (input as any)?.[k];
    if (explicit != null && explicit !== "") {
      if (typeof explicit !== "string" || !all[k].includes(explicit))
        throw new BadRequestException("Mã lựa chọn không hợp lệ.");
      selected[k] = explicit;
      continue;
    }
    const hits = all[k].flatMap((value) => {
      const phrase = norm(value).split(" ");
      return words.flatMap((_, start) =>
        phrase.every((w, i) => words[start + i] === w)
          ? [{ value, start, end: start + phrase.length }]
          : [],
      );
    });
    const longest = hits.filter(
      (x) =>
        !hits.some(
          (y) =>
            y !== x &&
            y.start <= x.start &&
            y.end >= x.end &&
            y.end - y.start > x.end - x.start,
        ),
    );
    // Resolve catalog variants first. A remaining model suffix invalidates
    // the shorter match, even when its price is the only one on file.
    if (
      k === "device" &&
      longest.some(({ end }) => variantSuffix.test(words[end]))
    ) {
      unknownVariant = true;
      continue;
    }
    const unique = new Set(longest.map((x) => x.value));
    if (unique.size === 1) selected[k] = [...unique][0];
  }
  const familyDevices = selected.device
    ? []
    : all.device.filter((device) => words.includes(norm(device).split(" ")[0]));
  return { selected, unknownVariant, familyDevices };
}
export function selection(q: string, input: unknown): QueryPrice {
  return resolvePriceQuery(q, input).selected;
}
export function documentQuestion(question: string, priceSelection: QueryPrice) {
  const boundary = /\s+(?:và|còn)\s+|[,;?!]\s*/iu.exec(question);
  if (!boundary) return question;
  const prefix = norm(question.slice(0, boundary.index));
  const remainder = question.slice(boundary.index + boundary[0].length).trim();
  if (
    !remainder ||
    !priceSelection.service ||
    !` ${prefix} `.includes(` ${norm(priceSelection.service)} `)
  )
    return question;

  const asksPrice =
    /\b(?:gia(?: the nao)?|bao nhieu(?: tien| dong| vnd)?)$/.test(prefix);
  return asksPrice ? remainder : question;
}
const priceFields = `select p.id,p.device,p.service,p.grade,p.part_vnd,p.labor_vnd,
  p.effective_from::text as effective_from`;
const priceFilter = `where p.store_id=$1 and p.effective_from <= $2::date
  and (p.effective_to>$2::date or p.effective_to is null)
  and ($3::text[] is null or p.device=any($3))
  and ($4::text is null or p.service=$4) and ($5::text is null or p.grade=$5)`;
const priceOrder = "order by p.device,p.service,p.grade,p.id";

async function price(
  a: Access,
  query: ReturnType<typeof resolvePriceQuery>,
  question: string,
  day: string,
  offset: number,
) {
  const { selected: s, unknownVariant, familyDevices } = query;
  if (unknownVariant)
    return { status: "not_found", reason: "unknown_variant", selection: s };
  const missing = (["device", "service", "grade"] as const).filter(
    (k) => !s[k],
  );
  const params = [
    a.store,
    day,
    s.device ? [s.device] : familyDevices.length ? familyDevices : null,
    s.service ?? null,
    s.grade ?? null,
  ];
  const pageOffset = missing.length ? offset : 0;
  const ranked = missing.length && providerConfigured()
    ? await rankedPriceOptions(question, params, pageOffset)
    : null;
  const rows = ranked ?? (await db.query(
    `${priceFields} from repair_price_items p ${priceFilter} ${priceOrder} limit 21 offset $6`,
    [...params, pageOffset],
  )).rows;
  if (!rows.length) return { status: "not_found", selection: s };
  const singlePackage =
    missing.length === 1 &&
    missing[0] === "grade" &&
    offset === 0 &&
    rows.length === 1 &&
    rows[0].grade === packagePriceGrade;
  if (missing.length && !singlePackage) {
    return {
      status: "clarify",
      missing,
      selection: s,
      options: rows
        .slice(0, 20)
        .map(({ device, service, grade }) => ({ device, service, grade })),
      moreOptions: rows.length > 20,
    };
  }
  if (rows.length !== 1) return { status: "not_found", selection: s };
  const r = rows[0],
    partVnd = Number(r.part_vnd),
    laborVnd = Number(r.labor_vnd);
  return {
    status: "answer",
    quote: {
      id: r.id,
      device: r.device,
      service: r.service,
      grade: r.grade,
      partVnd,
      laborVnd,
      totalVnd: partVnd + laborVnd,
      effectiveFrom: r.effective_from,
      asOf: day,
      currency: "VND",
      referenceOnly: true,
    },
  };
}

async function rankedPriceOptions(
  question: string,
  params: Array<string | string[] | null>,
  offset: number,
) {
  const candidates = `from repair_price_items p
    left join repair_price_embeddings e on e.store_id=p.store_id and e.device=p.device
      and e.service=p.service and e.grade=p.grade and e.embedding_model=$6
    ${priceFilter}`;
  const filters = [...params, embeddingProfile()];
  const { rows: [coverage] } = await db.query(
    `select count(*)::int as total, bool_and(indexed) as complete
     from (select e.embedding is not null as indexed ${candidates}) candidates`,
    filters,
  );
  if (coverage.total <= 1 || !coverage.complete) return null;
  let query: number[];
  try {
    [query] = await vectors([question], "query", AbortSignal.timeout(4000));
  } catch {
    return null;
  }
  return (await db.query(
    `${priceFields} ${candidates}
     order by case when bool_and(e.embedding is not null) over ()
       then e.embedding::public.vector operator(public.<=>) $7::public.vector end, p.device,p.service,p.grade,p.id
     limit 21 offset $8`,
    [...filters, JSON.stringify(query), offset],
  )).rows;
}
const scopedChunks = `from knowledge_chunks c join knowledge_document_versions v on v.id=c.version_id
 join knowledge_documents d on d.id=v.document_id and d.store_id=v.store_id where d.store_id=$1
 and exists(select 1 from members m where m.store=d.store_id and m.account=$2 and m.active and (m.role='owner' or d.visibility='staff'))
 and d.current_version_id=v.id and v.status='published' and c.embedding_model=$3`;
type Source = {
  id: string;
  document_id: string;
  title: string;
  version_id: string;
  version_no: number;
  section_path: string;
  content: string;
  score?: number;
};
async function documentAnswer(
  a: Access,
  question: string,
  priceSelection?: QueryPrice,
) {
  type DocResult = {
    status: "answer" | "not_found" | "unavailable";
    answer?: string;
    sources?: unknown[];
  };
  const signal = AbortSignal.timeout(22_000);
  const params = [a.store, a.user.id, embeddingProfile()];
  const sql = `select c.id,d.id as document_id,d.title,v.id as version_id,v.version_no,c.section_path,c.content`;
  const exist = await db.query("select 1 " + scopedChunks + " limit 1", params);
  if (!exist.rowCount) return { status: "not_found" } as DocResult;
  if (!providerConfigured()) return { status: "unavailable" } as DocResult;
  try {
    const repairContext = Object.values(priceSelection ?? {}).join(" / ");
    // Preserve the shared repair context for retrieval. Quote selection below
    // sees the policy request separately, so the repair context is only a hint.
    const search = repairContext
      ? question + "\nDịch vụ đã chọn: " + repairContext
      : question;
    const [query] = await vectors([search], "query", signal);
    const threshold = Number(env.KNOWLEDGE_MIN_COSINE || ".35");
    if (!Number.isFinite(threshold) || threshold < -1 || threshold > 1)
      throw new Error("Invalid threshold");
    const scored = (await db.query<Source>(
      sql + ", 1-(c.embedding::public.vector operator(public.<=>) $4::public.vector) as score " + scopedChunks +
        " order by c.embedding::public.vector operator(public.<=>) $4::public.vector,c.id limit 5",
      [...params, JSON.stringify(query)],
    )).rows;
    const hits = scored.filter((r) => Number(r.score) >= threshold);
    if (!hits.length) return { status: "not_found" } as DocResult;
    // Permissions/version may have changed while embedding. Check each candidate before submitting source text.
    await role(db, a.store, a.user.id);
    const allowedBefore = (
      await db.query(
        "select c.id " + scopedChunks + " and c.id=any($4::uuid[])",
        [...params, hits.map((x) => x.id)],
      )
    ).rows;
    const before = new Set(allowedBefore.map((x) => x.id));
    const eligible = hits.filter((x) => before.has(x.id));
    if (!eligible.length) return { status: "not_found" } as DocResult;
    const quotes = await chooseQuotes(
      priceSelection ? documentQuestion(question, priceSelection) : question,
      eligible.map(({ id, content, title, section_path }) => ({
        id,
        content,
        title,
        section: section_path,
      })),
      signal,
      repairContext,
    );
    await role(db, a.store, a.user.id);
    const allowed = (
      await db.query(
        "select c.id " + scopedChunks + " and c.id=any($4::uuid[])",
        [...params, quotes.map((x) => x.id)],
      )
    ).rows;
    const ids = new Set(allowed.map((x) => x.id));
    const sources = quotes
      .filter((q) => ids.has(q.id))
      .map((q) => {
        const r = eligible.find((x) => x.id === q.id)!;
        return {
          chunkId: q.id,
          quote: q.quote,
          title: r.title,
          documentId: r.document_id,
          versionId: r.version_id,
          version: r.version_no,
          section: r.section_path,
        };
      });
    return sources.length
      ? ({
          status: "answer",
          answer: sources.map((r) => r.quote).join("\n\n"),
          sources,
        } as DocResult)
      : ({ status: "not_found" } as DocResult);
  } catch (e) {
    if (e instanceof ForbiddenException) throw e;
    return { status: "unavailable" } as DocResult;
  }
}
const rates = new Map<string, { until: number; n: number }>();
function admit(a: Access) {
  const now = Date.now(),
    key = a.user.id;
  if (rates.size >= 2048)
    for (const [k, v] of rates) if (v.until < now) rates.delete(k);
  let r = rates.get(key);
  if (!r || r.until < now) {
    if (rates.size >= 2048)
      throw new HttpException("Tạm giới hạn tra cứu.", 429);
    rates.set(key, (r = { until: now + 60_000, n: 0 }));
  }
  if (++r.n > 12)
    throw new HttpException("Chờ một phút trước khi tra cứu tiếp.", 429);
}
const priceDateConflict = "Đã có giá lên lịch từ ngày này hoặc sau ngày này.";
function pricePreviewErrors(
  rows: PriceChange[],
  errors: { row: number; message: string }[],
) {
  return errors
    .filter((e) => e.message !== priceDateConflict)
    .concat(
      rows
        .filter((r) => r.change === "conflict")
        .map((r) => ({
          row: r.row,
          message: priceDateConflict,
        })),
    );
}
function effectiveDate(raw: unknown) {
  const day = dateOf(raw);
  if (day < today())
    throw new BadRequestException("Không áp dụng ngày đã qua.");
  return day;
}
const importSummary = `select i.id, i.group_id, i.source_filename, i.effective_from::text as effective_from,
  i.status, i.created_at, i.applied_at, i.applied_by, m.name as applied_by_name,
  m.email as applied_by_email, jsonb_array_length(i.rows) as row_count,
  jsonb_array_length(i.errors) as error_count,
  (select count(*)::int from jsonb_array_elements(i.rows) as item
    where item->>'change' in ('added','changed')) as changed_count`;
const importFrom = ` from repair_price_imports i left join members m
  on m.store=i.store_id and m.account=i.applied_by
  where i.store_id=$1 and i.removed_at is null`;
async function priceImport(q: Runner, store: string, id: string) {
  const {
    rows: [r],
  } = await q.query(
    importSummary + ", i.rows, i.errors" + importFrom + " and i.id=$2",
    [store, id],
  );
  if (!r) throw missing();
  return r;
}
const previousPrice = `previous.store_id=item.store_id
  and (previous.device,previous.service,previous.grade)=(item.device,item.service,item.grade)
  and previous.effective_to=item.effective_from`;
async function reschedulePrices(
  c: PoolClient,
  store: string,
  id: string,
  effective: string,
  rows: PriceChange[],
) {
  const { rowCount } = await c.query(
    `select 1 from repair_price_items item
     left join repair_price_items previous on ${previousPrice}
     where item.store_id=$1 and item.import_id=$2
       and (previous.effective_from >= $3::date or item.effective_to <= $3::date)
     union all
     select 1 from unnest($4::uuid[]) as baseline(id)
     where not exists (
       select 1 from repair_price_items
       where store_id=$1 and id=baseline.id
         and effective_from <= $3::date and (effective_to > $3::date or effective_to is null)
     )
     limit 1`,
    [
      store,
      id,
      effective,
      rows.filter((r) => r.change === "unchanged").map((r) => r.baseline?.id),
    ],
  );
  if (rowCount)
    throw new ConflictException(
      "Ngày mới bị trùng hoặc vượt qua mốc hiệu lực của bảng giá khác.",
    );
  await c.query(
    `update repair_price_items previous set effective_to=$3
     from repair_price_items item
     where item.store_id=$1 and item.import_id=$2 and ${previousPrice}`,
    [store, id, effective],
  );
  await c.query(
    "update repair_price_items set effective_from=$3 where store_id=$1 and import_id=$2",
    [store, id, effective],
  );
}
@Controller("stores/:id/knowledge")
export class KnowledgeController {
  @Get("catalog") async catalog(@Req() req: Request, @Param("id") id: string) {
    await access(req, id);
    return cat();
  }
  @Get("documents") async docs(@Req() req: Request, @Param("id") id: string) {
    const a = await access(req, id, true);
    return (
      await db.query(
        "select id,title,category,visibility,current_version_id,created_at from knowledge_documents where store_id=$1 order by created_at desc limit 100",
        [a.store],
      )
    ).rows;
  }
  @Post("documents") async create(
    @Req() req: Request,
    @Param("id") id: string,
    @Body() b: any,
  ) {
    const a = await access(req, id, true);
    const title = field(b?.title, 160),
      category = field(b?.category, 80);
    const visibility = b?.visibility;
    if (visibility !== "staff" && visibility !== "owner_only")
      throw new BadRequestException("Phạm vi không hợp lệ.");
    return ownerWrite(a, async (c) => {
      const { rows } = await c.query(
        "insert into knowledge_documents(store_id,title,category,visibility) values($1,$2,$3,$4) returning id,title,category,visibility",
        [a.store, title, category, visibility],
      );
      return rows[0];
    });
  }
  @Get("documents/:d/versions") async versions(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("d") d: string,
    @Query("page") page?: string,
  ) {
    const a = await access(req, id, true);
    const offset = historyOffset(page);
    return (
      await db.query(
        "select id,version_no,source_filename,status,published_at,failure_code,created_at from knowledge_document_versions where store_id=$1 and document_id=$2 order by version_no desc limit $3 offset $4",
        [
          a.store,
          uuid(d),
          offset === null ? 100 : historyPageSize,
          offset ?? 0,
        ],
      )
    ).rows;
  }
  @Delete("documents/:d") async deleteDocument(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("d") d: string,
  ) {
    const a = await access(req, id, true),
      doc = uuid(d);
    return ownerWrite(a, async (c) => {
      const {
        rows: [document],
      } = await c.query(
        "select title from knowledge_documents where store_id=$1 and id=$2",
        [a.store, doc],
      );
      if (!document) throw missing();
      await c.query(
        "delete from knowledge_document_versions where store_id=$1 and document_id=$2",
        [a.store, doc],
      );
      await c.query(
        "delete from knowledge_documents where store_id=$1 and id=$2",
        [a.store, doc],
      );
      await audit(
        c,
        a.store,
        a.user,
        "knowledge_document_delete",
        document.title,
      );
      return { ok: true };
    });
  }
  @Post("documents/:d/versions")
  @UseInterceptors(upload)
  async word(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("d") d: string,
    @UploadedFile() file: Express.Multer.File,
  ) {
    const a = await access(req, id, true),
      doc = uuid(d),
      f = filename(file, ".docx");
    const parsed = await readDocx(file.buffer);
    if (chunkSections(parsed.sections).length > 180)
      throw new BadRequestException(
        "Word có quá nhiều mục. Hãy chia thành nhiều tài liệu.",
      );
    return ownerWrite(a, async (c) => {
      const {
        rows: [head],
      } = await c.query(
        "select id,current_version_id from knowledge_documents where store_id=$1 and id=$2",
        [a.store, doc],
      );
      if (!head) throw missing();
      const {
        rows: [r],
      } = await c.query(
        `insert into knowledge_document_versions(document_id,store_id,source_filename,version_no,base_version_id,created_by,status,sections,warnings)
        values($1,$2,$3,(select coalesce(max(version_no),0)+1 from knowledge_document_versions where document_id=$1),$4,$5,'draft',$6::jsonb,$7::jsonb)
        returning id,version_no,status,source_filename`,
        [
          doc,
          a.store,
          f,
          head.current_version_id,
          a.user.id,
          JSON.stringify(parsed.sections),
          JSON.stringify(parsed.warnings),
        ],
      );
      return { ...r, ...parsed };
    });
  }
  @Get("documents/:d/versions/:v") async version(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("d") d: string,
    @Param("v") v: string,
  ) {
    const a = await access(req, id);
    const {
      rows: [r],
    } = await db.query(
      `select d.title,v.id,v.version_no,v.source_filename,v.status,v.sections,v.warnings,v.published_at,v.failure_code
      from knowledge_document_versions v join knowledge_documents d on d.id=v.document_id and d.store_id=v.store_id
      where v.store_id=$1 and d.id=$2 and v.id=$3 and exists(
        select 1 from members m where m.store=d.store_id and m.account=$4 and m.active and
        (m.role='owner' or (d.visibility='staff' and v.status='published' and d.current_version_id=v.id)))`,
      [a.store, uuid(d), uuid(v), a.user.id],
    );
    if (!r) throw missing();
    return r;
  }
  @Post("documents/:d/versions/:v/publish") async publish(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("d") d: string,
    @Param("v") v: string,
  ) {
    const a = await access(req, id, true),
      doc = uuid(d),
      ver = uuid(v);
    return ownerWrite(a, async (c) => {
      const {
        rows: [r],
      } = await c.query(
        `select v.id,v.status,v.base_version_id,d.current_version_id from knowledge_document_versions v
        join knowledge_documents d on d.id=v.document_id and d.store_id=v.store_id where v.store_id=$1 and d.id=$2 and v.id=$3 for update of v`,
        [a.store, doc, ver],
      );
      if (!r) throw missing();
      if (
        r.status === "published" ||
        r.status === "archived" ||
        r.status === "indexing"
      )
        return { id: r.id, status: r.status };
      if (r.base_version_id !== r.current_version_id) throw stale();
      const status = providerConfigured() ? "indexing" : "failed",
        failureCode = status === "failed" ? "provider_unavailable" : null;
      await c.query(
        "update knowledge_document_versions set status=$1,publisher_id=$2,failure_code=$3,lease_id=null,lease_until=null where id=$4",
        [status, a.user.id, failureCode, ver],
      );
      return { id: r.id, status, failureCode };
    });
  }
  @Get("price-groups") async priceGroups(
    @Req() req: Request,
    @Param("id") id: string,
  ) {
    const a = await access(req, id, true);
    return (
      await db.query(
        "select id,title from repair_price_groups where store_id=$1 order by created_at desc,id desc",
        [a.store],
      )
    ).rows;
  }
  @Post("price-groups") async createPriceGroup(
    @Req() req: Request,
    @Param("id") id: string,
    @Body() b: any,
  ) {
    const a = await access(req, id, true),
      title = field(b?.title, 160);
    return ownerWrite(
      a,
      async (c) =>
        (
          await c.query(
            "insert into repair_price_groups(store_id,title) values($1,$2) returning id,title",
            [a.store, title],
          )
        ).rows[0],
    );
  }
  @Patch("price-groups/:g") async renamePriceGroup(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("g") g: string,
    @Body() b: any,
  ) {
    const a = await access(req, id, true),
      group = uuid(g),
      title = field(b?.title, 160);
    return ownerWrite(a, async (c) => {
      const {
        rows: [r],
      } = await c.query(
        "update repair_price_groups set title=$3 where store_id=$1 and id=$2 returning id,title",
        [a.store, group, title],
      );
      if (!r) throw missing();
      return r;
    });
  }
  @Delete("price-groups/:g") async deletePriceGroup(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("g") g: string,
  ) {
    const a = await access(req, id, true),
      group = uuid(g);
    return ownerWrite(a, async (c) => {
      await c.query(
        "delete from repair_price_imports where store_id=$1 and group_id=$2 and status='preview'",
        [a.store, group],
      );
      await c.query(
        "update repair_price_imports set group_id=null where store_id=$1 and group_id=$2",
        [a.store, group],
      );
      const { rowCount } = await c.query(
        "delete from repair_price_groups where store_id=$1 and id=$2",
        [a.store, group],
      );
      if (!rowCount) throw missing();
      await audit(c, a.store, a.user, "knowledge_price_group_delete", group);
      return { ok: true };
    });
  }
  @Get("price-imports") async imports(
    @Req() req: Request,
    @Param("id") id: string,
    @Query("page") page?: string,
    @Query("group") group?: string,
  ) {
    const a = await access(req, id, true);
    const offset = historyOffset(page);
    const filter =
      group === undefined
        ? ""
        : group === "ungrouped"
          ? " and i.group_id is null"
          : " and i.group_id=$4";
    const params = [
      a.store,
      offset === null ? 100 : historyPageSize,
      offset ?? 0,
    ];
    if (group !== undefined && group !== "ungrouped") params.push(uuid(group));
    return (
      await db.query(
        importSummary +
          importFrom +
          filter +
          " order by i.created_at desc,i.id desc limit $2 offset $3",
        params,
      )
    ).rows;
  }
  @Get("price-imports/:p") async oneImport(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("p") p: string,
  ) {
    const a = await access(req, id, true);
    return priceImport(db, a.store, uuid(p));
  }
  @Post(["price-imports", "price-groups/:g/imports"])
  @UseInterceptors(upload)
  async excel(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("g") g: string | undefined,
    @UploadedFile() file: Express.Multer.File,
    @Body() b: any,
  ) {
    const a = await access(req, id, true),
      f = filename(file, ".xlsx"),
      effective = effectiveDate(b?.effectiveFrom),
      group = g === undefined ? null : uuid(g);
    const p = await readXlsx(file.buffer, cat());
    return ownerWrite(a, async (c) => {
      if (group) {
        const { rowCount } = await c.query(
          "select 1 from repair_price_groups where store_id=$1 and id=$2",
          [a.store, group],
        );
        if (!rowCount) throw missing();
      }
      const rows = await compare(c, a.store, p.rows, effective);
      const errors = pricePreviewErrors(rows, p.errors);
      const {
        rows: [r],
      } = await c.query(
        `insert into repair_price_imports(store_id,source_filename,effective_from,created_by,status,rows,errors,group_id)
        values($1,$2,$3,$4,'preview',$5::jsonb,$6::jsonb,$7)
        returning id,status,effective_from::text as effective_from,source_filename,group_id`,
        [
          a.store,
          f,
          effective,
          a.user.id,
          JSON.stringify(rows),
          JSON.stringify(errors),
          group,
        ],
      );
      return { ...r, rows, errors };
    });
  }
  @Patch("price-imports/:p") async changePriceDate(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("p") p: string,
    @Body() b: any,
  ) {
    const a = await access(req, id, true),
      x = uuid(p),
      effective = effectiveDate(b?.effectiveFrom);
    return ownerWrite(a, async (c) => {
      const r = await priceImport(c, a.store, x);
      if (
        b?.expectedEffectiveFrom !== undefined &&
        r.effective_from !== b.expectedEffectiveFrom
      )
        throw stale();
      if (r.status === "applied" && r.effective_from === effective) return r;
      let { rows, errors } = r;
      if (r.status === "applied") {
        if (r.effective_from <= today())
          throw new ConflictException(
            "Chỉ có thể đổi ngày của bảng giá chưa đến ngày hiệu lực.",
          );
        await reschedulePrices(c, a.store, x, effective, rows);
      } else {
        rows = await compare(c, a.store, rows, effective);
        errors = pricePreviewErrors(rows, errors);
      }
      await c.query(
        "update repair_price_imports set effective_from=$3,rows=$4::jsonb,errors=$5::jsonb where store_id=$1 and id=$2",
        [a.store, x, effective, JSON.stringify(rows), JSON.stringify(errors)],
      );
      await audit(c, a.store, a.user, "knowledge_price_reschedule", x);
      return { ...r, effective_from: effective, rows, errors };
    });
  }
  @Patch("price-imports/:p/group") async movePriceImport(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("p") p: string,
    @Body() b: any,
  ) {
    const a = await access(req, id, true),
      x = uuid(p),
      group = b?.groupId === null ? null : uuid(b?.groupId);
    return ownerWrite(a, async (c) => {
      if (group) {
        const { rowCount } = await c.query(
          "select 1 from repair_price_groups where store_id=$1 and id=$2",
          [a.store, group],
        );
        if (!rowCount) throw missing();
      }
      const { rowCount } = await c.query(
        "update repair_price_imports set group_id=$3 where store_id=$1 and id=$2 and removed_at is null",
        [a.store, x, group],
      );
      if (!rowCount) throw missing();
      return { ok: true };
    });
  }
  @Delete("price-imports/:p") async deletePriceImport(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("p") p: string,
    @Body() b: any,
  ) {
    const a = await access(req, id, true),
      x = uuid(p);
    return ownerWrite(a, async (c) => {
      const r = await priceImport(c, a.store, x);
      const day = today();
      const scheduled = r.status === "applied" && r.effective_from > day;
      if (
        (b?.expectedStatus !== undefined && r.status !== b.expectedStatus) ||
        (b?.expectedEffectiveFrom !== undefined &&
          r.effective_from !== b.expectedEffectiveFrom) ||
        (b?.expectedScheduled !== undefined && scheduled !== b.expectedScheduled)
      )
        throw stale();
      if (r.status === "preview") {
        await c.query(
          "delete from repair_price_imports where store_id=$1 and id=$2",
          [a.store, x],
        );
      } else {
        if (scheduled) {
          await c.query(
            `update repair_price_items previous set effective_to=item.effective_to
             from repair_price_items item
             where item.store_id=$1 and item.import_id=$2 and ${previousPrice}`,
            [a.store, x],
          );
        }
        await c.query(
          `update repair_price_items set effective_to=$3
           where store_id=$1 and import_id=$2 and effective_from < $3::date
             and (effective_to > $3::date or effective_to is null)`,
          [a.store, x, day],
        );
        await c.query(
          "delete from repair_price_items where store_id=$1 and import_id=$2 and effective_from >= $3::date",
          [a.store, x, day],
        );
        await c.query(
          "update repair_price_imports set removed_at=now() where store_id=$1 and id=$2",
          [a.store, x],
        );
      }
      await audit(c, a.store, a.user, "knowledge_price_import_delete", x);
      return { ok: true };
    });
  }
  @Post("price-imports/:p/apply") async apply(
    @Req() req: Request,
    @Param("id") id: string,
    @Param("p") p: string,
    @Body() b: any,
  ) {
    const a = await access(req, id, true),
      x = uuid(p);
    return ownerWrite(a, async (c) => {
      const {
        rows: [r],
      } = await c.query(
        "select id, status, rows, errors, effective_from::text as effective_from, applied_at from repair_price_imports where id=$1 and store_id=$2 and removed_at is null for update",
        [x, a.store],
      );
      if (!r) throw missing();
      if (
        b?.expectedEffectiveFrom !== undefined &&
        r.effective_from !== b.expectedEffectiveFrom
      )
        throw stale();
      if (r.status === "applied")
        return {
          id: x,
          status: r.status,
          appliedAt: r.applied_at,
          changed: r.rows.filter((v: PriceChange) => v.change !== "unchanged")
            .length,
        };
      if (r.errors.length || !r.rows.length)
        throw new BadRequestException("Bản xem trước có lỗi.");
      if (r.effective_from < today()) throw stale();
      const current = await compare(c, a.store, r.rows, r.effective_from);
      for (const [i, item] of current.entries()) {
        if (
          item.change === "conflict" ||
          item.change !== r.rows[i].change ||
          item.baseline?.id !== r.rows[i].baseline?.id
        )
          throw stale();
      }
      let changed = 0;
      for (const item of current) {
        if (item.change === "unchanged") continue;
        if (item.baseline)
          await c.query(
            "update repair_price_items set effective_to=$1 where store_id=$2 and id=$3",
            [r.effective_from, a.store, item.baseline.id],
          );
        await c.query(
          `insert into repair_price_items(store_id,device,service,grade,part_vnd,labor_vnd,effective_from,import_id)
          values($1,$2,$3,$4,$5,$6,$7,$8)`,
          [
            a.store,
            item.device,
            item.service,
            item.grade,
            item.partVnd,
            item.laborVnd,
            r.effective_from,
            x,
          ],
        );
        changed++;
      }
      const {
        rows: [{ applied_at }],
      } = await c.query(
        "update repair_price_imports set status='applied',applied_at=now(),applied_by=$2 where id=$1 returning applied_at",
        [x, a.user.id],
      );
      await audit(c, a.store, a.user, "knowledge_price_apply", x);
      return { id: x, status: "applied", appliedAt: applied_at, changed };
    });
  }
  @Post("ask") async ask(
    @Req() req: Request,
    @Param("id") id: string,
    @Body() b: any,
  ) {
    const a = await access(req, id),
      kind = mode(b?.mode),
      question = field(b?.question, 800),
      day = b?.asOf == null ? today() : dateOf(b.asOf);
    admit(a);
    const query =
      kind === "document" ? null : resolvePriceQuery(question, b?.selection);
    const offset = b?.optionOffset ?? 0;
    if (!Number.isSafeInteger(offset) || offset < 0 || offset > 1_000_000)
      throw new BadRequestException("Vị trí gợi ý không hợp lệ.");
    const [p, d] = await Promise.all([
      query ? price(a, query, question, day, offset) : null,
      kind === "price" ? null : documentAnswer(a, question, query?.selected),
    ]);
    await role(db, a.store, a.user.id);
    const statuses = [p?.status, d?.status].filter(Boolean);
    const status = statuses.every((x) => x === "answer")
      ? "answer"
      : statuses.includes("answer")
        ? "partial"
        : statuses.includes("clarify")
          ? "clarify"
          : statuses.includes("unavailable")
            ? "unavailable"
            : "not_found";
    return { mode: kind, status, price: p, document: d };
  }
}
type Job = {
  id: string;
  document_id: string;
  store_id: string;
  publisher_id: string;
  base_version_id: string | null;
  lease_id: string;
  sections: Array<{ path: string; text: string }>;
};
let working = false;
async function runJob() {
  const lease = randomUUID();
  const {
    rows: [j],
  } = await db.query<Job>(
    `with next as (
    select id from knowledge_document_versions where status='indexing' and (lease_until is null or lease_until < now())
    order by created_at,id limit 1 for update skip locked
  ) update knowledge_document_versions v set lease_id=$1, lease_until=now()+interval '2 minutes'
    from next where v.id=next.id returning v.*`,
    [lease],
  );
  if (!j) return;
  try {
    await role(db, j.store_id, j.publisher_id, true);
    const chunks = chunkSections(j.sections);
    if (!chunks.length || chunks.length > 180)
      throw new Error("Invalid chunk count");
    const profile = embeddingProfile();
    const embedding = await vectors(
      chunks.map((x) => x.path + "\n" + x.text),
      "document",
      AbortSignal.timeout(75_000),
    );
    await transaction(async (c) => {
      await lock(c, j.store_id);
      await role(c, j.store_id, j.publisher_id, true);
      const {
        rows: [v],
      } = await c.query(
        "select status,lease_id from knowledge_document_versions where id=$1 for update",
        [j.id],
      );
      if (v?.status !== "indexing" || v.lease_id !== lease) return;
      const {
        rows: [doc],
      } = await c.query(
        "select current_version_id from knowledge_documents where id=$1 and store_id=$2",
        [j.document_id, j.store_id],
      );
      if (!doc || doc.current_version_id !== j.base_version_id) throw stale();
      for (const [i, x] of chunks.entries()) {
        await c.query(
          `insert into knowledge_chunks(version_id,position,section_path,content,embedding,embedding_model)
          values($1,$2,$3,$4,$5,$6) on conflict(version_id,position) do update set section_path=excluded.section_path,content=excluded.content,embedding=excluded.embedding,embedding_model=excluded.embedding_model`,
          [j.id, i, x.path, x.text, embedding[i], profile],
        );
      }
      if (j.base_version_id)
        await c.query(
          "update knowledge_document_versions set status='archived' where id=$1 and document_id=$2",
          [j.base_version_id, j.document_id],
        );
      await c.query(
        "update knowledge_document_versions set status='published',published_at=now(),lease_id=null,lease_until=null,failure_code=null where id=$1",
        [j.id],
      );
      await c.query(
        "update knowledge_documents set current_version_id=$1 where id=$2 and store_id=$3",
        [j.id, j.document_id, j.store_id],
      );
      await c.query(
        `insert into audit(store,actor,email,action,target) select store,account,email,'knowledge_document_publish',$3
        from members where store=$1 and account=$2 and role='owner' and active`,
        [j.store_id, j.publisher_id, j.id],
      );
    });
  } catch (e) {
    const error =
      e instanceof ConflictException
        ? "stale_version"
        : e instanceof ForbiddenException
          ? "owner_changed"
          : "index_failed";
    await db.query(
      "update knowledge_document_versions set status='failed',failure_code=$3,lease_id=null,lease_until=null where id=$1 and lease_id=$2 and status='indexing'",
      [j.id, lease, error],
    );
  }
}
async function indexPriceEmbeddings() {
  const profile = embeddingProfile();
  const { rows } = await db.query<{
    store_id: string;
    device: string;
    service: string;
    grade: string;
  }>(
    `select distinct p.store_id,p.device,p.service,p.grade from repair_price_items p
     where not exists (
       select 1 from repair_price_embeddings e where e.store_id=p.store_id
         and e.device=p.device and e.service=p.service and e.grade=p.grade
         and e.embedding_model=$1
     ) order by p.store_id,p.device,p.service,p.grade limit 12`,
    [profile],
  );
  if (!rows.length) return;
  const embeddings = await vectors(
    rows.map(({ device, service, grade }) =>
      `Mẫu máy: ${norm(device)}\nDịch vụ sửa chữa: ${norm(service)}\nLoại linh kiện: ${norm(grade)}`,
    ),
    "document",
    AbortSignal.timeout(15_000),
  );
  await transaction(async (c) => {
    for (const [i, row] of rows.entries()) {
      await c.query(
        `insert into repair_price_embeddings(store_id,device,service,grade,embedding_model,embedding)
         values($1,$2,$3,$4,$5,$6) on conflict do nothing`,
        [row.store_id, row.device, row.service, row.grade, profile, embeddings[i]],
      );
    }
  });
}

export function startKnowledge() {
  const tick = async () => {
    if (working || !providerConfigured()) return;
    working = true;
    try {
      await runJob();
    } catch {
      console.warn("Knowledge indexing temporarily unavailable");
    } finally {
      working = false;
    }
  };
  setInterval(() => void tick(), 1500).unref();

  const indexPrices = async () => {
    let delay = 10_000;
    try {
      if (providerConfigured()) await indexPriceEmbeddings();
    } catch {
      delay = 60_000;
      console.warn("Price embedding indexing temporarily unavailable");
    }
    setTimeout(() => void indexPrices(), delay).unref();
  };
  void indexPrices();
}
