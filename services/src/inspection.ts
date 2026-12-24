import {
  BadRequestException,
  Body,
  Controller,
  ForbiddenException,
  Get,
  HttpCode,
  NotFoundException,
  Param,
  Post,
  Query,
  Req,
  ServiceUnavailableException,
  StreamableFile,
  UploadedFile,
  UploadedFiles,
  UseInterceptors,
} from '@nestjs/common';
import {
  FileFieldsInterceptor,
  FileInterceptor,
} from '@nestjs/platform-express';
import { Request } from 'express';
import { randomUUID } from 'node:crypto';
import { taskOverview } from './task-overview';
import { Pool, PoolClient } from 'pg';
import { db, env, field, historyOffset, historyPageSize, internal, requireActiveStore, transaction, uuid, worker } from './common';

const headers = { 'x-worker-key': env.DEFECT_WORKER_KEY || '' };
const upload = FileInterceptor('image', {
  limits: { fileSize: 25 * 1024 * 1024, files: 1, fields: 10, fieldSize: 1024 },
});
const keyboardUpload = FileFieldsInterceptor(
  [
    { name: 'image', maxCount: 1 },
    { name: 'reference', maxCount: 1 },
  ],
  {
    limits: {
      fileSize: 25 * 1024 * 1024,
      files: 2,
      fields: 10,
      fieldSize: 1024,
    },
  },
);

function imageType(bytes?: Buffer) {
  if (!bytes) return null;
  if (bytes.subarray(0, 3).toString('hex') === 'ffd8ff') return 'image/jpeg';
  if (bytes.subarray(0, 8).toString('hex') === '89504e470d0a1a0a')
    return 'image/png';
  if (
    bytes.toString('ascii', 0, 4) === 'RIFF' &&
    bytes.toString('ascii', 8, 12) === 'WEBP'
  )
    return 'image/webp';
  return null;
}
const legacyScope = `store=$1 and ($2::uuid is null or (account=$2 and (round_id is null or exists (
  select 1 from inspection_rounds r join inspection_tasks t on t.id=r.task
  where r.id=inspections.round_id and t.store=$1 and t.assignee=$2))))`;
const scope = `${legacyScope} and not exists (
  select 1 from intake_photos p where p.inspection_id=inspections.id and p.receipt_id is null)`;
const historyDevice = `coalesce((select r.device from intake_photos p
  join intake_receipts r on r.id=p.receipt_id where p.inspection_id=inspections.id),device)`;
const phoneHistory = `eligible as not materialized (
  select * from inspections where ${scope} and kind='phone'
), batches as (
  select account,batch,max(created) as created,count(*)::int as scans,
    count(*) filter(where result->>'hasDefect'='true')::int as defects
  from eligible group by account,batch
)`;

// The final check locks the same task row that reassignment updates. Read the
// latest round in a second statement so a completed reassignment is visible.
async function writableRound(
  client: Pool | PoolClient,
  round: string,
  store: string,
  account: string,
  kind: string,
  lock: boolean,
) {
  const task = (
    await client.query(
      `select t.id,t.device from inspection_tasks t join inspection_rounds r on r.task=t.id
    where r.id=$1 and r.assignee=$3 and t.store=$2 and t.assignee=$3 and t.kind=$4 and t.status='in_progress'
    ${lock ? 'for update of t' : ''}`,
      [round, store, account, kind],
    )
  ).rows[0];
  if (task) {
    const latest = (
      await client.query(
        'select id from inspection_rounds where task=$1 order by number desc limit 1',
        [task.id],
      )
    ).rows[0];
    if (latest?.id === round) return task.device as string;
  }
  throw new ForbiddenException(
    'Bạn không còn quyền kiểm tra thiết bị trong đợt này.',
  );
}
const day = "(created at time zone 'Asia/Ho_Chi_Minh')::date";
const failure = () =>
  new ServiceUnavailableException(
    'Dịch vụ phân tích chưa sẵn sàng. Vui lòng thử lại sau.',
  );
async function context(req: Request) {
  const { user, store } = await internal('store', '/me/store', req);
  if (!store)
    throw new ForbiddenException('Bạn chưa được cấp quyền vào cửa hàng.');
  return {
    user,
    store,
    params: [store.id, store.role === 'owner' ? null : user.id],
  };
}
function summary(r: any) {
  const x = r.result;
  return {
    scanId: r.id,
    sessionId: r.batch,
    surface: r.surface,
    deviceInfo: r.device,
    createdAt: r.created,
    author: r.author,
    originalFilename: r.filename,
    displayImageUrl: x.displayImage?.url,
    sourceImageUrl: x.sourceImage?.url,
    hasDefect: x.hasDefect,
    detectionCount: x.detections?.length ?? 0,
    status: x.status,
    estimatedSeverity: x.severity?.estimated_severity,
    needsReview: x.severity?.needs_review,
    totalMs: x.processing?.totalMs,
  };
}
function detail(r: any) {
  return {
    ...r.result,
    author: r.author,
    createdAt: r.created,
    deviceInfo: r.device,
    surface: r.surface,
    sessionId: r.batch,
  };
}
function sessions(rows: any[]) {
  const groups = new Map<string, any>();
  for (const r of rows) {
    const item = summary(r),
      key = r.account + '/' + r.batch;
    const s = groups.get(key) ?? {
      sessionId: r.batch,
      createdAt: r.created,
      deviceInfo: r.device,
      author: r.author,
      otherScans: [],
      needsReview: false,
      hasDefect: false,
    };
    s.needsReview ||= !!item.needsReview;
    s.hasDefect ||= !!item.hasDefect;
    const levels = ['none', 'minor', 'moderate', 'severe', 'critical'];
    if (
      !s.overallSeverity ||
      levels.indexOf(item.estimatedSeverity) > levels.indexOf(s.overallSeverity)
    )
      s.overallSeverity = item.estimatedSeverity;
    if (r.surface === 'front' && !s.frontScan) s.frontScan = item;
    else if (r.surface === 'back' && !s.backScan) s.backScan = item;
    else s.otherScans.push(item);
    groups.set(key, s);
  }
  return [...groups.values()];
}
@Controller()
export class Inspection {
  @Post('detections')
  @HttpCode(200)
  @UseInterceptors(upload)
  phone(
    @Req() req: Request,
    @UploadedFile() image: Express.Multer.File,
    @Body() b: any,
  ) {
    return this.analyze(req, image, b, 'phone');
  }
  @Post('keyboard-inspections')
  @HttpCode(200)
  @UseInterceptors(keyboardUpload)
  keyboard(
    @Req() req: Request,
    @UploadedFiles()
    files: { image?: Express.Multer.File[]; reference?: Express.Multer.File[] },
    @Body() b: any,
  ) {
    return this.analyze(
      req,
      files?.image?.[0],
      b,
      'keyboard',
      files?.reference?.[0],
    );
  }
  private async analyze(
    req: Request,
    image: Express.Multer.File | undefined,
    b: any,
    kind: string,
    reference?: Express.Multer.File,
  ) {
    const { store, user } = await context(req);
    requireActiveStore(store);
    const bytes = image?.buffer;
    const mime = imageType(bytes);
    if (!image || !bytes || !mime)
      throw new BadRequestException('Hãy chọn ảnh JPEG, PNG hoặc WebP.');
    if (reference && !imageType(reference.buffer))
      throw new BadRequestException('Ảnh mẫu phải là JPEG, PNG hoặc WebP.');
    const phone = kind === 'phone',
      surface = phone ? field(b.surface ?? 'unknown', 24) : null;
    if (
      surface &&
      ![
        'front',
        'back',
        'unknown',
        'edgeTop',
        'edgeBottom',
        'edgeLeft',
        'edgeRight',
        'cameraIsland',
      ].includes(surface)
    )
      throw new BadRequestException();
    const batch = b.sessionId ? uuid(b.sessionId) : null,
      device = b.deviceInfo ? field(b.deviceInfo, 160) : null;
    const round = b.roundId === undefined ? null : uuid(b.roundId);
    const intake = b.intake === 'true';
    if (intake && store.role !== 'staff') throw new ForbiddenException();
    if (
      intake &&
      (round ||
        (phone && (!batch || !['front', 'back'].includes(surface ?? ''))))
    )
      throw new BadRequestException('Kiểm tra phiên chụp tiếp nhận.');
    if (round) {
      if (store.role !== 'staff') throw new ForbiddenException();
      await writableRound(db, round, store.id, user.id, kind, false);
    }
    const url = new URL('/analyze', worker(kind));
    if (surface) {
      url.searchParams.set('surface', surface);
      url.searchParams.set(
        'complete',
        String(b.fullSurfaceConfirmed === 'true'),
      );
      if (b.surfaceAspectRatio) {
        const aspect = Number(b.surfaceAspectRatio);
        if (!(aspect >= 0.1 && aspect <= 3)) throw new BadRequestException();
        url.searchParams.set('aspect', String(aspect));
      }
    }
    let result: any, id: string;
    try {
      const response = await fetch(url, {
        headers: reference
          ? { ...headers, 'content-type': 'application/json' }
          : headers,
        method: 'POST',
        body: reference
          ? JSON.stringify({
              image: bytes.toString('base64'),
              reference: reference.buffer.toString('base64'),
            })
          : new Uint8Array(bytes),
        signal: AbortSignal.timeout(330000),
        redirect: 'error',
      });
      if ([400, 413, 422].includes(response.status))
        throw new BadRequestException('Ảnh không đọc được. Vui lòng chụp lại.');
      if (!response.ok) throw failure();
      result = await response.json();
      id = uuid(phone ? result.scanId : result.inspectionId);
      if (
        !result.sourceImage ||
        !result.displayImage ||
        !result.assets ||
        !result.status ||
        (phone ? !result.severity || !result.damage : !result.keyboard)
      )
        throw failure();
      if (result.damage) delete result.damage.error;
      const prefix = phone
        ? '/api/damage-assets/' + id + '/'
        : '/api/keyboard-inspections/' + id + '/assets/';
      for (const path of [
        result.sourceImage.url,
        result.displayImage.url,
        ...Object.values(result.assets),
      ]) {
        if (
          path != null &&
          (typeof path !== 'string' ||
            !path.startsWith(prefix) ||
            !/^\w+\.png$/.test(path.slice(prefix.length)))
        )
          throw failure();
      }
    } catch (e) {
      if (e instanceof BadRequestException && e.message.startsWith('Ảnh'))
        throw e;
      if (!intake) throw failure();
      id = randomUUID();
      const original = { url: '/api/receipts/photos/' + id };
      result = {
        status: 'processing_error',
        sourceImage: original,
        displayImage: original,
        assets: {},
        ...(phone
          ? {
              scanId: id,
              severity: { status: 'insufficient_evidence', needs_review: true },
              damage: { status: 'processing_error' },
            }
          : { inspectionId: id, keyboard: {}, summary: { needsReview: true } }),
      };
    }
    const row = await transaction(async (client) => {
      const deviceName = round
        ? await writableRound(client, round, store.id, user.id, kind, true)
        : device;
      const latest = await context(req);
      requireActiveStore(latest.store);
      if (
        latest.store.id !== store.id ||
        latest.user.id !== user.id ||
        latest.store.status_version !== store.status_version ||
        ((round || intake) && latest.store.role !== 'staff')
      ) throw new ForbiddenException('Quyền kiểm tra đã thay đổi. Hãy bắt đầu lượt kiểm tra mới.');
      const saved = (
        await client.query(
          'insert into inspections(id,store,account,author,kind,batch,surface,device,filename,result,round_id) values($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) returning *',
          [
            id,
            store.id,
            user.id,
            user.name,
            kind,
            batch || id,
            surface,
            deviceName,
            image.originalname.slice(0, 250),
            result,
            round,
          ],
        )
      ).rows[0];
      if (intake)
        await client.query(
          'insert into intake_photos(inspection_id,mime,original) values($1,$2,$3)',
          [id, mime, bytes],
        );
      return saved;
    });
    return detail(row);
  }
  @Get('overview') async overview(@Req() req: Request) {
    const { params } = await context(req);
    const result = await db.query(
      `select kind,count(*)::int as total,count(*) filter(where review)::int as review from (select kind,account,batch,bool_or(coalesce((result#>>'{severity,needs_review}')::boolean,(result#>>'{summary,needsReview}')::boolean,false)) review from inspections where ${scope} group by kind,account,batch) t group by kind`,
      params,
    );
    const recent = (
      await db.query(
        `select id,kind,${historyDevice} as device,created,author,result->>'status' status,result->'hasDefect' defect from inspections where ${scope} order by created desc limit 6`,
        params,
      )
    ).rows;
    return { counts: result.rows, recent, tasks: await taskOverview(params) };
  }
  @Get('scans/dates') async dates(@Req() req: Request, @Query('page') page?: string) {
    const { params } = await context(req);
    const offset = historyOffset(page);
    return (
      await db.query(
        `with ${phoneHistory}
         select ${day}::text as date,count(*)::int "sessionCount",sum(scans)::int "scanCount",sum(defects)::int "hasDefectCount"
         from batches group by 1 order by 1 desc limit $3 offset $4`,
        [...params, offset === null ? null : historyPageSize, offset ?? 0],
      )
    ).rows;
  }
  @Get('scans/sessions') async batches(
    @Req() req: Request,
    @Query('date') date?: string,
    @Query('page') page?: string,
  ) {
    const { params } = await context(req);
    if (date && !/^\d{4}-\d{2}-\d{2}$/.test(date))
      throw new BadRequestException();
    const offset = historyOffset(page);
    return sessions(
      (
        await db.query(
          `with ${phoneHistory}, page as (
             select account,batch from batches where ($3::text is null or ${day}::text=$3)
             order by created desc,account,batch limit $4 offset $5
           )
           select e.*,coalesce(r.device,e.device) as device from eligible e join page using(account,batch)
           left join intake_photos p on p.inspection_id=e.id
           left join intake_receipts r on r.id=p.receipt_id
           order by e.created desc,e.account,e.batch,e.id`,
          [...params, date || null, offset === null ? null : historyPageSize, offset ?? 0],
        )
      ).rows,
    );
  }
  @Get(['scans', 'keyboard-inspections']) async history(
    @Req() req: Request,
    @Query() q: any,
  ) {
    const { params } = await context(req);
    const kind = req.path.startsWith('/scans') ? 'phone' : 'keyboard',
      size = Number(q.size ?? 20),
      page = Number(q.page ?? 0);
    if (
      !Number.isInteger(size) ||
      size < 1 ||
      size > 100 ||
      !Number.isInteger(page) ||
      page < 0 ||
      page > 1000000
    )
      throw new BadRequestException();
    const filter = `${scope} and kind=$3 and ($4::text is null or result->>'hasDefect'=$4)`;
    const values = [...params, kind, q.hasDefect ?? null];
    const totalElements = (
      await db.query(
        'select count(*)::int as n from inspections where ' + filter,
        values,
      )
    ).rows[0].n;
    const rows = (
      await db.query(
        `select inspections.*,${historyDevice} as device from inspections where ${filter} order by created ${q.sortDir === 'asc' ? 'asc' : 'desc'},id limit $5 offset $6`,
        [...values, size, page * size],
      )
    ).rows;
    return {
      content: rows.map(kind === 'phone' ? summary : detail),
      number: page,
      size,
      totalElements,
      totalPages: Math.ceil(totalElements / size),
      empty: !rows.length,
      last: (page + 1) * size >= totalElements,
    };
  }
  private async find(req: Request, id: string, kind: string) {
    const { user, params } = await context(req);
    const row = (
      await db.query(
        `select inspections.*,coalesce(r.device,inspections.device) as device,(p.inspection_id is not null) as intake from inspections
        left join intake_photos p on p.inspection_id=inspections.id
        left join (select id,device from intake_receipts) r on r.id=p.receipt_id
        where inspections.id=$3 and inspections.kind=$4 and (
          (p.inspection_id is null and ${legacyScope}) or
          (p.inspection_id is not null and store=$1 and (account=$5 or p.receipt_id is not null)))`,
        [...params, uuid(id), kind, user.id],
      )
    ).rows[0];
    if (!row) throw new NotFoundException();
    return row;
  }
  @Get(['scans/:id', 'keyboard-inspections/:id']) async read(
    @Req() req: Request,
    @Param('id') id: string,
  ) {
    return detail(
      await this.find(
        req,
        id,
        req.path.startsWith('/scans/') ? 'phone' : 'keyboard',
      ),
    );
  }
  @Get(['damage-assets/:id/:file', 'keyboard-inspections/:id/assets/:file'])
  async asset(
    @Req() req: Request,
    @Param('id') id: string,
    @Param('file') file: string,
  ) {
    const kind = req.path.startsWith('/damage-assets/') ? 'phone' : 'keyboard';
    const { result, round_id, intake } = await this.find(req, id, kind);
    if (
      !/^[a-z_]+\.png$/.test(file) ||
      ![
        result.sourceImage.url,
        result.displayImage.url,
        ...Object.values(result.assets),
      ].includes('/api' + req.path)
    )
      throw new NotFoundException();
    const path =
      kind === 'phone'
        ? '/api' + req.path
        : '/api/keyboard-assets/' + id + '/' + file;
    let bytes: Buffer;
    try {
      const r = await fetch(worker(kind) + path, {
        headers,
        redirect: 'error',
        signal: AbortSignal.timeout(20000),
      });
      if (r.status === 404) throw new NotFoundException();
      if (!r.ok || r.headers.get('content-type') !== 'image/png')
        throw failure();
      bytes = Buffer.from(await r.arrayBuffer());
    } catch (e) {
      if (e instanceof NotFoundException) throw e;
      throw failure();
    }
    if (round_id || intake) await this.find(req, id, kind);
    return new StreamableFile(bytes, { type: 'image/png' });
  }
}
