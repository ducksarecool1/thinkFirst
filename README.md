# ThinkFirst

Reference for running ThinkFirst and locating its system components, data, and features. Update this file whenever major components, views, widgets, data stores, or features are added, moved, or removed.

## Run and test

Create a `.env` file in the repo root with your Supabase project settings (it is gitignored):

```
SUPABASE_URL=https://<project>.supabase.co
SUPABASE_ANON_KEY=sb_publishable_...
```

Environment variables with the same names override the file.

```powershell
python -m pip install -r requirements.txt
python main.py
python -m unittest
```

## Core system components

| Component | Location | Responsibility |
| :--- | :--- | :--- |
| Entry point | `main.py` | Instantiates `Application` and starts the main loop. |
| Package metadata | `app/__init__.py` | Holds `__version__`. |
| Configuration and theme tokens | `app/config.py` | Supabase settings (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, read from the environment or `.env` by `read_env_file`), window dimensions (`APP_NAME`, `WINDOW_SIZE`, `MIN_SIZE`, which CustomTkinter multiplies by the display scale), paths (`BASE_DIR`, `ASSETS_DIR`), fonts (`FONT_TITLE`, `FONT_BODY`, `FONT_SMALL`, sized in pixels as CustomTkinter expects), padding, and color palette (`COLOR_*`). |
| Main window and router | `app/application.py` | `Application(ctk.CTk)` owns the menu bar, central view container, status bar, view registry (`self.views`), session state (`current_user`, `session`), navigation (`show_view`, `set_status`, `log_out`, `show_about`, `on_close`), and `run_in_background(work, on_done)`, which runs network calls on a worker thread and hands the result back on the Tk thread. Uses CustomTkinter's light appearance mode, which also handles Windows display scaling. `destroy` cancels pending `after` callbacks so CustomTkinter's delayed title bar update does not error on a fast close. |
| Top menu bar | `app/menu.py` | `MenuBar(tk.Menu)` wires File -> Exit and Help -> About to methods on `Application`. |
| Status bar widget | `app/widgets/status_bar.py` | `StatusBar(ctk.CTkFrame)` displays status messages at the bottom of the window via `set(text)`. Re-exported in `app/widgets/__init__.py`. |
| Shared widget styles | `app/widgets/ui.py` | Factory functions that give every view the same look: `title_label`, `body_label`, `primary_button`, `secondary_button`, `entry`, and `separator`. Also `is_disabled` and `set_enabled`, which replace ttk's `instate` and `state` for CustomTkinter buttons. |
| Course data | `app/courses.py` | `Course` dataclass (`title`, `description`, `image_path`) and the `COURSES` list the student dashboard shows. This is placeholder data until the Supabase `courses` table exists. |
| Supabase client | `app/services/supabase_client.py` | Module functions for every Supabase call, built on stdlib `urllib`: `sign_in` (email and password, returns the session), `sign_up` (creates an account and sends `username` and `role` as user metadata), `verify_signup_code` (trades the emailed confirmation code for a session), `resend_signup_code`, `fetch_profile` (username and role), `fetch_courses` (not called yet, see `courses` below). All go through `_request`, which raises `SupabaseError` (with HTTP `status` and auth `code`) for HTTP errors, network failures, and missing config. Re-exported in `app/services/__init__.py`. |

## Views and UI features

The UI is built with [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter). All screens inherit from `BaseView(ctk.CTkFrame)` in `app/views/base_view.py`, build widgets in `build()`, and refresh state in `on_show()`. Views are exported in `app/views/__init__.py` and instantiated once at startup by `Application._register_views(...)`, then raised on demand with `app.show_view("<ClassName>")`.

| View | Location | Current behavior |
| :--- | :--- | :--- |
| Login (`HomeView`) | `app/views/home_view.py` | Default startup screen. Student and Teacher buttons toggle the login role and update the label above the form (`Sign in as student` / `Sign in as teacher`). Login signs in with email and password through Supabase in the background, loads the user's profile, rejects accounts whose role does not match the selected button, then sets `app.session` and `app.current_user` (the profile username) and navigates to `DashboardView` or `TeacherDashboardView`. An account that has not confirmed its email is sent to `VerifyEmailView`. The Create account button opens `SignUpView`. |
| Create account (`SignUpView`) | `app/views/signup_view.py` | Student/Teacher radio buttons plus username, email, password, and confirm fields. Checks the form locally (`_form_problem`), then calls `sign_up` in the background. If Supabase returns a session, it loads the profile the trigger created and opens the matching dashboard. If the project requires email confirmation, it opens `VerifyEmailView` for that email. |
| Confirm email (`VerifyEmailView`) | `app/views/verify_email_view.py` | Opened with `open_for(email, note)` from sign-up or from a login blocked by `email_not_confirmed`. The user types the code from the confirmation email, and the view verifies it, loads the profile, and opens the dashboard for the profile's role. Send a new code calls `resend_signup_code`. Wrong or expired codes and the email rate limit get their own messages. |
| Student dashboard (`DashboardView`) | `app/views/dashboard_view_student.py` | Shows the signed-in user and the courses from `app/courses.py` as a 3-column grid of card buttons (`_render_courses`). Clicking a card passes the `Course` to `CourseView.set_course` and opens that view (`_on_open_course`). |
| Teacher dashboard (`TeacherDashboardView`) | `app/views/dashboard_view_teacher.py` | Minimal shell with heading, signed-in label, and logout button. Reached by selecting Teacher and signing in on `HomeView`. |
| Course page (`CourseView`) | `app/views/course_view.py` | Shows one course's title, description, and image. `set_course(course)` fills it. The image loads through Pillow from `Course.image_path`, and courses without one get a gray placeholder. Back returns to `DashboardView`. |

### Adding a view

1. Create `app/views/my_view.py` subclassing `BaseView` and implement `build()`.
2. Export it from `app/views/__init__.py`.
3. Pass it to `self._register_views(...)` in `app/application.py`.
4. Switch to it with `app.show_view("MyView")`.

## Data and state

Accounts and data live in Supabase. Supabase Auth holds emails and passwords. Each table in the `public` schema uses row-level security so a user only reads their own rows:

- `profiles`: `id` (the `auth.users` id), `username`, and `role` (`student` or `teacher`). Rows are created by the `on_auth_user_created` trigger in `supabase/create_profile_on_signup.sql`, which copies `username` and `role` from the sign-up metadata. A missing or unknown role becomes `student`. There is no insert or update policy, so users cannot change their role after sign-up. Run that file once in the Supabase SQL editor.
- Confirmation email: `supabase/confirm_signup_email.html` is the "Confirm signup" template. It shows the code (`{{ .Token }}`) instead of a link, because the app has no web page to land on. Paste it into Authentication > Emails > Confirm signup in the Supabase dashboard.
- `courses`: planned, not created yet. `fetch_courses` expects `id`, `title`, and `teacher_id`, with students seeing courses they are enrolled in and teachers seeing courses they own. Once it exists, add `description` to the select in `fetch_courses` and have the dashboard build `Course` objects from it instead of reading `app/courses.py`.
- `enrollments`: planned, with `student_id` and `course_id`.

In the app, `Application.session` holds the Supabase session (`access_token`, `user.id`) and `Application.current_user` holds the profile username. Both are cleared by `log_out`.
- Static assets: `assets/` directory, resolved through `config.ASSETS_DIR` (currently empty except `.gitkeep`).
- Unit tests: `tests/test_app.py` (covers login, role checks, sign-up, email confirmation codes, opening a course and going back, logout, the background task helper, the Supabase request functions, and `.env` parsing; Supabase calls are replaced with fakes so tests never use the network), run with `python -m unittest`.
- Agent rules: `AGENTS.md` holds always-on engineering, UI, style, and workflow rules for AI agents. `CLAUDE.md` imports it with `@AGENTS.md` so Claude Code uses the same rules.
- Agent skill: `.agents/skills/human-code-comments/SKILL.md` provides the on-demand comment audit and 24-pattern prose humanizer workflow. `.claude/skills/human-code-comments/SKILL.md` is a thin Claude Code wrapper that points to it.
- Gemini consult skill: `.claude/skills/ask-gemini/SKILL.md` lets Claude Code ask Gemini for read-only second opinions through the Antigravity CLI (`agy -p --mode plan`): diff reviews with structured findings (`findings.schema.json`), root cause hunts, and design critiques, with per-task model choices. Starting a message with `gemini:` hands the task straight to Gemini, which edits files itself while Claude only relays its reply. Starting with `claude:` keeps Gemini out of the task entirely. It requires a one-time interactive `agy` sign-in.
