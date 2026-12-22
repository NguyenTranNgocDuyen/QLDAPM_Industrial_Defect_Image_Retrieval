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
import { db, field, transaction, uuid } from './common';
import { membership, operatingMembership } from './task-access';

const columns = 'id,kind,device,author,reported_issue,conclusion,note,created';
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
    const { store } = await membership(req);
    const page = Number(query.page ?? 0);
    if (!Number.isInteger(page) || page < 0 || page > 100000)
      throw new BadRequestException('Trang không hợp lệ.');
    const search =
      query.search === undefined ? '' : field(query.search, 160, 0);
    const rows = (
      await db.query(
        `select ${columns} from intake_receipts
        where store=$1 and strpos(lower(concat_ws(' ',device,author,id)),lower($2))>0
        order by created desc,id desc limit 31 offset $3`,
        [store.id, search, page * 30],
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
    return {
      items: rows.slice(0, 30),
      next: rows.length > 30 ? page + 1 : null,
      stats,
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
        `insert into intake_receipts(id,store,account,author,kind,device,reported_issue,conclusion,note,customer_name,customer_phone)
         values($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) on conflict(id) do nothing returning ${detailColumns}`,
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
    const { store } = await membership(req);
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
      images: photos.map(({ id, surface, result }) => ({
        id,
        surface,
        result: { ...result, surface, deviceInfo: receipt.device },
      })),
    };
  }
}
