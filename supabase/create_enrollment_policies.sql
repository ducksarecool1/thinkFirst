-- Run after create_courses_table.sql
-- Teacher enrollment policies

-- List students for teachers
create or replace function public.list_students()
returns table (id uuid, username text)
language sql
stable
security definer
set search_path = ''
as $$
  select p.id, p.username
  from public.profiles p
  where p.role = 'student'
    -- Students get nothing
    and exists (
      select 1 from public.profiles me
      where me.id = (select auth.uid()) and me.role = 'teacher'
    )
  order by p.username;
$$;

revoke execute on function public.list_students() from public, anon;
grant execute on function public.list_students() to authenticated;

-- Role check as definer
create or replace function public.is_student(user_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (select 1 from public.profiles where id = user_id and role = 'student');
$$;

revoke execute on function public.is_student(uuid) from public, anon;
grant execute on function public.is_student(uuid) to authenticated;

-- Warning, never read courses here, recursion
create or replace function public.teaches_course(course bigint)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1 from public.courses where id = course and teacher_id = (select auth.uid())
  );
$$;

revoke execute on function public.teaches_course(bigint) from public, anon;
grant execute on function public.teaches_course(bigint) to authenticated;

-- Read course enrollments
drop policy if exists "Teachers read enrollments in their courses" on public.enrollments;
create policy "Teachers read enrollments in their courses"
  on public.enrollments for select
  to authenticated
  using (
    public.teaches_course(course_id)
  );

-- Teachers enroll into own courses
drop policy if exists "Teachers enroll students in their courses" on public.enrollments;
create policy "Teachers enroll students in their courses"
  on public.enrollments for insert
  to authenticated
  with check (
    public.teaches_course(course_id)
    and public.is_student(student_id)
  );

create index if not exists enrollments_course_id_idx on public.enrollments (course_id);
