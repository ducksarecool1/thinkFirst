-- Run once in the Supabase SQL editor, after create_courses_table.sql
-- Lets a teacher add students to their own courses. Safe to run again.

-- Teachers cannot read other people's profiles, so the student list comes from this function.
-- It returns every student for now; later it can narrow the list (for example to a school).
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
    -- students get nothing back
    and exists (
      select 1 from public.profiles me
      where me.id = (select auth.uid()) and me.role = 'teacher'
    )
  order by p.username;
$$;

revoke execute on function public.list_students() from public, anon;
grant execute on function public.list_students() to authenticated;

-- The insert policy below runs as the teacher, who cannot read the student's profile row,
-- so the role check goes through this function instead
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

-- DO NOT read courses directly from an enrollments policy. The courses read policy looks at
-- enrollments, so it recurses. This function reads courses without row-level security instead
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

-- Lets the course page show which students are already in the course
drop policy if exists "Teachers read enrollments in their courses" on public.enrollments;
create policy "Teachers read enrollments in their courses"
  on public.enrollments for select
  to authenticated
  using (
    public.teaches_course(course_id)
  );

-- A teacher may add a student account to a course they own, and nothing else
drop policy if exists "Teachers enroll students in their courses" on public.enrollments;
create policy "Teachers enroll students in their courses"
  on public.enrollments for insert
  to authenticated
  with check (
    public.teaches_course(course_id)
    and public.is_student(student_id)
  );

create index if not exists enrollments_course_id_idx on public.enrollments (course_id);
