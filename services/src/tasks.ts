import {
  BadRequestException,
  Body,
  ConflictException,
  Controller,
  ForbiddenException,
  Get,
  NotFoundException,
  Param,
  Patch,
  Post,
  Req,
  Query,
} from '@nestjs/common';
import {
  applyRoundAction,
  submissionHistory,
  usableImage,
} from './task-review';
import { Request } from 'express';
import { db, field, historyOffset, historyPageSize, internal, transaction, uuid } from './common';

import { taskScope, taskPredicate } from './task-overview';
import { membership, operatingMembership } from './task-access';
import { notifyTask } from './notifications';

function timestamp(raw: unknown) {
  if (
    typeof raw !== 'string' ||
    !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z$/.test(raw)
  )
    throw new BadRequestException('Ngày giờ không hợp lệ.');
  const date = new Date(raw);
  if (
    !Number.isFinite(date.getTime()) ||
    date.toISOString().slice(0, 19) !== raw.slice(0, 19)
  )
    throw new BadRequestException('Ngày giờ không hợp lệ.');
  return date;
}

async function assignment(req: Request, storeId: string, body: any) {
  const id = uuid(body.assignee);
  const scheduled = timestamp(body.scheduled),
    due = timestamp(body.due);
  if (due < scheduled || !['normal', 'low', 'high'].includes(body.priority))
    throw new BadRequestException('Kiểm tra thời hạn và mức ưu tiên.');
  const members = await internal(
    'store',
    '/stores/' + storeId + '/members',
    req,
  );
  const member = members.find(
    (m: any) => m.account === id && m.active && m.role === 'staff',
  );
  if (!member)
    throw new BadRequestException(
      'Chỉ được giao cho nhân viên đang hoạt động trong cửa hàng.',
    );
  return { id, name: member.name, scheduled, due, priority: body.priority };
}

@Controller('tasks')
export class Tasks {
  @Get() async list(
    @Req() req: Request,
    @Query('week') week?: string,
    @Query('group') group?: string,
    @Query('assignee') assignee?: string,
    @Query('page') page?: string,
  ) {
    const { store, user } = await membership(req);
    let start: Date | null = null;
    if (week !== undefined) {
      if (typeof week !== 'string' || !/^\d{4}-\d\d-\d\d$/.test(week))
        throw new BadRequestException('Tuần không hợp lệ.');
      const monday = timestamp(week + 'T00:00:00Z');
      if (monday.getUTCDay() !== 1)
        throw new BadRequestException('Tuần bắt đầu từ thứ Hai.');
      start = new Date(monday.getTime() - 7 * 3600000);
    }
    const offset = historyOffset(page);
    return (
      await db.query(
        `select * from inspection_tasks where ${taskScope} and (${taskPredicate(group)}) and ($4::uuid is null or assignee=$4)
          and ($3::timestamptz is null or (due >= $3 and scheduled < $3::timestamptz + interval '168 hours'))
          order by scheduled,id limit $5 offset $6`,
        [
          store.id,
          store.role === 'owner' ? null : user.id,
          start,
          assignee === undefined ? null : uuid(assignee),
          offset === null ? null : historyPageSize,
          offset ?? 0,
        ],
      )
    ).rows;
  }
  @Get(':id') async detail(@Req() req: Request, @Param('id') id: string) {
    const { store, user } = await membership(req);
    const task = (
      await db.query(
        `select t.*,
          (select id from inspection_rounds where task=t.id order by number desc limit 1) as "roundId",
          coalesce((select jsonb_agg(jsonb_build_object(
            'id',i.id,'roundId',r.id,'usable',${usableImage},'round',r.number,'sessionId',i.batch,'surface',i.surface,'created',i.created,
            'author',i.author,'image',i.result#>>'{displayImage,url}','status',i.result->>'status',
            'hasDefect',i.result->'hasDefect','needsReview',coalesce(i.result#>'{severity,needs_review}',i.result#>'{summary,needsReview}')) order by r.number desc,i.created desc,i.id)
            from inspection_rounds r join inspections i on i.round_id=r.id
            where r.task=t.id and i.store=t.store and ($3::uuid is null or i.account=$3)), '[]') as results, ${submissionHistory} as submissions
          from inspection_tasks t where t.id=$1 and t.store=$2 and ($3::uuid is null or t.assignee=$3)`,
        [uuid(id), store.id, store.role === 'owner' ? null : user.id],
      )
    ).rows[0];
    if (!task) throw new NotFoundException('Không tìm thấy công việc.');
    return task;
  }
  @Post(':id/actions') async act(
    @Req() req: Request,
    @Param('id') id: string,
    @Body() body: any,
  ) {
    const action = body?.action;
    if (!['submit', 'approve', 'rework'].includes(action))
      throw new BadRequestException('Thao tác không hợp lệ.');
    const { user, store } = await operatingMembership(req, action !== 'submit');
    if (action === 'submit' && store.role !== 'staff')
      throw new ForbiddenException();
    return transaction(async (c) => {
      const result = await applyRoundAction(c, id, store.id, user, body);
      // Re-check membership before commit if a concurrent action held the task lock.
      const latest = await operatingMembership(req, action !== 'submit');
      if (
        latest.user.id !== user.id ||
        latest.store.id !== store.id ||
        latest.store.role !== store.role ||
        latest.store.status_version !== store.status_version
      )
        throw new ForbiddenException();
      return result;
    });
  }
  @Post(':id/start') async start(
    @Req() req: Request,
    @Param('id') id: string,
    @Body() body: any,
  ) {
    const { store, user } = await operatingMembership(req);
    if (store.role !== 'staff') throw new ForbiddenException();
    const round = uuid(body?.roundId);
    return transaction(async (c) => {
      const task = (
        await c.query(
          'select status from inspection_tasks where id=$1 and store=$2 and assignee=$3 for update',
          [uuid(id), store.id, user.id],
        )
      ).rows[0];
      if (!task)
        throw new NotFoundException(
          'Công việc đã được giao lại hoặc không còn khả dụng.',
        );
      const current = (
        await c.query(
          'select id from inspection_rounds where task=$1 order by number desc limit 1',
          [id],
        )
      ).rows[0];
      if (
        current?.id !== round ||
        !['assigned', 'rework', 'in_progress'].includes(task.status)
      )
        throw new ConflictException(
          'Hãy mở lại công việc để kiểm tra đợt hiện tại.',
        );
      if (task.status !== 'in_progress') {
        await c.query(
          "update inspection_tasks set status='in_progress',version=version+1,updated=now() where id=$1",
          [id],
        );
        await c.query(
          "insert into inspection_task_events(task,actor,action,details) values($1,$2,'start',jsonb_build_object('roundId',$3::uuid))",
          [id, user.id, round],
        );
      }
      return { roundId: round };
    });
  }
  @Post() async create(@Req() req: Request, @Body() body: any) {
    const { store, user } = await operatingMembership(req, true);
    const device = field(body?.device, 160);
    if (!['phone', 'keyboard'].includes(body.kind))
      throw new BadRequestException('Loại thiết bị không hợp lệ.');
    const a = await assignment(req, store.id, body);
    return transaction(async (c) => {
      const task = (
        await c.query(
          'insert into inspection_tasks(store,creator,assignee,assignee_name,device,kind,scheduled,due,priority) values($1,$2,$3,$4,$5,$6,$7,$8,$9) returning *',
          [
            store.id,
            user.id,
            a.id,
            a.name,
            device,
            body.kind,
            a.scheduled,
            a.due,
            a.priority,
          ],
        )
      ).rows[0];
      await c.query(
        'insert into inspection_rounds(task,number,assignee) values($1,1,$2)',
        [task.id, a.id],
      );
      await c.query(
        "insert into inspection_task_events(task,actor,action,details) values($1,$2,'create',$3)",
        [task.id, user.id, a],
      );
      await notifyTask(c, task.id, a.id, 'assigned', task.schedule_revision);
      return task;
    });
  }
  @Patch(':id') async edit(
    @Req() req: Request,
    @Param('id') id: string,
    @Body() body: any,
  ) {
    const { store, user } = await operatingMembership(req, true);
    uuid(id);
    if (!Number.isInteger(body?.version))
      throw new BadRequestException('Thiếu phiên bản công việc.');
    const a = await assignment(req, store.id, body);
    return transaction(async (c) => {
      const previous = (
        await c.query(
          'select * from inspection_tasks where store=$1 and id=$2 for update',
          [store.id, id],
        )
      ).rows[0];
      if (!previous) throw new NotFoundException('Không tìm thấy công việc.');
      if (
        previous.version !== body.version ||
        !['assigned', 'rework', 'in_progress'].includes(previous.status)
      )
        throw new ConflictException(
          'Công việc đã thay đổi. Hãy mở lại công việc.',
        );
      const changed = previous.assignee !== a.id;
      const dueChanged = previous.due.getTime() !== a.due.getTime();
      const scheduleChanged =
        changed ||
        dueChanged ||
        previous.scheduled.getTime() !== a.scheduled.getTime();
      if (changed)
        await c.query(
          'insert into inspection_rounds(task,number,assignee) select $1,coalesce(max(number),0)+1,$2 from inspection_rounds where task=$1',
          [id, a.id],
        );
      const task = (
        await c.query(
          'update inspection_tasks set assignee=$2,assignee_name=$3,scheduled=$4,due=$5,priority=$6,status=$7,schedule_revision=schedule_revision+$8,reminder_revision=reminder_revision+$9,version=version+1,updated=now() where id=$1 returning *',
          [
            id,
            a.id,
            a.name,
            a.scheduled,
            a.due,
            a.priority,
            changed ? 'assigned' : previous.status,
            Number(scheduleChanged),
            Number(changed || dueChanged),
          ],
        )
      ).rows[0];
      if (scheduleChanged)
        await notifyTask(
          c,
          id,
          a.id,
          changed ? 'assigned' : 'rescheduled',
          task.schedule_revision,
        );
      await c.query(
        'insert into inspection_task_events(task,actor,action,details) values($1,$2,$3,$4)',
        [id, user.id, changed ? 'reassign' : 'edit', a],
      );
      return task;
    });
  }
}
