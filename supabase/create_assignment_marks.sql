-- Run after create_grading.sql
-- Teacher marks for work, such as missing

create table if not exists public.assignment_marks (
  assignment_id bigint not null references public.assignments (id) on delete cascade,
  student_id uuid not null references auth.users (id) on delete cascade,
  mark text not null check (mark in ('missing', 'late', 'excused')),
  updated_at timestamptz not null default now(),
  primary key (assignment_id, student_id)
);

create index if not exists assignment_marks_student on public.assignment_marks (student_id);

alter table public.assignment_marks enable row level security;

drop policy if exists "Teachers and the student read marks" on public.assignment_marks;
create policy "Teachers and the student read marks"
  on public.assignment_marks for select
  to authenticated
  using (
    student_id = (select auth.uid())
    or public.teaches_course(public.assignment_course(assignment_id))
  );

drop policy if exists "Teachers add marks" on public.assignment_marks;
create policy "Teachers add marks"
  on public.assignment_marks for insert
  to authenticated
  with check (public.teaches_course(public.assignment_course(assignment_id)));

drop policy if exists "Teachers change marks" on public.assignment_marks;
create policy "Teachers change marks"
  on public.assignment_marks for update
  to authenticated
  using (public.teaches_course(public.assignment_course(assignment_id)))
  with check (public.teaches_course(public.assignment_course(assignment_id)));

drop policy if exists "Teachers remove marks" on public.assignment_marks;
create policy "Teachers remove marks"
  on public.assignment_marks for delete
  to authenticated
  using (public.teaches_course(public.assignment_course(assignment_id)));
