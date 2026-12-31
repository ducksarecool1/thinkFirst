-- Run after create_study_plans_table.sql and create_enrollment_policies.sql
-- Study plans a teacher shares with a class

create table if not exists public.class_plans (
  id bigint generated always as identity primary key,
  course_id bigint not null references public.courses (id) on delete cascade,
  title text not null check (char_length(trim(title)) between 1 and 100),
  topic text not null check (char_length(trim(topic)) between 1 and 500),
  kind text not null default 'test' check (kind in ('test', 'project')),
  start_date date not null,
  due_date date not null,
  days_per_week int not null default 4 check (days_per_week between 1 and 7),
  minutes int not null default 30 check (minutes between 10 and 240),
  pace text not null default 'steady' check (pace in ('steady', 'build', 'final')),
  modes text[] not null default array['flashcards', 'test', 'learn'],
  materials jsonb not null default '{}'::jsonb,
  shared_at timestamptz,
  created_at timestamptz not null default now(),
  check (due_date >= start_date and due_date - start_date <= 180)
);

create index if not exists class_plans_course_idx on public.class_plans (course_id, due_date);

alter table public.class_plans enable row level security;
revoke all on public.class_plans from anon;
grant select, insert, update, delete on public.class_plans to authenticated;

-- Students only see their own copy
drop policy if exists "Teachers manage plans for their courses" on public.class_plans;
create policy "Teachers manage plans for their courses"
  on public.class_plans for all
  to authenticated
  using (public.teaches_course(course_id))
  with check (public.teaches_course(course_id));

-- Student copies go with the class plan
alter table public.study_plans
  add column if not exists class_plan_id bigint references public.class_plans (id) on delete cascade;
create index if not exists study_plans_class_plan_idx on public.study_plans (class_plan_id);
create unique index if not exists study_plans_one_copy_idx
  on public.study_plans (user_id, class_plan_id);

-- Copy to the class on share
create or replace function public.copy_class_plan()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.study_plans (user_id, course_id, class_plan_id, title, topic, kind,
    start_date, due_date, days_per_week, minutes, pace, modes, materials)
  select e.student_id, new.course_id, new.id, new.title, new.topic, new.kind,
    new.start_date, new.due_date, new.days_per_week, new.minutes, new.pace, new.modes,
    new.materials
  from public.enrollments e
  where e.course_id = new.course_id
  on conflict (user_id, class_plan_id) do nothing;
  return null;
end;
$$;

drop trigger if exists copy_class_plan_on_insert on public.class_plans;
create trigger copy_class_plan_on_insert
  after insert on public.class_plans
  for each row when (new.shared_at is not null)
  execute function public.copy_class_plan();

drop trigger if exists copy_class_plan_on_share on public.class_plans;
create trigger copy_class_plan_on_share
  after update of shared_at on public.class_plans
  for each row when (new.shared_at is not null and old.shared_at is null)
  execute function public.copy_class_plan();

-- Late joiners get plans still ahead
create or replace function public.copy_plans_to_new_student()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.study_plans (user_id, course_id, class_plan_id, title, topic, kind,
    start_date, due_date, days_per_week, minutes, pace, modes, materials)
  select new.student_id, c.course_id, c.id, c.title, c.topic, c.kind,
    c.start_date, c.due_date, c.days_per_week, c.minutes, c.pace, c.modes, c.materials
  from public.class_plans c
  where c.course_id = new.course_id and c.shared_at is not null
    and c.due_date >= current_date
  on conflict (user_id, class_plan_id) do nothing;
  return null;
end;
$$;

drop trigger if exists copy_plans_to_new_student on public.enrollments;
create trigger copy_plans_to_new_student
  after insert on public.enrollments
  for each row execute function public.copy_plans_to_new_student();

revoke execute on function public.copy_class_plan() from public, anon, authenticated;
revoke execute on function public.copy_plans_to_new_student() from public, anon, authenticated;

-- Finished levels only, for the course's teacher
create or replace function public.class_plan_progress(plan bigint)
returns table (student_id uuid, username text, done jsonb)
language sql
stable
security definer
set search_path = ''
as $$
  select e.student_id, p.username, coalesce(s.progress -> 'done', '[]'::jsonb)
  from public.class_plans c
  join public.enrollments e on e.course_id = c.course_id
  join public.profiles p on p.id = e.student_id
  left join public.study_plans s on s.class_plan_id = c.id and s.user_id = e.student_id
  where c.id = plan and public.teaches_course(c.course_id)
  order by p.username;
$$;

revoke execute on function public.class_plan_progress(bigint) from public, anon;
grant execute on function public.class_plan_progress(bigint) to authenticated;
