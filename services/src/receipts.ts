import {
  BadRequestException,
  Body,
  ConflictException,
  Controller,
  ForbiddenException,
  Get,
  NotFoundException,
  Param,
  Post,
  Query,
  Req,
  StreamableFile,
} from '@nestjs/common';
import { Request } from 'express';
import { db, field, internal, transaction, uuid } from './common';
import { membership, operatingMembership } from './task-access';

const columns = 'id,kind,device,author,reported_issue,conclusion,note,created,work_status,assignee,assignee_name,work_version';
const detailColumns = columns + ',customer_name,customer_phone';

function contactPhone(raw: unknown) {
  const input = typeof raw === 'string' ? raw : '';
  const trimmed = input.trim();
  const phone = trimmed.replace(/[ ().-]/g, '');
  if (
    trimmed.length > 32 ||
    /[\x00-\x1f]/.test(input) ||
    !/^\+?[0-9]{7,15}$/.test(phone)
  ) {
    throw new BadRequestException('Số điện thoại không hợp lệ');
  }
  return phone;
}

@Controller('receipts')
export class Receipts {
  @Get() async list(@Req() req: Request, @Query() query: any) {
    const { store, user } = await membership(req);
    const scope = query.scope ?? 'all';
    if (!['all', 'unassigned', 'mine', 'processing', 'completed', 'work'].includes(scope))
      throw new BadRequestException('Bộ lọc không hợp lệ.');
    const assignee = store.role === 'owner'
      ? query.assignee === undefined ? null : uuid(query.assignee)
      : user.id;
    const page = Number(query.page ?? 0);
    if (!Number.isInteger(page) || page < 0 || page > 100000)
      throw new BadRequestException('Trang không hợp lệ.');
    const search =
      query.search === undefined ? '' : field(query.search, 160, 0);
    const rows = (
      await db.query(
        `select ${columns} from intake_receipts
        where store=$1 and strpos(lower(concat_ws(' ',device,author,id)),lower($2))>0
        and ($4='all' or ($4='unassigned' and work_status='unassigned')
          or ($4='mine' and assignee=$5 and work_status='in_progress')
          or ($4='processing' and ($6::uuid is null or assignee=$6) and work_status='in_progress')
          or ($4='completed' and ($6::uuid is null or assignee=$6) and work_status='completed')
          or ($4='work' and ($6::uuid is null or assignee=$6)))
        order by created desc,id desc limit 31 offset $3`,
        [store.id, search, page * 30, scope, user.id, assignee],
      )
    ).rows;
    const stats = (
      await db.query(
        `select count(*)::int as total,
          count(*) filter(where (created at time zone 'Asia/Ho_Chi_Minh')::date =
            (now() at time zone 'Asia/Ho_Chi_Minh')::date)::int as today,
          count(*) filter(where conclusion='inconclusive')::int as inconclusive
        from intake_receipts where store=$1`,
        [store.id],
      )
    ).rows[0];
    const { rows: workRows } = await db.query(
      `select assignee,work_status,count(*)::int as total from intake_receipts
       where store=$1 and ($2::uuid is null or assignee=$2)
       group by assignee,work_status`,
      [store.id, store.role === 'owner' ? null : user.id],
    );
    const work = { in_progress: 0, completed: 0, unassigned: 0, total: 0 };
    const employees: Record<string, number> = {};
    for (const { assignee, work_status, total } of workRows) {
      work[work_status as 'in_progress' | 'unassigned' | 'completed'] += total;
      work.total += total;
      if (assignee && work_status === 'in_progress') employees[assignee] = total;
    }
    return {
      items: rows.slice(0, 30),
      next: rows.length > 30 ? page + 1 : null,
      stats,
      work: { ...work, employees },
    };
  }

  @Post() async create(@Req() req: Request, @Body() body: any) {
    const { store, user } = await operatingMembership(req);
    if (store.role !== 'staff')
      throw new ForbiddenException('Phiếu tiếp nhận do nhân viên xác nhận.');
    const id = uuid(body?.id),
      kind = body?.kind,
      conclusion = body?.conclusion;
    if (
      !['phone', 'keyboard'].includes(kind) ||
      !['no_defect', 'defect', 'inconclusive'].includes(conclusion)
    )
      throw new BadRequestException(
        'Chọn loại thiết bị và kết luận ngoại quan.',
      );
    const device = field(body.device, 160);
    const customerName = field(body.customerName, 120);
    const customerPhone = contactPhone(body.customerPhone);
    const issue = field(body.reportedIssue, 1000);
    const note = field(body.note ?? '', 1500, 0);
    if (
      !Array.isArray(body.imageIds) ||
      body.imageIds.length !== (kind === 'phone' ? 2 : 1)
    )
      throw new BadRequestException(
        'Điện thoại cần hai mặt, bàn phím cần một ảnh.',
      );
    const imageIds = (body.imageIds as unknown[])
      .map((value) => uuid(value).toLowerCase())
      .sort();
    return transaction(async (client) => {
      const inserted = await client.query(
        `insert into intake_receipts(id,store,account,author,kind,device,reported_issue,conclusion,note,customer_name,customer_phone,assignee,assignee_name)
         values($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$3,$4) on conflict(id) do nothing returning ${detailColumns}`,
        [
          id,
          store.id,
          user.id,
          user.name,
          kind,
          device,
          issue,
          conclusion,
          note,
          customerName,
          customerPhone,
        ],
      );
      if (!inserted.rowCount) {
        const existing = (
          await client.query(
            `select ${detailColumns}, array(select inspection_id from intake_photos
            where receipt_id=r.id order by inspection_id) as images from intake_receipts r
            where id=$1 and store=$2 and account=$3`,
            [id, store.id, user.id],
          )
        ).rows[0];
        if (
          existing?.kind !== kind ||
          existing.device !== device ||
          existing.customer_name !== customerName ||
          existing.customer_phone !== customerPhone ||
          existing.reported_issue !== issue ||
          existing.conclusion !== conclusion ||
          existing.note !== note ||
          String(existing.images) !== String(imageIds)
        )
          throw new ConflictException(
            'Mã phiếu đã dùng cho một lần tiếp nhận khác.',
          );
        const { images, ...receipt } = existing;
        return receipt;
      }
      const photos = (
        await client.query(
          `select i.batch,i.surface,p.receipt_id from intake_photos p
          join inspections i on i.id=p.inspection_id
          where i.id=any($1::uuid[]) and i.store=$2 and i.account=$3 and i.kind=$4
          order by i.id for update of p`,
          [imageIds, store.id, user.id, kind],
        )
      ).rows;
      if (photos.length !== imageIds.length || photos.some((p) => p.receipt_id))
        throw new BadRequestException(
          'Ảnh phải do bạn chụp cho phiếu và chưa được dùng.',
        );
      if (
        kind === 'phone' &&
        (photos[0].batch !== photos[1].batch ||
          photos
            .map((p) => p.surface)
            .sort()
            .join(',') !== 'back,front')
      )
        throw new BadRequestException(
          'Cần ảnh mặt trước và mặt sau cùng phiên chụp.',
        );
      const latest = await operatingMembership(req);
      if (latest.store.id !== store.id || latest.store.role !== 'staff' ||
          latest.store.status_version !== store.status_version || latest.user.id !== user.id)
        throw new ForbiddenException('Quyền tiếp nhận đã thay đổi. Hãy tải lại phiên làm việc.');
      await client.query(
        'update intake_photos set receipt_id=$1 where inspection_id=any($2::uuid[])',
        [id, imageIds],
      );
      return inserted.rows[0];
    });
  }

  @Post(':id/work') async updateWork(@Req() req: Request, @Param('id') id: string, @Body() body: any) {
    const action = body?.action;
    if (!['assign','claim','complete','return'].includes(action) || !Number.isSafeInteger(body?.version))
      throw new BadRequestException('Thao tác hoặc phiên bản phiếu không hợp lệ.');
    const assign = action === 'assign', claim = action === 'claim';
    const taking = assign || claim;
    const { store, user } = await operatingMembership(req, assign);
    if (claim && store.role !== 'staff')
      throw new ForbiddenException('Chỉ nhân viên mới được tự nhận việc.');
    const reason = action === 'return' ? field(body.reason, 500) : null;
    return transaction(async (c) => {
      const receipt = (await c.query(
        'select work_status,work_version,assignee,device from intake_receipts where id=$1 and store=$2 for update',
        [uuid(id), store.id],
      )).rows[0];
      if (!receipt) throw new NotFoundException('Không tìm thấy phiếu tiếp nhận.');
      if (!taking && (store.role !== 'staff' || receipt.assignee !== user.id))
        throw new ForbiddenException('Chỉ nhân viên phụ trách mới được xử lý phiếu.');
      if (receipt.work_version !== body.version || receipt.work_status !== (taking ? 'unassigned' : 'in_progress'))
        throw new ConflictException('Phiếu đã thay đổi. Hãy kiểm tra trạng thái mới.');
      const next = taking ? 'in_progress' : action === 'return' ? 'unassigned' : 'completed';
      let assignee = action === 'return' ? null : user.id;
      let name = action === 'return' ? null : user.name;
      if (assign) {
        const target = uuid(body.assignee);
        const members = await internal('store', '/stores/' + store.id + '/members', req);
        const member = members.find((m: any) => m.account === target && m.role === 'staff' && m.active);
        if (!member) throw new BadRequestException('Chọn nhân viên đang hoạt động trong cửa hàng.');
        assignee = member.account;
        name = member.name;
      }
      const latest = await operatingMembership(req);
      if (latest.store.id !== store.id || latest.store.role !== store.role || latest.store.status_version !== store.status_version)
        throw new ForbiddenException('Quyền xử lý phiếu đã thay đổi.');
      if (assign || action === 'return') {
        const recipient = assign ? assignee : latest.store.owner_account;
        const code = id.slice(0,8).toUpperCase();
        const title = assign ? 'Phiếu tiếp nhận được giao' : `Phiếu ${code} được trả lại`;
        const message = assign ? `${user.name} giao bạn phiếu ${code} · ${receipt.device}`
          : `${user.name} trả lại phiếu ${receipt.device}. Lý do: ${reason}`;
        await c.query(
          `with notice as (
             insert into store_notification_requests(id,store,sender,recipient,title,message)
             values(gen_random_uuid(),$1,$2,$3,$4,$5) returning *
           ) insert into store_notifications(request_id,store,recipient,sender,sender_name,title,message,receipt,recipient_role)
             select id,store,recipient,sender,$6,title,message,$7,$8 from notice`,
          [store.id,user.id,recipient,title,message,user.name,id,assign ? 'staff' : 'owner'],
        );
      }
      await c.query(
        'update intake_receipts set work_status=$2,assignee=$3,assignee_name=$4,work_version=work_version+1 where id=$1',
        [id,next,assignee,name],
      );
      await c.query(
        `insert into receipt_work_events(receipt,version,action,actor,actor_name,assigned_to,assigned_name,reason)
         values($1,$2,$3,$4,$5,$6,$7,$8)`,
        [id,body.version+1,action,user.id,user.name,assignee,name,reason],
      );
      return {work_status:next,work_version:body.version+1};
    });
  }
  @Get('photos/:id') async photo(@Req() req: Request, @Param('id') id: string) {
    const { store, user } = await membership(req);
    const photo = (
      await db.query(
        `select p.mime,p.original from intake_photos p join inspections i on i.id=p.inspection_id
        where i.id=$1 and i.store=$2 and (i.account=$3 or p.receipt_id is not null)`,
        [uuid(id), store.id, user.id],
      )
    ).rows[0];
    if (!photo) throw new NotFoundException('Không tìm thấy ảnh tiếp nhận.');
    return new StreamableFile(photo.original, { type: photo.mime });
  }

  @Get(':id') async detail(@Req() req: Request, @Param('id') id: string) {
    const { store, user } = await membership(req);
    id = uuid(id);
    const receipt = (
      await db.query(
        `select ${detailColumns} from intake_receipts where id=$1 and store=$2`,
        [id, store.id],
      )
    ).rows[0];
    if (!receipt)
      throw new NotFoundException('Không tìm thấy phiếu tiếp nhận.');
    const photos = (
      await db.query(
        `select i.id,i.surface,i.result from intake_photos p join inspections i on i.id=p.inspection_id
        where p.receipt_id=$1 order by case i.surface when 'front' then 0 else 1 end,i.id`,
        [id],
      )
    ).rows;
    return {
      ...receipt,
      canClaim: store.status === 'active' && store.role === 'staff' &&
        receipt.work_status === 'unassigned',
      canWork: store.status === 'active' && store.role === 'staff' &&
        receipt.assignee === user.id && receipt.work_status === 'in_progress',
      assignmentStore: store.status === 'active' && store.role === 'owner' &&
        receipt.work_status === 'unassigned' ? store.id : null,
      history: (await db.query(
        'select action,actor_name,assigned_name,reason,created from receipt_work_events where receipt=$1 and version<=$2 order by version desc', [id, receipt.work_version],
      )).rows,
      images: photos.map(({ id, surface, result }) => ({
        id,
        surface,
        result: { ...result, surface, deviceInfo: receipt.device },
      })),
    };
  }
}
