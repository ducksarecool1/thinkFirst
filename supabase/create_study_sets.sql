-- Study sets schema
-- Run after create_assignments_table.sql

-- Helpers

create or replace function public.is_teacher()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1 from public.profiles where id = (select auth.uid()) and role = 'teacher'
  );
$$;

revoke execute on function public.is_teacher() from public, anon;
grant execute on function public.is_teacher() to authenticated;


-- Study sets

create table if not exists public.study_sets (
  id bigint generated always as identity primary key,
  owner_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  title text not null,
  description text not null default '',
  language text not null default '',
  -- Where terms came from
  source_kind text not null default 'manual',
  source_name text not null default '',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.study_sets drop constraint if exists study_sets_checks;
alter table public.study_sets add constraint study_sets_checks check (
  char_length(trim(title)) between 1 and 100
  and char_length(description) <= 2000
  and char_length(language) <= 40
  and source_kind in ('manual', 'notes', 'file', 'topic')
  and char_length(source_name) <= 200
);

create index if not exists study_sets_owner_idx on public.study_sets (owner_id);

-- Publish set to class
create table if not exists public.study_set_courses (
  set_id bigint not null references public.study_sets (id) on delete cascade,
  course_id bigint not null references public.courses (id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (set_id, course_id)
);

create index if not exists study_set_courses_course_idx on public.study_set_courses (course_id);

create table if not exists public.study_items (
  id bigint generated always as identity primary key,
  set_id bigint not null references public.study_sets (id) on delete cascade,
  position int not null default 0,
  term text not null,
  definition text not null,
  -- Accepted typed answers
  answers text[] not null default '{}',
  -- Multiple-choice distractors
  distractors text[] not null default '{}',
  explanation text not null default '',
  topic text not null default '',
  -- Source location
  source_ref text not null default '',
  created_at timestamptz not null default now()
);

alter table public.study_items drop constraint if exists study_items_checks;
alter table public.study_items add constraint study_items_checks check (
  char_length(trim(term)) between 1 and 2000
  and char_length(trim(definition)) between 1 and 4000
  and char_length(explanation) <= 4000
  and char_length(topic) <= 120
  and char_length(source_ref) <= 300
  and cardinality(answers) <= 12
  and cardinality(distractors) <= 8
);

create index if not exists study_items_set_idx on public.study_items (set_id, position);

-- Security definer, avoids policy loops
create or replace function public.owns_study_set(study_set bigint)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1 from public.study_sets where id = study_set and owner_id = (select auth.uid())
  );
$$;

create or replace function public.study_item_set(item bigint)
returns bigint
language sql
stable
security definer
set search_path = ''
as $$
  select set_id from public.study_items where id = item;
$$;


-- Progress, sessions, tests

create table if not exists public.item_progress (
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  item_id bigint not null references public.study_items (id) on delete cascade,
  set_id bigint not null references public.study_sets (id) on delete cascade,
  -- Learn level 0 to 3
  mastery smallint not null default 0,
  starred boolean not null default false,
  -- Spaced repetition
  ease real not null default 2.5,
  interval_days real not null default 0,
  due_at timestamptz,
  reps int not null default 0,
  lapses int not null default 0,
  correct int not null default 0,
  wrong int not null default 0,
  last_seen timestamptz,
  primary key (user_id, item_id)
);

alter table public.item_progress drop constraint if exists item_progress_checks;
alter table public.item_progress add constraint item_progress_checks check (
  mastery between 0 and 3 and ease between 1.3 and 5 and interval_days between 0 and 3650
  and reps >= 0 and lapses >= 0 and correct >= 0 and wrong >= 0
);

create index if not exists item_progress_set_idx on public.item_progress (set_id);
create index if not exists item_progress_due_idx on public.item_progress (user_id, due_at);

create table if not exists public.study_sessions (
  id bigint generated always as identity primary key,
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  set_id bigint not null references public.study_sets (id) on delete cascade,
  mode text not null,
  answered int not null default 0,
  correct int not null default 0,
  started_at timestamptz not null default now(),
  ended_at timestamptz not null default now()
);

alter table public.study_sessions drop constraint if exists study_sessions_checks;
alter table public.study_sessions add constraint study_sessions_checks check (
  mode in ('flashcards', 'learn', 'test') and answered >= 0 and correct between 0 and answered
);

create index if not exists study_sessions_user_idx on public.study_sessions (user_id, started_at);
create index if not exists study_sessions_set_idx on public.study_sessions (set_id);

create table if not exists public.practice_tests (
  id bigint generated always as identity primary key,
  set_id bigint not null references public.study_sets (id) on delete cascade,
  owner_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  title text not null default '',
  settings jsonb not null default '{}'::jsonb,
  questions jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists practice_tests_set_idx on public.practice_tests (set_id);

create table if not exists public.test_attempts (
  id bigint generated always as identity primary key,
  test_id bigint not null references public.practice_tests (id) on delete cascade,
  set_id bigint not null references public.study_sets (id) on delete cascade,
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  answers jsonb not null default '[]'::jsonb,
  correct int not null default 0,
  total int not null default 0,
  score numeric not null default 0,
  weak_topics jsonb not null default '[]'::jsonb,
  started_at timestamptz not null default now(),
  finished_at timestamptz not null default now()
);

alter table public.test_attempts drop constraint if exists test_attempts_checks;
alter table public.test_attempts add constraint test_attempts_checks check (
  total >= 0 and correct between 0 and total and score between 0 and 100
);

create index if not exists test_attempts_set_idx on public.test_attempts (set_id, user_id);


-- Assignments

create table if not exists public.study_assignments (
  id bigint generated always as identity primary key,
  set_id bigint not null references public.study_sets (id) on delete cascade,
  course_id bigint not null references public.courses (id) on delete cascade,
  teacher_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  title text not null,
  instructions text not null default '',
  due_at timestamptz not null,
  -- Null means whole class
  student_ids uuid[],
  -- Required modes
  modes text[] not null default array['learn'],
  min_score numeric not null default 80,
  created_at timestamptz not null default now()
);

alter table public.study_assignments drop constraint if exists study_assignments_checks;
alter table public.study_assignments add constraint study_assignments_checks check (
  char_length(trim(title)) between 1 and 100
  and char_length(instructions) <= 2000
  and cardinality(modes) between 1 and 3
  and modes <@ array['flashcards', 'learn', 'test']
  and min_score between 0 and 100
);

create index if not exists study_assignments_course_idx on public.study_assignments (course_id);
create index if not exists study_assignments_set_idx on public.study_assignments (set_id);

-- Set access, must follow study_assignments
create or replace function public.can_read_study_set(study_set bigint)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select
    public.owns_study_set(study_set)
    or exists (
      select 1 from public.study_set_courses sc
      where sc.set_id = study_set and public.enrolled_in_course(sc.course_id)
    )
    or exists (
      select 1 from public.study_assignments a
      where a.set_id = study_set
        and public.enrolled_in_course(a.course_id)
        and (a.student_ids is null or (select auth.uid()) = any (a.student_ids))
    );
$$;

-- Submissions, written only by sync
create table if not exists public.study_assignment_submissions (
  assignment_id bigint not null references public.study_assignments (id) on delete cascade,
  student_id uuid not null references auth.users (id) on delete cascade,
  status text not null default 'not_started',
  reviewed int not null default 0,
  mastered int not null default 0,
  total int not null default 0,
  best_score numeric,
  completed_at timestamptz,
  updated_at timestamptz not null default now(),
  primary key (assignment_id, student_id),
  check (status in ('not_started', 'in_progress', 'complete'))
);

create or replace function public.study_assignment_course(assignment bigint)
returns bigint
language sql
stable
security definer
set search_path = ''
as $$
  select course_id from public.study_assignments where id = assignment;
$$;

create or replace function public.sync_study_assignment(assignment bigint)
returns public.study_assignment_submissions
language plpgsql
security definer
set search_path = ''
as $$
declare
  me uuid := (select auth.uid());
  a public.study_assignments;
  item_total int;
  reviewed_count int;
  mastered_count int;
  best numeric;
  done boolean;
  result public.study_assignment_submissions;
begin
  select * into a from public.study_assignments where id = assignment;
  if a.id is null
     or not public.enrolled_in_course(a.course_id)
     or (a.student_ids is not null and not me = any (a.student_ids)) then
    raise exception 'This study assignment is not assigned to you.' using errcode = '42501';
  end if;

  select count(*) into item_total from public.study_items where set_id = a.set_id;
  select
    count(*) filter (where p.reps > 0 or p.correct + p.wrong > 0),
    count(*) filter (where p.mastery >= 3)
  into reviewed_count, mastered_count
  from public.item_progress p
  where p.user_id = me and p.set_id = a.set_id;
  -- Ignore earlier tests
  select max(score) into best from public.test_attempts t
  where t.user_id = me and t.set_id = a.set_id and t.finished_at >= a.created_at;

  done := item_total > 0
    and (not 'flashcards' = any (a.modes) or reviewed_count >= item_total)
    and (not 'learn' = any (a.modes) or mastered_count >= item_total)
    and (not 'test' = any (a.modes) or coalesce(best, -1) >= a.min_score);

  insert into public.study_assignment_submissions as s
    (assignment_id, student_id, status, reviewed, mastered, total, best_score, completed_at,
     updated_at)
  values (
    a.id, me,
    case when done then 'complete'
         when reviewed_count > 0 or mastered_count > 0 or best is not null then 'in_progress'
         else 'not_started' end,
    reviewed_count, mastered_count, item_total, best,
    case when done then now() end, now()
  )
  on conflict (assignment_id, student_id) do update set
    status = excluded.status,
    reviewed = excluded.reviewed,
    mastered = excluded.mastered,
    total = excluded.total,
    best_score = excluded.best_score,
    -- Keep first completion time
    completed_at = case when excluded.status = 'complete'
                        then coalesce(s.completed_at, excluded.completed_at) end,
    updated_at = now()
  returning * into result;
  return result;
end;
$$;


-- Usage and rate limits

create table if not exists public.study_usage (
  id bigint generated always as identity primary key,
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  kind text not null,
  ok boolean,
  model text not null default '',
  created_at timestamptz not null default now()
);

create index if not exists study_usage_user_idx on public.study_usage (user_id, kind, created_at);

-- Claim generation or rate-limit
create or replace function public.claim_study_generation(kind text)
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
declare
  me uuid := (select auth.uid());
  heavy boolean := kind in ('flashcards', 'learn', 'test');
  hourly int;
  daily int;
  used_hour int;
  used_day int;
  new_id bigint;
begin
  if me is null then
    raise exception 'Log in first.' using errcode = '42501';
  end if;
  if kind not in ('flashcards', 'learn', 'test', 'grade', 'explain') then
    raise exception 'Unknown kind of request.' using errcode = '22023';
  end if;
  if heavy then
    hourly := case when public.is_teacher() then 40 else 15 end;
    daily := case when public.is_teacher() then 200 else 60 end;
  else
    hourly := 300;
    daily := 2000;
  end if;
  select
    count(*) filter (where u.created_at > now() - interval '1 hour'),
    count(*)
  into used_hour, used_day
  from public.study_usage u
  where u.user_id = me
    and (u.kind in ('flashcards', 'learn', 'test')) = heavy
    and u.created_at > now() - interval '1 day';
  if used_hour >= hourly or used_day >= daily then
    raise exception 'study_rate_limited' using errcode = 'P0001';
  end if;
  insert into public.study_usage (user_id, kind) values (me, kind) returning id into new_id;
  return new_id;
end;
$$;

create or replace function public.finish_study_generation(usage_id bigint, succeeded boolean, used_model text)
returns void
language sql
security definer
set search_path = ''
as $$
  update public.study_usage
  set ok = succeeded, model = left(coalesce(used_model, ''), 200)
  where id = usage_id and user_id = (select auth.uid());
$$;

do $$
declare
  fn text;
begin
  foreach fn in array array[
    'public.owns_study_set(bigint)', 'public.can_read_study_set(bigint)',
    'public.study_item_set(bigint)', 'public.study_assignment_course(bigint)',
    'public.sync_study_assignment(bigint)', 'public.claim_study_generation(text)',
    'public.finish_study_generation(bigint, boolean, text)'
  ] loop
    execute format('revoke execute on function %s from public, anon', fn);
    execute format('grant execute on function %s to authenticated', fn);
  end loop;
end;
$$;


-- Row-level security

alter table public.study_sets enable row level security;
alter table public.study_set_courses enable row level security;
alter table public.study_items enable row level security;
alter table public.item_progress enable row level security;
alter table public.study_sessions enable row level security;
alter table public.practice_tests enable row level security;
alter table public.test_attempts enable row level security;
alter table public.study_assignments enable row level security;
alter table public.study_assignment_submissions enable row level security;
alter table public.study_usage enable row level security;

-- study_sets, owner and students
drop policy if exists "Owners and their students read study sets" on public.study_sets;
create policy "Owners and their students read study sets"
  on public.study_sets for select to authenticated
  using (public.can_read_study_set(id));

drop policy if exists "Users make their own study sets" on public.study_sets;
create policy "Users make their own study sets"
  on public.study_sets for insert to authenticated
  with check (owner_id = (select auth.uid()));

drop policy if exists "Owners change their study sets" on public.study_sets;
create policy "Owners change their study sets"
  on public.study_sets for update to authenticated
  using (owner_id = (select auth.uid()))
  with check (owner_id = (select auth.uid()));

drop policy if exists "Owners delete their study sets" on public.study_sets;
create policy "Owners delete their study sets"
  on public.study_sets for delete to authenticated
  using (owner_id = (select auth.uid()));

-- study_set_courses, owning teacher only
drop policy if exists "Teachers and their students read publishing" on public.study_set_courses;
create policy "Teachers and their students read publishing"
  on public.study_set_courses for select to authenticated
  using (public.owns_study_set(set_id) or public.enrolled_in_course(course_id));

drop policy if exists "Teachers publish their sets to their classes" on public.study_set_courses;
create policy "Teachers publish their sets to their classes"
  on public.study_set_courses for insert to authenticated
  with check (public.owns_study_set(set_id) and public.teaches_course(course_id));

drop policy if exists "Teachers unpublish their sets" on public.study_set_courses;
create policy "Teachers unpublish their sets"
  on public.study_set_courses for delete to authenticated
  using (public.owns_study_set(set_id));

-- study_items, owner writes
drop policy if exists "Readers of a set read its items" on public.study_items;
create policy "Readers of a set read its items"
  on public.study_items for select to authenticated
  using (public.can_read_study_set(set_id));

drop policy if exists "Owners add items" on public.study_items;
create policy "Owners add items"
  on public.study_items for insert to authenticated
  with check (public.owns_study_set(set_id));

drop policy if exists "Owners change items" on public.study_items;
create policy "Owners change items"
  on public.study_items for update to authenticated
  using (public.owns_study_set(set_id))
  with check (public.owns_study_set(set_id));

drop policy if exists "Owners delete items" on public.study_items;
create policy "Owners delete items"
  on public.study_items for delete to authenticated
  using (public.owns_study_set(set_id));

-- item_progress, own and owner
drop policy if exists "Users and set owners read progress" on public.item_progress;
create policy "Users and set owners read progress"
  on public.item_progress for select to authenticated
  using (user_id = (select auth.uid()) or public.owns_study_set(set_id));

drop policy if exists "Users save their own progress" on public.item_progress;
create policy "Users save their own progress"
  on public.item_progress for insert to authenticated
  with check (
    user_id = (select auth.uid())
    and public.study_item_set(item_id) = set_id
    and public.can_read_study_set(set_id)
  );

drop policy if exists "Users update their own progress" on public.item_progress;
create policy "Users update their own progress"
  on public.item_progress for update to authenticated
  using (user_id = (select auth.uid()))
  with check (
    user_id = (select auth.uid())
    and public.study_item_set(item_id) = set_id
    and public.can_read_study_set(set_id)
  );

drop policy if exists "Users reset their own progress" on public.item_progress;
create policy "Users reset their own progress"
  on public.item_progress for delete to authenticated
  using (user_id = (select auth.uid()));

-- study_sessions
drop policy if exists "Users and set owners read sessions" on public.study_sessions;
create policy "Users and set owners read sessions"
  on public.study_sessions for select to authenticated
  using (user_id = (select auth.uid()) or public.owns_study_set(set_id));

drop policy if exists "Users log their own sessions" on public.study_sessions;
create policy "Users log their own sessions"
  on public.study_sessions for insert to authenticated
  with check (user_id = (select auth.uid()) and public.can_read_study_set(set_id));

-- practice_tests, maker and owner
drop policy if exists "Makers and set owners read tests" on public.practice_tests;
create policy "Makers and set owners read tests"
  on public.practice_tests for select to authenticated
  using (owner_id = (select auth.uid()) or public.owns_study_set(set_id));

drop policy if exists "Readers of a set make tests from it" on public.practice_tests;
create policy "Readers of a set make tests from it"
  on public.practice_tests for insert to authenticated
  with check (owner_id = (select auth.uid()) and public.can_read_study_set(set_id));

drop policy if exists "Makers delete their tests" on public.practice_tests;
create policy "Makers delete their tests"
  on public.practice_tests for delete to authenticated
  using (owner_id = (select auth.uid()));

-- test_attempts, own and owner
drop policy if exists "Users and set owners read attempts" on public.test_attempts;
create policy "Users and set owners read attempts"
  on public.test_attempts for select to authenticated
  using (user_id = (select auth.uid()) or public.owns_study_set(set_id));

drop policy if exists "Users save their own attempts" on public.test_attempts;
create policy "Users save their own attempts"
  on public.test_attempts for insert to authenticated
  with check (
    user_id = (select auth.uid())
    and public.can_read_study_set(set_id)
    and exists (
      select 1 from public.practice_tests t
      where t.id = test_id and t.set_id = test_attempts.set_id
        and (t.owner_id = (select auth.uid()) or public.owns_study_set(t.set_id))
    )
  );

-- study_assignments, teacher and students
drop policy if exists "Teachers and assigned students read study assignments" on public.study_assignments;
create policy "Teachers and assigned students read study assignments"
  on public.study_assignments for select to authenticated
  using (
    public.teaches_course(course_id)
    or (
      public.enrolled_in_course(course_id)
      and (student_ids is null or (select auth.uid()) = any (student_ids))
    )
  );

drop policy if exists "Teachers assign their sets to their classes" on public.study_assignments;
create policy "Teachers assign their sets to their classes"
  on public.study_assignments for insert to authenticated
  with check (
    teacher_id = (select auth.uid())
    and public.teaches_course(course_id)
    and public.owns_study_set(set_id)
  );

drop policy if exists "Teachers change their study assignments" on public.study_assignments;
create policy "Teachers change their study assignments"
  on public.study_assignments for update to authenticated
  using (public.teaches_course(course_id))
  with check (public.teaches_course(course_id) and public.owns_study_set(set_id));

drop policy if exists "Teachers delete their study assignments" on public.study_assignments;
create policy "Teachers delete their study assignments"
  on public.study_assignments for delete to authenticated
  using (public.teaches_course(course_id));

-- Submissions are read only
drop policy if exists "Students and teachers read study submissions" on public.study_assignment_submissions;
create policy "Students and teachers read study submissions"
  on public.study_assignment_submissions for select to authenticated
  using (
    student_id = (select auth.uid())
    or public.teaches_course(public.study_assignment_course(assignment_id))
  );

-- Usage, read own only
drop policy if exists "Users read their own study usage" on public.study_usage;
create policy "Users read their own study usage"
  on public.study_usage for select to authenticated
  using (user_id = (select auth.uid()));
