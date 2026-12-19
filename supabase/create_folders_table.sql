-- Run after create_enrollment_policies.sql
-- Course folders

create table if not exists public.folders (
  id bigint generated always as identity primary key,
  course_id bigint not null references public.courses (id) on delete cascade,
  -- Null means under Materials
  parent_id bigint,
  name text not null,
  created_at timestamptz not null default now(),
  -- Keep subfolders in course
  unique (id, course_id),
  foreign key (parent_id, course_id) references public.folders (id, course_id) on delete cascade
);

alter table public.folders drop constraint if exists folders_name_length;
alter table public.folders add constraint folders_name_length
  check (char_length(trim(name)) between 1 and 60);

create index if not exists folders_course_id_idx on public.folders (course_id);
create index if not exists folders_parent_id_idx on public.folders (parent_id, course_id);

alter table public.folders enable row level security;

-- Students read course folders
create or replace function public.enrolled_in_course(course bigint)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1 from public.enrollments
    where course_id = course and student_id = (select auth.uid())
  );
$$;

revoke execute on function public.enrolled_in_course(bigint) from public, anon;
grant execute on function public.enrolled_in_course(bigint) to authenticated;

drop policy if exists "Teachers and enrolled students read folders" on public.folders;
create policy "Teachers and enrolled students read folders"
  on public.folders for select
  to authenticated
  using (
    public.teaches_course(course_id)
    or public.enrolled_in_course(course_id)
  );

-- Teacher adds folders
drop policy if exists "Teachers add folders to their courses" on public.folders;
create policy "Teachers add folders to their courses"
  on public.folders for insert
  to authenticated
  with check (
    public.teaches_course(course_id)
  );

-- Warning, with check blocks moves
drop policy if exists "Teachers rename folders in their courses" on public.folders;
create policy "Teachers rename folders in their courses"
  on public.folders for update
  to authenticated
  using (public.teaches_course(course_id))
  with check (public.teaches_course(course_id));

-- Cascade to subfolders
drop policy if exists "Teachers delete folders in their courses" on public.folders;
create policy "Teachers delete folders in their courses"
  on public.folders for delete
  to authenticated
  using (public.teaches_course(course_id));
