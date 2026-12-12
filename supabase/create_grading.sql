-- Run once in the Supabase SQL editor, after create_assignments_table.sql
-- Points possible per assignment (default 100) and a grade per submission. Safe to run again.

alter table public.assignments add column if not exists points numeric not null default 100;
alter table public.assignments drop constraint if exists assignments_points_range;
alter table public.assignments add constraint assignments_points_range
  check (points > 0 and points <= 100000);

alter table public.submissions add column if not exists grade numeric;
alter table public.submissions drop constraint if exists submissions_grade_range;
alter table public.submissions add constraint submissions_grade_range check (grade >= 0);

-- Only the course's teacher sets a grade. Students insert and resubmit through the same
-- table, so the trigger discards any grade change that does not come from a teacher
create or replace function public.protect_grade()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if not public.teaches_course(public.assignment_course(new.assignment_id)) then
    if tg_op = 'INSERT' then
      new.grade := null;
    else
      new.grade := old.grade;
    end if;
  end if;
  return new;
end;
$$;

drop trigger if exists protect_grade on public.submissions;
create trigger protect_grade
  before insert or update on public.submissions
  for each row execute function public.protect_grade();

drop policy if exists "Teachers grade submissions in their courses" on public.submissions;
create policy "Teachers grade submissions in their courses"
  on public.submissions for update
  to authenticated
  using (public.teaches_course(public.assignment_course(assignment_id)))
  with check (public.teaches_course(public.assignment_course(assignment_id)));
