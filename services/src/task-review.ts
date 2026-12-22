import {
  BadRequestException,
  ConflictException,
  NotFoundException,
} from '@nestjs/common';
import { PoolClient } from 'pg';
import { notifyTask } from './notifications';
import { Account, uuid } from './common';

export const usableImage = `(i.result->>'success' is distinct from 'false'
  and nullif(i.result#>>'{displayImage,url}','') is not null
  and ((i.kind='keyboard' and i.result->>'status'='completed')
    or (i.kind='phone' and i.result->>'status' in ('estimated','no_detected_damage','needs_review')
      and coalesce(i.result#>>'{damage,status}','') <> 'processing_error')))`;

// Submissions, selected image references and review decisions are insert-only.
export const submissionHistory = `coalesce((select jsonb_agg(jsonb_build_object(
  'roundId',r.id,'round',r.number,'author',s.author_name,'submitted',s.submitted,
  'conclusion',s.conclusion,'note',s.note,
  'imageIds',(select jsonb_agg(si.inspection_id order by si.inspection_id) from submission_images si where si.round_id=r.id),
  'decision',v.decision,'reason',v.reason,'reviewer',v.reviewer_name,'reviewed',v.reviewed
  ) order by r.number desc)
  from inspection_rounds r join inspection_submissions s on s.round_id=r.id
  left join inspection_reviews v on v.round_id=r.id
  where r.task=t.id and ($3::uuid is null or s.author=$3)), '[]')`;

function note(raw: unknown) {
  if (
    typeof raw !== 'string' ||
    !raw.trim() ||
    raw.trim().length > 2000 ||
    raw.includes('\u0000')
  )
    throw new BadRequestException('Nhập nội dung từ 1 đến 2000 ký tự.');
  return raw.trim();
}

async function submit(
  c: PoolClient,
  task: any,
  round: string,
  user: Account,
  body: any,
) {
  if (!['no_defect', 'defect', 'inconclusive'].includes(body.conclusion))
    throw new BadRequestException('Chọn kết luận ngoại quan.');
  const message = note(body.note);
  const count = task.kind === 'phone' ? 2 : 1;
  if (!Array.isArray(body.imageIds) || body.imageIds.length !== count)
    throw new BadRequestException('Chọn đủ ảnh cho bản nộp.');
  const ids = body.imageIds.map(uuid);
  const { rows } = await c.query(
    `select i.id,i.surface,i.batch from inspections i
    where i.round_id=$1 and i.account=$2 and i.store=$3 and i.kind=$4 and i.id=any($5::uuid[]) and ${usableImage}`,
    [round, user.id, task.store, task.kind, ids],
  );
  if (
    rows.length !== count ||
    (task.kind === 'phone' &&
      (new Set(rows.map((r) => r.batch)).size !== 1 ||
        !['front', 'back'].every((side) =>
          rows.some((r) => r.surface === side),
        )))
  )
    throw new BadRequestException(
      'Chọn ảnh hợp lệ của đợt hiện tại. Hai mặt điện thoại phải cùng phiên chụp.',
    );
  await c.query(
    'insert into inspection_submissions(round_id,author,author_name,conclusion,note) values($1,$2,$3,$4,$5)',
    [round, user.id, user.name, body.conclusion, message],
  );
  await c.query(
    'insert into submission_images(round_id,inspection_id) select $1,unnest($2::uuid[])',
    [round, ids],
  );
}

export async function applyRoundAction(
  c: PoolClient,
  id: string,
  store: string,
  user: Account,
  body: any,
) {
  const isSubmit = body.action === 'submit';
  const task = (
    await c.query(
      `select * from inspection_tasks where id=$1 and store=$2
    and ($3::uuid is null or assignee=$3) for update`,
      [uuid(id), store, isSubmit ? user.id : null],
    )
  ).rows[0];
  if (!task) throw new NotFoundException('Không tìm thấy công việc.');
  const round = (
    await c.query(
      'select id,number from inspection_rounds where task=$1 order by number desc limit 1',
      [id],
    )
  ).rows[0];
  if (
    task.status !== (isSubmit ? 'in_progress' : 'pending_review') ||
    body.version !== task.version ||
    uuid(body.roundId) !== round?.id
  )
    throw new ConflictException(
      'Đợt kiểm tra đã thay đổi. Hãy mở lại công việc.',
    );
  let status: string;
  if (isSubmit) {
    await submit(c, task, round.id, user, body);
    status = 'pending_review';
  } else {
    const rework = body.action === 'rework';
    const reason = rework ? note(body.reason) : null;
    await c.query(
      'insert into inspection_reviews(round_id,reviewer,reviewer_name,decision,reason) values($1,$2,$3,$4,$5)',
      [round.id, user.id, user.name, body.action, reason],
    );
    if (rework)
      await c.query(
        'insert into inspection_rounds(task,number,assignee) values($1,$2,$3)',
        [id, round.number + 1, task.assignee],
      );
    status = rework ? 'rework' : 'completed';
  }
  await c.query(
    'update inspection_tasks set status=$2,version=version+1,updated=now() where id=$1',
    [id, status],
  );
  await c.query(
    'insert into inspection_task_events(task,actor,action,details) values($1,$2,$3,$4)',
    [id, user.id, body.action, { roundId: round.id }],
  );
  await notifyTask(
    c,
    id,
    isSubmit ? null : task.assignee,
    isSubmit ? 'submitted' : body.action === 'approve' ? 'approved' : 'rework',
    task.version + 1,
  );
  return { status };
}
