create table if not exists inspections (
 id uuid primary key, store uuid not null, account uuid not null, author text not null,
 kind text not null check(kind in ('phone','keyboard')), batch uuid not null,
 surface text, device text, filename text, result jsonb not null, created timestamptz not null default now()
);
create index if not exists store_history on inspections(store,kind,created desc);
create index if not exists staff_history on inspections(store,account,kind,created desc);

create table if not exists inspection_tasks (
 id uuid primary key default gen_random_uuid(),
 store uuid not null, creator uuid not null, assignee uuid not null, assignee_name text not null,
 device text not null, kind text not null check(kind in ('phone','keyboard')),
 scheduled timestamptz not null, due timestamptz not null check(due >= scheduled),
 priority text not null check(priority in ('low','normal','high')),
 status text not null default 'assigned', version integer not null default 1,
 created timestamptz not null default now(), updated timestamptz not null default now()
);
create index if not exists task_store_schedule on inspection_tasks(store,scheduled,id);
create index if not exists task_staff_schedule on inspection_tasks(store,assignee,scheduled,id);
create table if not exists inspection_rounds (
 id uuid primary key default gen_random_uuid(), task uuid not null references inspection_tasks(id),
 number integer not null, assignee uuid not null, created timestamptz not null default now(),
 unique(task,number)
);
create table if not exists inspection_task_events (
 id bigint generated always as identity primary key, task uuid not null references inspection_tasks(id),
 actor uuid not null, action text not null, details jsonb not null, created timestamptz not null default now()
);

alter table inspections add column if not exists round_id uuid references inspection_rounds(id);
create index if not exists inspections_by_round on inspections(round_id,created) where round_id is not null;

create table if not exists inspection_submissions (
 round_id uuid primary key references inspection_rounds(id),
 author uuid not null, author_name text not null, submitted timestamptz not null default now(),
 conclusion text not null check(conclusion in ('no_defect','defect','inconclusive')), note text not null
);
create table if not exists submission_images (
 round_id uuid not null references inspection_submissions(round_id),
 inspection_id uuid not null references inspections(id), primary key(round_id,inspection_id)
);
create table if not exists inspection_reviews (
 round_id uuid primary key references inspection_submissions(round_id),
 reviewer uuid not null, reviewer_name text not null, reviewed timestamptz not null default now(),
 decision text not null check(decision in ('approve','rework')), reason text,
 check(decision <> 'rework' or (reason is not null and length(trim(reason)) > 0))
);

alter table inspection_tasks add column if not exists schedule_revision integer not null default 1;
alter table inspection_tasks add column if not exists reminder_revision integer not null default 1;
create index if not exists active_task_deadlines on inspection_tasks(due,id)
 where status in ('assigned','in_progress','rework');

create table if not exists task_notifications (
 id bigint generated always as identity primary key, task uuid not null references inspection_tasks(id),
 recipient uuid, kind text not null check(kind in ('assigned','rescheduled','due_soon','overdue','submitted','approved','rework')),
 revision integer not null, created timestamptz not null default now(),
 check((recipient is null) = (kind='submitted')), unique(task,kind,revision)
);
create index if not exists notice_recipient on task_notifications(recipient,id desc);
create table if not exists notification_reads (
 notice bigint not null references task_notifications(id), account uuid not null,
 read_at timestamptz not null default now(), primary key(notice,account)
);

create table if not exists intake_receipts (
 id uuid primary key, store uuid not null, account uuid not null, author text not null,
 kind text not null check(kind in ('phone','keyboard')), device text not null,
 reported_issue text not null, conclusion text not null check(conclusion in ('no_defect','defect','inconclusive')),
 note text not null, created timestamptz not null default now()
);
alter table intake_receipts add column if not exists customer_name text;
alter table intake_receipts add column if not exists customer_phone text;
create index if not exists receipts_by_store on intake_receipts(store,created desc,id);

create table if not exists intake_photos (
 inspection_id uuid primary key references inspections(id),
 receipt_id uuid references intake_receipts(id), mime text not null, original bytea not null
);
create index if not exists photos_by_receipt on intake_photos(receipt_id) where receipt_id is not null;

create table if not exists store_notifications (
 id bigint primary key default nextval('task_notifications_id_seq'), request_id uuid not null unique,
 store uuid not null, recipient uuid not null, sender uuid not null, sender_name text not null,
 title text not null, message text not null, created timestamptz not null default now(), read_at timestamptz
);
create index if not exists store_notice_inbox on store_notifications(store,recipient,id desc);

create table if not exists store_notification_requests (
 id uuid primary key, store uuid not null, sender uuid not null,
 recipient uuid, title text not null, message text not null
);
create index if not exists store_notification_requests_sender
 on store_notification_requests(store,sender);
create unique index if not exists store_notice_request_recipient
 on store_notifications(request_id,recipient);
do $$
begin
 if exists (
  select 1 from pg_constraint where conrelid='store_notifications'::regclass
   and conname='store_notifications_request_id_key'
 ) then
  insert into store_notification_requests(id,store,sender,recipient,title,message)
   select request_id,store,sender,recipient,title,message from store_notifications
   on conflict(id) do nothing;
  alter table store_notifications add constraint store_notification_request_fk
   foreign key(request_id) references store_notification_requests(id);
  alter table store_notifications drop constraint store_notifications_request_id_key;
 end if;
end;
$$;

-- Treat rows from before Kafka was introduced as already delivered.
alter table task_notifications add column if not exists delivered boolean not null default true;
alter table store_notifications add column if not exists delivered boolean not null default true;
alter table task_notifications alter column delivered set default false;
alter table store_notifications alter column delivered set default false;

create table if not exists notification_outbox (
 id uuid primary key default gen_random_uuid(),
 task_notice bigint unique references task_notifications(id),
 store_notice bigint unique references store_notifications(id),
 queued_at timestamptz not null default now(),
 published_at timestamptz,
 consumed_at timestamptz,
 check(num_nonnulls(task_notice,store_notice)=1)
);
create index if not exists notification_outbox_unconsumed
 on notification_outbox(queued_at,id) where consumed_at is null;

create or replace function enqueue_notification() returns trigger
language plpgsql as $$
begin
 if TG_TABLE_NAME = 'task_notifications' then
  insert into notification_outbox(task_notice) values(new.id);
 else
  insert into notification_outbox(store_notice) values(new.id);
 end if;
 return new;
end;
$$;
create or replace trigger task_notification_outbox after insert on task_notifications
 for each row when (not new.delivered) execute function enqueue_notification();
create or replace trigger store_notification_outbox after insert on store_notifications
 for each row when (not new.delivered) execute function enqueue_notification();

create table if not exists notification_push_devices (
 installation uuid primary key, registration uuid not null unique default gen_random_uuid(),
 account uuid not null, store uuid not null, role text not null check(role in ('owner','staff')),
 session_digest text not null, fid text not null unique
);
create index if not exists notification_push_device_audience
 on notification_push_devices(store,account,role);

create table if not exists notification_push_jobs (
 event_id uuid not null references notification_outbox(id), registration uuid not null,
 expires_at timestamptz not null, next_attempt_at timestamptz not null default now(),
 attempts integer not null default 0, sent_at timestamptz, finished_at timestamptz,
 primary key(event_id,registration)
);
create index if not exists notification_push_pending
 on notification_push_jobs(next_attempt_at,event_id) where finished_at is null;

alter table intake_receipts
 add column if not exists work_status text not null default 'in_progress' check(work_status in ('in_progress','unassigned','completed')),
 add column if not exists assignee uuid,
 add column if not exists assignee_name text,
 add column if not exists work_version integer not null default 0;
update intake_receipts set assignee=account,assignee_name=author
 where work_status='in_progress' and assignee is null;
create index if not exists receipt_unassigned on intake_receipts(store,created desc,id desc) where work_status='unassigned';
create index if not exists receipt_work_by_staff on intake_receipts(store,assignee,created desc) where work_status='in_progress';
create table if not exists receipt_work_events (
 receipt uuid not null references intake_receipts(id), version integer not null,
 action text not null constraint receipt_work_events_kind_check check(action in ('return','assign','claim','complete')),
 actor uuid not null, actor_name text not null, assigned_to uuid, assigned_name text, reason text,
 created timestamptz not null default now(), primary key(receipt,version)
);

alter table store_notifications
 add column if not exists receipt uuid references intake_receipts(id) on delete set null,
 add column if not exists recipient_role text not null default 'staff' check(recipient_role in ('owner','staff'));

do $$
begin
 if not exists (
   select 1 from pg_constraint
   where conrelid='receipt_work_events'::regclass and conname='receipt_work_events_kind_check'
 ) then
   alter table receipt_work_events drop constraint if exists receipt_work_events_action_check;
   alter table receipt_work_events add constraint receipt_work_events_kind_check
     check(action in ('return','assign','claim','complete'));
 end if;
end;
$$;
