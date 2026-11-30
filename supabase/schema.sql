-- Journal Digest: database schema for Supabase (Postgres).
-- Run once in the Supabase SQL editor (Dashboard > SQL Editor > New query > paste > Run).
-- Safe to re-run: every statement is idempotent.

create extension if not exists pgcrypto;

-- One row per subscriber, created automatically on first sign-in.
create table if not exists public.profiles (
  user_id      uuid primary key references auth.users(id) on delete cascade,
  digest_email text,                         -- where the digest goes; defaults to the login email
  active       boolean not null default true, -- false = paused / unsubscribed
  unsubscribe_token uuid not null default gen_random_uuid(),
  created_at   timestamptz not null default now(),
  last_sent_at timestamptz
);

-- What each subscriber follows: journals (OpenAlex sources) or authors.
create table if not exists public.follows (
  id           bigint generated always as identity primary key,
  user_id      uuid not null references auth.users(id) on delete cascade,
  kind         text not null check (kind in ('source', 'author')),
  openalex_id  text not null check (openalex_id ~ '^[SA][0-9]+$'),
  display_name text not null,
  detail       text,                -- ISSN or publisher for journals, institution for authors
  initialized_at timestamptz,       -- null until the first weekly run after the follow was added
  created_at   timestamptz not null default now(),
  unique (user_id, kind, openalex_id)
);
create index if not exists follows_user_idx on public.follows(user_id);

-- Works already emailed (or deliberately skipped) per subscriber, so nothing is sent twice.
create table if not exists public.sent (
  user_id  uuid not null references auth.users(id) on delete cascade,
  work_id  text not null,           -- OpenAlex work id, e.g. W7222382350
  sent_at  timestamptz not null default now(),
  primary key (user_id, work_id)
);

-- Row-level security: each person sees and edits only their own rows.
alter table public.profiles enable row level security;
alter table public.follows  enable row level security;
alter table public.sent     enable row level security;  -- no policies: only the weekly job (service key) touches it

drop policy if exists "own profile read"   on public.profiles;
drop policy if exists "own profile insert" on public.profiles;
drop policy if exists "own profile update" on public.profiles;
create policy "own profile read"   on public.profiles for select using (auth.uid() = user_id);
create policy "own profile insert" on public.profiles for insert with check (auth.uid() = user_id);
create policy "own profile update" on public.profiles for update using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "own follows all" on public.follows;
create policy "own follows all" on public.follows for all
  using (auth.uid() = user_id) with check (auth.uid() = user_id);

-- From the browser, users may change only these columns (not tokens or send history).
-- Column grants only bite once the table-wide UPDATE grant Supabase adds by default is removed.
revoke update on public.profiles from authenticated, anon;
grant  update (digest_email, active) on public.profiles to authenticated;
revoke update on public.follows from authenticated, anon;
grant  update (display_name, detail) on public.follows to authenticated;

-- Create a profile automatically when someone signs in for the first time.
create or replace function public.handle_new_user()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (user_id, digest_email) values (new.id, new.email)
  on conflict (user_id) do nothing;
  return new;
end $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_new_user();

-- One-click unsubscribe from the email footer, no login needed.
create or replace function public.unsubscribe(token uuid)
returns boolean language plpgsql security definer set search_path = public as $$
declare n int;
begin
  update public.profiles set active = false where unsubscribe_token = token;
  get diagnostics n = row_count;
  return n > 0;
end $$;
revoke all on function public.unsubscribe(uuid) from public;
grant execute on function public.unsubscribe(uuid) to anon, authenticated;
