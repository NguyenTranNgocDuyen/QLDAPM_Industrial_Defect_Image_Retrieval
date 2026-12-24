create table if not exists knowledge_documents (
 id uuid primary key default gen_random_uuid(),
 store_id uuid not null references stores(id), title text not null,
 category text not null, visibility text not null check(visibility in ('staff','owner_only')),
 current_version_id uuid, created_at timestamptz not null default now(),
 unique(id,store_id)
);
create table if not exists knowledge_document_versions (
 id uuid primary key default gen_random_uuid(), document_id uuid not null,
 store_id uuid not null, source_filename text not null, version_no integer not null,
 base_version_id uuid, created_by uuid not null, publisher_id uuid,
 status text not null check(status in ('draft','indexing','published','failed','archived')),
 sections jsonb not null, warnings jsonb not null,
 created_at timestamptz not null default now(), published_at timestamptz,
 lease_id uuid, lease_until timestamptz, failure_code text,
 unique(document_id,version_no), unique(id,document_id,store_id),
 foreign key(document_id,store_id) references knowledge_documents(id,store_id)
);
create index if not exists knowledge_documents_store on knowledge_documents(store_id);
create index if not exists knowledge_versions_indexing on knowledge_document_versions(created_at) where status='indexing';
create table if not exists knowledge_chunks (
 id uuid primary key default gen_random_uuid(),
 version_id uuid not null references knowledge_document_versions(id) on delete cascade,
 position int not null, section_path text not null, content text not null,
 embedding real[] not null check(array_length(embedding,1)=768),
 embedding_model text not null, unique(version_id,position)
);
create table if not exists repair_price_groups (
 id uuid primary key default gen_random_uuid(), store_id uuid not null references stores(id),
 title text not null, created_at timestamptz not null default now(),
 unique(id,store_id)
);
create index if not exists repair_price_groups_store on repair_price_groups(store_id,created_at desc);
create table if not exists repair_price_imports (
 id uuid primary key default gen_random_uuid(), store_id uuid not null references stores(id),
 source_filename text not null, effective_from date not null, created_by uuid not null,
 status text not null check(status in ('preview','applied')), rows jsonb not null, errors jsonb not null,
 created_at timestamptz not null default now(), applied_at timestamptz, applied_by uuid,
 unique(id,store_id)
);
alter table repair_price_imports add column if not exists group_id uuid;
alter table repair_price_imports add column if not exists removed_at timestamptz;
do $$ begin
 alter table repair_price_imports add constraint repair_price_imports_group_fk
 foreign key(group_id,store_id) references repair_price_groups(id,store_id);
exception when duplicate_object then null;
end $$;
create index if not exists repair_imports_store on repair_price_imports(store_id,created_at desc);
create index if not exists repair_imports_group on repair_price_imports(group_id,created_at desc);
create table if not exists repair_price_items (
 id uuid primary key default gen_random_uuid(), store_id uuid not null references stores(id),
 device text not null, service text not null, grade text not null,
 part_vnd bigint not null check(part_vnd between 0 and 1000000000),
 labor_vnd bigint not null check(labor_vnd between 0 and 1000000000),
 effective_from date not null, effective_to date, import_id uuid not null,
 check(effective_to is null or effective_to > effective_from),
 unique(store_id,device,service,grade,effective_from),
 foreign key(import_id,store_id) references repair_price_imports(id,store_id)
);
create table if not exists repair_price_embeddings (
 store_id uuid not null references stores(id),
 device text not null, service text not null, grade text not null,
 embedding_model text not null,
 embedding real[] not null check(array_length(embedding,1)=768),
 primary key(store_id,device,service,grade,embedding_model)
);
