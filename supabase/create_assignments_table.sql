-- Run once in the Supabase SQL editor, after create_folders_table.sql
-- Assignments with due dates, the students' submissions, and the private storage bucket that
-- holds the submitted files (the dropbox). Safe to run again.

create table if not exists public.assignments (
  id bigint generated always as identity primary key,
  course_id bigint not null references public.courses (id) on delete cascade,
  -- Null for an assignment directly under Materials
  folder_id bigint,
  title text not null,
  instructions text not null default '',
  due_at timestamptz not null,
  created_at timestamptz not null default now(),
  -- The folder has to be in the same course. Deleting the folder moves the assignment back
  -- under Materials instead of deleting it (set null on folder_id only, course_id stays)
  foreign key (folder_id, course_id) references public.folders (id, course_id)
    on delete set null (folder_id)
);

alter table public.assignments drop constraint if exists assignments_title_length;
alter table public.assignments add constraint assignments_title_length
  check (char_length(trim(title)) between 1 and 100);
alter table public.assignments drop constraint if exists assignments_instructions_length;
alter table public.assignments add constraint assignments_instructions_length
  check (char_length(instructions) <= 5000);

create index if not exists assignments_course_id_idx on public.assignments (course_id);
create index if not exists assignments_folder_id_idx on public.assignments (folder_id, course_id);
create index if not exists assignments_due_at_idx on public.assignments (due_at);

alter table public.assignments enable row level security;

-- teaches_course and enrolled_in_course come from the enrollment and folders scripts
drop policy if exists "Teachers and enrolled students read assignments" on public.assignments;
create policy "Teachers and enrolled students read assignments"
  on public.assignments for select
  to authenticated
  using (public.teaches_course(course_id) or public.enrolled_in_course(course_id));

drop policy if exists "Teachers add assignments to their courses" on public.assignments;
create policy "Teachers add assignments to their courses"
  on public.assignments for insert
  to authenticated
  with check (public.teaches_course(course_id));

-- Moving an assignment between folders is an update
drop policy if exists "Teachers change assignments in their courses" on public.assignments;
create policy "Teachers change assignments in their courses"
  on public.assignments for update
  to authenticated
  using (public.teaches_course(course_id))
  with check (public.teaches_course(course_id));

drop policy if exists "Teachers delete assignments in their courses" on public.assignments;
create policy "Teachers delete assignments in their courses"
  on public.assignments for delete
  to authenticated
  using (public.teaches_course(course_id));


-- One submission per student per assignment. Submitting again replaces it.
create table if not exists public.submissions (
  id bigint generated always as identity primary key,
  assignment_id bigint not null references public.assignments (id) on delete cascade,
  student_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  -- Path inside the submissions bucket: course id / assignment id / student id / file name
  file_path text not null default '',
  file_name text not null default '',
  comment text not null default '',
  submitted_at timestamptz not null default now(),
  unique (assignment_id, student_id)
);

alter table public.submissions drop constraint if exists submissions_comment_length;
alter table public.submissions add constraint submissions_comment_length
  check (char_length(comment) <= 5000);
alter table public.submissions drop constraint if exists submissions_not_empty;
alter table public.submissions add constraint submissions_not_empty
  check (file_path <> '' or char_length(trim(comment)) > 0);

create index if not exists submissions_assignment_id_idx on public.submissions (assignment_id);

-- The client's clock decides nothing about lateness: the database stamps every save a student
-- makes. A teacher saving a grade is an update too, and must leave the hand-in time alone, or
-- grading after the due date turns on-time work late. assignment_course is defined further
-- down, which is fine: plpgsql looks functions up when the trigger runs
create or replace function public.stamp_submission()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if tg_op = 'UPDATE'
     and public.teaches_course(public.assignment_course(new.assignment_id)) then
    new.submitted_at := old.submitted_at;
  else
    new.submitted_at := now();
  end if;
  return new;
end;
$$;

drop trigger if exists stamp_submission on public.submissions;
create trigger stamp_submission
  before insert or update on public.submissions
  for each row execute function public.stamp_submission();

-- Runs as the owner so the submissions policies can find an assignment's course without
-- depending on the assignments policies
create or replace function public.assignment_course(assignment bigint)
returns bigint
language sql
stable
security definer
set search_path = ''
as $$
  select course_id from public.assignments where id = assignment;
$$;

revoke execute on function public.assignment_course(bigint) from public, anon;
grant execute on function public.assignment_course(bigint) to authenticated;

alter table public.submissions enable row level security;

drop policy if exists "Students read own submissions, teachers read their courses'" on public.submissions;
create policy "Students read own submissions, teachers read their courses'"
  on public.submissions for select
  to authenticated
  using (
    student_id = (select auth.uid())
    or public.teaches_course(public.assignment_course(assignment_id))
  );

drop policy if exists "Enrolled students submit their own work" on public.submissions;
create policy "Enrolled students submit their own work"
  on public.submissions for insert
  to authenticated
  with check (
    student_id = (select auth.uid())
    and public.enrolled_in_course(public.assignment_course(assignment_id))
  );

-- Resubmitting is an upsert, which needs update too
drop policy if exists "Students replace their own submissions" on public.submissions;
create policy "Students replace their own submissions"
  on public.submissions for update
  to authenticated
  using (student_id = (select auth.uid()))
  with check (
    student_id = (select auth.uid())
    and public.enrolled_in_course(public.assignment_course(assignment_id))
  );


-- The dropbox: a private bucket, 25 MB a file
insert into storage.buckets (id, name, public, file_size_limit)
values ('submissions', 'submissions', false, 26214400)
on conflict (id) do update set public = false, file_size_limit = 26214400;

-- First folder of a dropbox object name as a course id. Null instead of a cast error, since
-- Postgres does not promise to check bucket_id before casting another bucket's path
create or replace function public.dropbox_course(object_name text)
returns bigint
language sql
immutable
set search_path = ''
as $$
  select case when split_part(object_name, '/', 1) ~ '^[0-9]{1,18}$'
    then split_part(object_name, '/', 1)::bigint end;
$$;

-- Object names are course id / assignment id / student id / file name, so the policies read
-- the course and the student straight from the path
drop policy if exists "Students upload to their own dropbox folder" on storage.objects;
create policy "Students upload to their own dropbox folder"
  on storage.objects for insert
  to authenticated
  with check (
    bucket_id = 'submissions'
    and (storage.foldername(name))[3] = (select auth.uid())::text
    and public.enrolled_in_course(public.dropbox_course(name))
  );

-- Upserting a file that is already there needs select and update as well
drop policy if exists "Students replace files in their own dropbox folder" on storage.objects;
create policy "Students replace files in their own dropbox folder"
  on storage.objects for update
  to authenticated
  using (
    bucket_id = 'submissions'
    and (storage.foldername(name))[3] = (select auth.uid())::text
  )
  with check (
    bucket_id = 'submissions'
    and (storage.foldername(name))[3] = (select auth.uid())::text
    and public.enrolled_in_course(public.dropbox_course(name))
  );

drop policy if exists "Students read own files, teachers read their courses' files" on storage.objects;
create policy "Students read own files, teachers read their courses' files"
  on storage.objects for select
  to authenticated
  using (
    bucket_id = 'submissions'
    and (
      (storage.foldername(name))[3] = (select auth.uid())::text
      or public.teaches_course(public.dropbox_course(name))
    )
  );
