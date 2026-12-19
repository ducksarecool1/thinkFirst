-- Run after create_profile_on_signup.sql

create table if not exists public.courses (
  id bigint generated always as identity primary key,
  title text not null,
  teacher_id uuid not null references public.profiles (id)
);

-- Add newer columns
alter table public.courses
  add column if not exists description text not null default '',
  add column if not exists created_at timestamptz not null default now();

-- Teacher from token
alter table public.courses alter column teacher_id set default auth.uid();

alter table public.courses drop constraint if exists courses_title_length;
alter table public.courses add constraint courses_title_length
  check (char_length(trim(title)) between 1 and 100);
alter table public.courses drop constraint if exists courses_description_length;
alter table public.courses add constraint courses_description_length
  check (char_length(description) <= 2000);

create index if not exists courses_teacher_id_idx on public.courses (teacher_id);

alter table public.courses enable row level security;

-- Reads use existing policy

-- Teachers only create courses
drop policy if exists "Teachers create their own courses" on public.courses;
create policy "Teachers create their own courses"
  on public.courses for insert
  to authenticated
  with check (
    teacher_id = (select auth.uid())
    and exists (
      select 1 from public.profiles
      where id = (select auth.uid()) and role = 'teacher'
    )
  );
