-- Profile from sign-up metadata

create or replace function public.handle_new_user()
returns trigger
language plpgsql
-- Definer, no insert policy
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
    -- Default role student
    case when requested_role in ('student', 'teacher') then requested_role else 'student' end
  );
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- Check username before sign-up
create or replace function public.username_taken(name text)
returns boolean
language sql
stable
-- Definer for signed-out visitors
security definer
set search_path = ''
as $$
  select exists (select 1 from public.profiles where username = trim(name));
$$;

grant execute on function public.username_taken(text) to anon, authenticated;
