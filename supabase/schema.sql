-- Esquema SQL para ejecutar en Supabase -> SQL Editor
-- Proyecto: Prototipo 18 Bienal de Artes Mediales ("Ejercicios ferales")

create table if not exists public.captures (
  id bigint generated always as identity primary key,
  captured_at timestamptz not null default now(),
  region text not null check (region in ('santiago', 'chile', 'latam', 'mundo')),
  hashtag text not null,
  raw_text text not null,
  rank int not null,
  tweet_count text,
  source text not null default 'trends24'
);

create index if not exists idx_captures_recent
  on public.captures (captured_at desc, region);

create table if not exists public.daily_pieces (
  id bigint generated always as identity primary key,
  created_at timestamptz not null default now(),
  capture_date date not null default current_date,
  hashtag text not null,
  region text not null,
  score numeric not null,
  concept_slug text not null,
  concept_label text not null,
  svg_filename text not null,
  reasons jsonb not null default '[]'::jsonb,
  context_synopsis text default '',
  context_sources jsonb not null default '[]'::jsonb,
  status text not null default 'pendiente' check (status in ('pendiente', 'imprimiendo', 'impreso', 'vaciado'))
);

create index if not exists idx_daily_pieces_created
  on public.daily_pieces (created_at desc);

-- Lectura publica para que el frontend/visor en Vercel pueda consultar los ultimos datos
alter table public.captures enable row level security;
alter table public.daily_pieces enable row level security;

create policy "Public read captures"
  on public.captures for select
  using (true);

create policy "Public read daily_pieces"
  on public.daily_pieces for select
  using (true);

-- Nota: Las escrituras las realiza el backend Python en Vercel usando SUPABASE_SERVICE_KEY.
