-- Run once in the Supabase SQL editor, after create_assignments_table.sql
-- Updates a teacher posts to a course, shown in the Updates tab of everyone in it. Safe to run again.

create table if not exists public.posts (
  id bigint generated always as identity primary key,
  course_id bigint not null references public.courses (id) on delete cascade,
  author_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  body text not null,
  created_at timestamptz not null default now()
);

alter table public.posts drop constraint if exists posts_body_length;
alter table public.posts add constraint posts_body_length
  check (char_length(trim(body)) between 1 and 2000);

create index if not exists posts_course_id_idx on public.posts (course_id, created_at desc);

-- Same as submissions: the database's clock, not the client's, dates a post
create or replace function public.stamp_post()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.created_at := now();
  return new;
end;
$$;

drop trigger if exists stamp_post on public.posts;
create trigger stamp_post
  before insert on public.posts
  for each row execute function public.stamp_post();

alter table public.posts enable row level security;

-- teaches_course and enrolled_in_course come from the enrollment and folders scripts
drop policy if exists "Teachers and enrolled students read posts" on public.posts;
create policy "Teachers and enrolled students read posts"
  on public.posts for select
  to authenticated
  using (public.teaches_course(course_id) or public.enrolled_in_course(course_id));

drop policy if exists "Teachers post to their courses" on public.posts;
create policy "Teachers post to their courses"
  on public.posts for insert
  to authenticated
  with check (author_id = (select auth.uid()) and public.teaches_course(course_id));

-- No update policy: a post is deleted and written again rather than edited
drop policy if exists "Teachers delete their own posts" on public.posts;
create policy "Teachers delete their own posts"
  on public.posts for delete
  to authenticated
  using (author_id = (select auth.uid()) and public.teaches_course(course_id));
