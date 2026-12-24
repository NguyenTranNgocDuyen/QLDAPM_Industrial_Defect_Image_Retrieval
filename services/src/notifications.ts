import {
  BadRequestException,
  Body,
  ConflictException,
  Controller,
  Get,
  NotFoundException,
  Param,
  Patch,
  Post,
  Query,
  Req,
} from '@nestjs/common';
import { Request } from 'express';
import { PoolClient } from 'pg';
import { db, field, internal, transaction, uuid } from './common';
import { membership, operatingMembership } from './task-access';

export async function notifyTask(
  c: PoolClient,
  task: string,
  recipient: string | null,
  kind: 'assigned' | 'rescheduled' | 'submitted' | 'approved' | 'rework',
  revision: number,
) {
  await c.query(
    'insert into task_notifications(task,recipient,kind,revision) values($1,$2,$3,$4) on conflict(task,kind,revision) do nothing',
    [task, recipient, kind, revision],
  );
}

const actionable = "('assigned','in_progress','rework')";
const threshold = "case when t.due <= now() then 'overdue' else 'due_soon' end";

// Each scan locks the task before creating its reminder. Edits use the same lock.
export async function scanReminders(client: Pick<PoolClient, 'query'> = db) {
  return (
    await client.query(`with candidates as (
    select t.id,t.assignee,t.reminder_revision,${threshold} as kind
    from inspection_tasks t where t.status in ${actionable} and t.due <= now()+interval '30 minutes'
    and not exists(select 1 from task_notifications n where n.task=t.id and n.kind=${threshold}
       and n.revision=t.reminder_revision)
    order by t.due,t.id limit 256 for update of t skip locked
  ) insert into task_notifications(task,recipient,kind,revision)
    select id,assignee,kind,reminder_revision from candidates
    on conflict(task,kind,revision) do nothing`)
  ).rowCount;
}

export function startReminders() {
  async function tick() {
    try {
      while ((await scanReminders()) === 256) {
        /* drain the next batch */
      }
    } catch {
      console.error('Task reminder scan failed; retrying on next tick');
    } finally {
      setTimeout(tick, 30000).unref();
    }
  }
  void tick();
}

export const taskAudience = (store: string, account: string, role: string) =>
  `n.delivered and t.store=${store} and (
  (n.recipient=${account} and t.assignee=${account} and ${role}='staff') or
  (n.kind='submitted' and ${role}='owner' and t.status='pending_review' and t.version=n.revision)
) and case
 when n.kind in ('assigned','rescheduled') then n.revision=t.schedule_revision
 when n.kind in ('due_soon','overdue') then n.revision=t.reminder_revision and t.status in ${actionable}
   and ((n.kind='overdue' and t.due<=now()) or (n.kind='due_soon' and t.due>now()))
 else true end`;
const visible = taskAudience('$1', '$2', '$3');
const source = 'task_notifications n join inspection_tasks t on t.id=n.task';
// Assignment notices become visible with the receipt update. Kafka still queues Android push.
const storeInboxReady = "(s.delivered or (s.receipt is not null and s.recipient_role='staff'))";
const storeVisible = `${storeInboxReady} and s.store=$1 and s.recipient=$2
  and (s.receipt is null or s.recipient_role=$3)`;

function noticeId(raw: unknown) {
  if (
    typeof raw !== 'string' ||
    !/^[1-9][0-9]{0,18}$/.test(raw) ||
    BigInt(raw) > 9223372036854775807n
  )
    throw new BadRequestException('Mã thông báo không hợp lệ.');
  return raw;
}

@Controller('notifications')
export class Notifications {
  @Post() async send(@Req() req: Request, @Body() body: any) {
    const { store, user } = await operatingMembership(req, true);
    const recipient = body?.recipient === 'all' ? null : uuid(body?.recipient);
    const requestId = uuid(body?.id);
    const title = field(body?.title, 120);
    const message = field(body?.message, 1000);
    const request = [requestId, store.id, user.id, recipient, title, message];
    return transaction(async (client) => {
      const created = await client.query(
        `insert into store_notification_requests(id,store,sender,recipient,title,message)
         values($1,$2,$3,$4,$5,$6) on conflict(id) do nothing`,
        request,
      );
      if (created.rowCount) {
        const members: { account: string; active: boolean; role: string }[] =
          await internal('store', '/stores/' + store.id + '/members', req);
        const recipients = members
          .filter(
            (m) =>
              m.active &&
              m.role === 'staff' &&
              (recipient === null || m.account === recipient),
          )
          .map((m) => m.account);
        if (!recipients.length)
          throw new BadRequestException(
            recipient === null
              ? 'Cửa hàng chưa có nhân viên đang hoạt động.'
              : 'Chọn nhân viên đang hoạt động trong cửa hàng.',
          );
        await client.query(
          `insert into store_notifications(request_id,store,recipient,sender,sender_name,title,message)
           select $1,$2,staff,$3,$4,$5,$6 from unnest($7::uuid[]) as staff`,
          [requestId, store.id, user.id, user.name, title, message, recipients],
        );
      } else {
        const existing = await client.query(
          `select 1 from store_notification_requests where id=$1 and store=$2 and sender=$3
           and recipient is not distinct from $4 and title=$5 and message=$6`,
          request,
        );
        if (!existing.rowCount)
          throw new ConflictException('Mã gửi thông báo đã được sử dụng.');
      }
      const {
        rows: [result],
      } = await client.query(
        `select min(id) id,count(*)::int as "recipientCount" from store_notifications where request_id=$1`,
        [requestId],
      );
      return recipient === null
        ? { recipientCount: result.recipientCount }
        : { id: result.id };
    });
  }

  @Get('sent') async sent(
    @Req() req: Request,
    @Query('before') before?: string,
  ) {
    const { store, user } = await membership(req, true);
    const { rows } = await db.query(
      `select delivery.id,r.title,r.message,r.recipient,delivery.created,
              delivery.recipient_count,delivery.delivered_count
       from store_notification_requests r
       cross join lateral (
         select min(id) id,min(created) created,count(*)::int recipient_count,
                count(*) filter (where ${storeInboxReady})::int delivered_count
         from store_notifications s where request_id=r.id
       ) delivery
       where r.store=$1 and r.sender=$2 and delivery.id is not null
         and ($3::bigint is null or delivery.id<$3)
       order by delivery.id desc limit 41`,
      [store.id, user.id, before === undefined ? null : noticeId(before)],
    );
    const page = rows.slice(0, 40);
    const names = new Map<string, string>();
    if (page.some((item) => item.recipient !== null)) {
      const members: { account: string; name: string }[] = await internal(
        'store',
        '/stores/' + store.id + '/members',
        req,
      );
      for (const member of members) names.set(member.account, member.name);
    }
    return {
      items: page.map((item) => ({
        ...item,
        recipient_name: names.get(item.recipient) ?? null,
      })),
      next: rows.length > 40 ? page[39].id : null,
    };
  }

  @Get() async inbox(
    @Req() req: Request,
    @Query('before') before?: string,
    @Query('summary') summary?: string,
  ) {
    const { store, user } = await membership(req);
    const params = [store.id, user.id, store.role];
    if (summary === '1')
      return (
        await db.query(
          `select (
            (select count(*) from ${source} where ${visible}
             and not exists(select 1 from notification_reads r where r.notice=n.id and r.account=$2))
            + (select count(*) from store_notifications s where ${storeVisible} and s.read_at is null)
          )::int as unread`,
          params,
        )
      ).rows[0];
    const rows = (
      await db.query(
        `select * from (
          select n.id,n.task,n.kind,n.created,t.device,t.scheduled,t.due,r.read_at,
            null::text title,null::text message,null::text sender_name,null::uuid receipt
          from ${source} left join notification_reads r on r.notice=n.id and r.account=$2
          where ${visible} and ($4::bigint is null or n.id<$4)
          union all
          select s.id,null,'store_message',s.created,null,null,null,s.read_at,s.title,s.message,s.sender_name,s.receipt
          from store_notifications s where ${storeVisible} and ($4::bigint is null or s.id<$4)
        ) inbox order by id desc limit 41`,
        [...params, before === undefined ? null : noticeId(before)],
      )
    ).rows;
    return {
      items: rows.slice(0, 40),
      next: rows.length > 40 ? rows[39].id : null,
    };
  }
  @Patch(':id') async read(@Req() req: Request, @Param('id') id: string) {
    const { store, user } = await membership(req);
    const found = await db.query(
      `with allowed as (select n.id from ${source} where ${visible} and n.id=$4),
      marked as (insert into notification_reads(notice,account) select id,$2::uuid from allowed on conflict do nothing),
      store_read as (update store_notifications s set read_at=coalesce(s.read_at,now())
        where ${storeVisible} and s.id=$4 returning s.id,s.receipt)
      select id,null::uuid receipt from allowed union all select id,receipt from store_read`,
      [store.id, user.id, store.role, noticeId(id)],
    );
    if (!found.rowCount)
      throw new NotFoundException('Thông báo không còn khả dụng.');
    const receipt = found.rows[0].receipt;
    return receipt ? { ok: true, receipt } : { ok: true };
  }
}
