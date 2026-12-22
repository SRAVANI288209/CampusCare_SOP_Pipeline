-- Run this once in your Supabase Dashboard -> SQL Editor
-- Enables pgvector and creates the rag_vectors table + cosine search RPC used by research/supabase_store.py

create extension if not exists vector;

create table if not exists public.rag_vectors (
  id text primary key,
  collection text not null default 'crisis_sop_evidence',
  execution_id text default '',
  source_id text default '',
  embedding vector(128) not null,
  payload jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);

create index if not exists idx_rag_vectors_collection_exec
  on public.rag_vectors (collection, execution_id);

create index if not exists idx_rag_vectors_embedding_hnsw
  on public.rag_vectors using hnsw (embedding vector_cosine_ops);

-- Enable RLS so public/anon clients cannot read or modify vectors directly.
-- The Python backend uses SUPABASE_SERVICE_ROLE_KEY server-side (bypasses RLS).
alter table public.rag_vectors enable row level security;

create or replace function public.match_rag_vectors(
  query_embedding vector(128),
  match_collection text default 'crisis_sop_evidence',
  match_execution_id text default null,
  match_count int default 4
)
returns table (
  id text,
  score double precision,
  payload jsonb
)
language sql
stable
security invoker
set search_path = public, extensions
as $$
  select
    rv.id,
    1 - (rv.embedding <=> query_embedding) as score,
    rv.payload
  from public.rag_vectors rv
  where rv.collection = match_collection
    and (match_execution_id is null or match_execution_id = '' or rv.execution_id = match_execution_id)
  order by rv.embedding <=> query_embedding
  limit greatest(1, least(match_count, 20));
$$;
