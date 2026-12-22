import { BadRequestException } from '@nestjs/common';
import { db } from './common';

export const taskScope = 'store=$1 and ($2::uuid is null or assignee=$2)';
const midnight =
  "(date_trunc('day', now() at time zone 'Asia/Ho_Chi_Minh') at time zone 'Asia/Ho_Chi_Minh')";
const predicates = {
  today: `due >= ${midnight} and scheduled < ${midnight} + interval '24 hours'`,
  overdue: "due < now() and status not in ('completed','cancelled')",
  pending: "status='pending_review'",
};
export function taskPredicate(group?: string) {
  if (group === undefined) return 'true';
  if (typeof group !== 'string' || !Object.hasOwn(predicates, group))
    throw new BadRequestException('Bộ lọc công việc không hợp lệ.');
  return predicates[group as keyof typeof predicates];
}

export async function taskOverview(params: (string | null)[]) {
  const { rows } = await db.query(
    `select assignee,(array_agg(assignee_name order by updated desc,id))[1] as name,
   count(*)::int as total, count(*) filter(where ${predicates.today})::int as today,
   count(*) filter(where ${predicates.overdue})::int as overdue,count(*) filter(where ${predicates.pending})::int as pending
   from inspection_tasks where ${taskScope} group by assignee order by name,assignee`,
    params,
  );
  const counts = { today: 0, overdue: 0, pending: 0, total: 0 };
  for (const r of rows)
    for (const key of Object.keys(counts) as (keyof typeof counts)[])
      counts[key] += r[key];
  return {
    ...counts,
    employees: rows.map((r) => ({
      id: r.assignee,
      name: r.name,
      total: r.total,
    })),
  };
}
