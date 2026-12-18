-- Run once in the Supabase SQL editor, after create_courses_table.sql
-- Study plans from the Study screen: a test or project, its roadmap settings, the materials the
-- study engine made for it, and how far the student has got. Private to whoever made it.
-- Safe to run again.

create table if not exists public.study_plans (
  id bigint generated always as identity primary key,
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  -- a plan outlives its course: deleting the course just unlinks it
  course_id bigint references public.courses (id) on delete set null,
  title text not null,
  topic text not null,
  kind text not null default 'test',
  start_date date not null,
  due_date date not null,
  days_per_week int not null default 4,
  minutes int not null default 30,
  pace text not null default 'steady',
  modes text[] not null default array['flashcards', 'test', 'learn'],
  materials jsonb not null default '{}'::jsonb,
  progress jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

alter table public.study_plans drop constraint if exists study_plans_checks;
alter table public.study_plans add constraint study_plans_checks check (
  char_length(trim(title)) between 1 and 100
  and char_length(trim(topic)) between 1 and 500
  and kind in ('test', 'project')
  and pace in ('steady', 'build', 'final')
  and days_per_week between 1 and 7
  and minutes between 10 and 240
  and due_date >= start_date
  and due_date - start_date <= 180
);

create index if not exists study_plans_user_idx on public.study_plans (user_id, due_date);

alter table public.study_plans enable row level security;

drop policy if exists "Users read their own study plans" on public.study_plans;
create policy "Users read their own study plans"
  on public.study_plans for select
  to authenticated
  using (user_id = (select auth.uid()));

-- a plan can only point at a course its owner can see (the courses read policy decides)
drop policy if exists "Users make their own study plans" on public.study_plans;
create policy "Users make their own study plans"
  on public.study_plans for insert
  to authenticated
  with check (
    user_id = (select auth.uid())
    and (course_id is null or exists (select 1 from public.courses c where c.id = course_id))
  );

drop policy if exists "Users update their own study plans" on public.study_plans;
create policy "Users update their own study plans"
  on public.study_plans for update
  to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

drop policy if exists "Users delete their own study plans" on public.study_plans;
create policy "Users delete their own study plans"
  on public.study_plans for delete
  to authenticated
  using (user_id = (select auth.uid()));
