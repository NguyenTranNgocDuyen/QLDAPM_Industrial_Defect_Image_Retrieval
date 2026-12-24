create table if not exists stores (
 id uuid primary key default gen_random_uuid(), name text not null,
 contact text not null default '', created timestamptz not null default now()
);
alter table stores add column if not exists status text not null default 'active'
 check (status in ('active', 'suspended'));
alter table stores add column if not exists status_version integer not null default 0;
create table if not exists members (
 store uuid references stores(id) not null, account uuid not null, email text not null, name text not null,
 role text not null check(role in ('owner','staff')), active boolean not null default true,
 primary key(store,account), check(active or role='staff')
);
create unique index if not exists one_store on members(account) where active;
create unique index if not exists one_owner on members(store) where role='owner';
create table if not exists audit (
 id bigint generated always as identity primary key, store uuid not null references stores(id),
 actor uuid not null, email text not null, action text not null, target text not null,
 created timestamptz not null default now()
);
create index if not exists audit_store_id on audit(store,id desc);
alter table audit add column if not exists reason text;

create table if not exists store_applications (
 id uuid primary key default gen_random_uuid(), account uuid not null,
 applicant_name text not null, email text not null, name text not null, contact text not null,
 status text not null default 'pending' check(status in ('pending','approved','rejected')),
 created timestamptz not null default now(), reviewed timestamptz, reviewer uuid, reason text,
 store uuid references stores(id), mail_due timestamptz, mail_sent timestamptz, mail_attempts integer not null default 0
);
create unique index if not exists one_pending_application on store_applications(account) where status='pending';
create index if not exists application_history on store_applications(account,created desc);
create index if not exists application_delivery on store_applications(mail_due) where mail_due is not null;
