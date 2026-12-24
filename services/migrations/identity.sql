create table if not exists accounts (
 id uuid primary key default gen_random_uuid(), email text unique not null,
 name text not null, password text not null, created timestamptz default now()
);
-- Identity stores verified password-reset grants here.
create table if not exists challenges (
 email text not null, purpose text not null, digest text not null,
 pending jsonb not null, attempts int not null default 0, expires timestamptz not null,
 primary key(email,purpose)
);
create table if not exists sessions (
 digest text primary key, account uuid not null references accounts(id), expires timestamptz not null
);
create index if not exists session_owner on sessions(account);

alter table accounts alter column password drop not null;
alter table accounts add column if not exists password_revision integer not null default 0;
alter table accounts add column if not exists google_subject text;
create unique index if not exists google_identity on accounts(google_subject) where google_subject is not null;

alter table accounts add column if not exists store_otp_verified boolean not null default false;
