-- Run once in the Supabase SQL editor, creates a profile from the app's sign-up metadata

create or replace function public.handle_new_user()
returns trigger
language plpgsql
-- Runs as the function owner because profiles has no insert policy for regular users
security definer
set search_path = ''
as $$
declare
  requested_role text := new.raw_user_meta_data ->> 'role';
begin
  insert into public.profiles (id, username, role)
  values (
    new.id,
    coalesce(
      nullif(trim(new.raw_user_meta_data ->> 'username'), ''),
      split_part(new.email, '@', 1)
    ),
    -- Users added from the dashboard carry no metadata, so they start as students
    case when requested_role in ('student', 'teacher') then requested_role else 'student' end
  );
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- Lets the sign-up form reject a taken username before the account is created.
-- Without it, the unique constraint on profiles.username fails inside the trigger
-- above and the user sees a raw duplicate key error.
create or replace function public.username_taken(name text)
returns boolean
language sql
stable
-- Visitors who are not signed in cannot read profiles, so this runs as the owner
security definer
set search_path = ''
as $$
  select exists (select 1 from public.profiles where username = trim(name));
$$;

grant execute on function public.username_taken(text) to anon, authenticated;
