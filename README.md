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

### Live reload

Run `python dev.py` (or pick **Run ThinkFirst (live reload)** in the VS Code Run and Debug panel) instead of `main.py` while working on the UI. The workspace turns on VS Code auto-save (`.vscode/settings.json`), so edits reach the open window a moment after you stop typing, with no save needed. Edits to views, widgets, `config.py`, `courses.py`, services, or images in `assets/` are swapped into the open window: the views are rebuilt from the new code on the same screen with the same login and open course (text typed into fields is cleared). An edit that does not run yet, such as a half-typed line, leaves the window as it was and shows the error in the status bar and terminal until it is fixed. Edits to `main.py`, `.env`, `app/__init__.py`, `app/application.py`, `app/menu.py`, or `app/dev_reload.py` build the window shell, so they restart the window instead, and it reopens where it was. Closing the window or pressing Ctrl+C stops it.

Dev runs (`dev.py` and both VS Code launch configs) set `THINKFIRST_DEBUG_LOGIN=1`, which lets the login screen accept `testteach` / `testteach` as a teacher without contacting Supabase. Its session is marked offline and has no real token, so the dashboard shows no courses and creating a course is refused with a message instead of calling Supabase. A plain `python main.py` run ignores this login.

## Core system components

| Component | Location | Responsibility |
| :--- | :--- | :--- |
| Entry point | `main.py` | Instantiates `Application`, calls `dev_reload.install`, and starts the main loop. |
| Live reload runner | `dev.py` | Development launcher. Runs `main.py` in a child process with `THINKFIRST_DEV_STATE` pointing at a temp state file, restarts it when it exits with `RELOAD_EXIT_CODE`, stops when the window is closed normally, and after a crash waits for the next file change. Deletes the state file (which holds the Supabase session) when it stops. |
| Live reload hook | `app/dev_reload.py` | Does nothing unless `THINKFIRST_DEV_STATE` is set. Otherwise restores the saved state (`restore`) and polls `watched_files()` every `POLL_MS`. On a change it calls `hot_reload`, which reloads every `app.*` module in dependency order (`reload_order`, read from each file's imports), switches the window to the reloaded `Application` class, rebuilds the views and status bar, and restores the screen. A failed reload keeps the old views and shows the error in the status bar. A change to a file in `RESTART_FILES` instead writes `snapshot(app)` (view, user, session, open course and the dashboard it came from, geometry) and exits with `RELOAD_EXIT_CODE`. Restoring a signed-in view without a session falls back to `HomeView`. |
| Package metadata | `app/__init__.py` | Holds `__version__`. |
| Configuration and theme tokens | `app/config.py` | Supabase settings (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, read from the environment or `.env` by `read_env_file`), window dimensions (`APP_NAME`, `WINDOW_SIZE`, `MIN_SIZE`, which CustomTkinter multiplies by the display scale), paths (`BASE_DIR`, `ASSETS_DIR`), fonts (handwritten `FONT_HANDWRITTEN` for `FONT_LOGO`, `FONT_TITLE`, and `FONT_HEADING`, serif `FONT_SERIF` for `FONT_BODY` and `FONT_SMALL`, sized in pixels as CustomTkinter expects), padding, and color palette (`COLOR_*`). |
| Main window and router | `app/application.py` | `Application(ctk.CTk)` owns the menu bar, the blue handwritten ThinkFirst logo (`self.logo`) shown above every view, central view container, status bar, view registry (`self.views`), session state (`current_user`, `session`), navigation (`show_view`, `set_status`, `log_out`, `show_about`, `on_close`), and `run_in_background(work, on_done)`, which runs network calls on a worker thread and hands the result back on the Tk thread. Uses CustomTkinter's light appearance mode, which also handles Windows display scaling. `destroy` cancels pending `after` callbacks so CustomTkinter's delayed title bar update does not error on a fast close. |
| Top menu bar | `app/menu.py` | `MenuBar(tk.Menu)` wires File -> Exit and Help -> About to methods on `Application`. |
| Status bar widget | `app/widgets/status_bar.py` | `StatusBar(ctk.CTkFrame)` displays status messages at the bottom of the window via `set(text)`. Re-exported in `app/widgets/__init__.py`. |
| Shared widget styles | `app/widgets/ui.py` | Factory functions that give every view the same look: `title_label`, `body_label`, `primary_button`, `secondary_button`, `entry`, and `separator`. `fill_course_grid(frame, courses, on_open)` draws the 3-column course card grid both dashboards use. Also `is_disabled` and `set_enabled`, which replace ttk's `instate` and `state` for CustomTkinter buttons. |
| Course data | `app/courses.py` | `Course` dataclass (`title`, `description`, `image_path`, `id`, `folders`) with `Course.from_row` for Supabase rows and `add_folder(name, parent)` for nested `Folder`s, plus the length limits `MAX_TITLE_LENGTH` and `MAX_DESCRIPTION_LENGTH` (matching the table's checks) and `MAX_FOLDER_NAME_LENGTH`. Folders live in memory only and are not saved to Supabase yet. |
| Supabase client | `app/services/supabase_client.py` | Module functions for every Supabase call, built on stdlib `urllib`: `sign_in` (email and password, returns the session), `sign_up` (creates an account and sends `username` and `role` as user metadata), `verify_signup_code` (trades the emailed confirmation code for a session), `resend_signup_code`, `fetch_profile` (username and role), `fetch_courses` (the signed-in user's courses with `id`, `title`, `description`), `create_course` (inserts a course and returns the new row), `fetch_students` (every student account, through the `list_students` database function), `fetch_enrolled_student_ids` (who is in a course), `enroll_student` (adds a student to a course). All go through `_request`, which raises `SupabaseError` (with HTTP `status` and the auth `error_code` or Postgres `code`) for HTTP errors, network failures, and missing config. Re-exported in `app/services/__init__.py`. |

## Views and UI features

The UI is built with [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter). All screens inherit from `BaseView(ctk.CTkFrame)` in `app/views/base_view.py`, build widgets in `build()`, and refresh state in `on_show()`. Views are exported in `app/views/__init__.py` and instantiated once at startup by `Application._register_views(...)`, then raised on demand with `app.show_view("<ClassName>")`.

| View | Location | Current behavior |
| :--- | :--- | :--- |
| Login (`HomeView`) | `app/views/home_view.py` | Default startup screen. Student and Teacher buttons toggle the login role and update the label above the form (`Sign in as student` / `Sign in as teacher`). Login signs in with email and password through Supabase in the background, loads the user's profile, rejects accounts whose role does not match the selected button, then sets `app.session` and `app.current_user` (the profile username) and navigates to `DashboardView` or `TeacherDashboardView`. An account that has not confirmed its email is sent to `VerifyEmailView`. The Create account button opens `SignUpView`. With "Keep me signed in" ticked, the refresh token (never the password) is saved to `%APPDATA%\ThinkFirst\session.json` (`~/.thinkfirst/session.json` elsewhere) by `app/saved_session.py`, and the next start signs in from it. Log out deletes the file. |
| Create account (`SignUpView`) | `app/views/signup_view.py` | Student/Teacher radio buttons plus username, email, password, and confirm fields. Checks the form locally (`_form_problem`), then calls `sign_up` in the background. If Supabase returns a session, it loads the profile the trigger created and opens the matching dashboard. If the project requires email confirmation, it opens `VerifyEmailView` for that email. |
| Confirm email (`VerifyEmailView`) | `app/views/verify_email_view.py` | Opened with `open_for(email, note)` from sign-up or from a login blocked by `email_not_confirmed`. The user types the code from the confirmation email, and the view verifies it, loads the profile, and opens the dashboard for the profile's role. Send a new code calls `resend_signup_code`. Wrong or expired codes and the email rate limit get their own messages. |
| Course list base (`CourseListView`) | `app/views/course_list_view.py` | Shared by both dashboards. Each time the dashboard is shown it loads the signed-in user's courses from Supabase in the background with `fetch_courses` and shows them as a 3-column grid of cards, or the dashboard's `empty_text` when there are none. Row-level security decides which courses come back. A newer load wins over an older one still running (`_load_id`). Clicking a card opens `CourseView`, whose Back returns to the dashboard. `course_error_text` turns expired sessions, row-level security refusals, and a missing `courses` table into plain messages. |
| Student dashboard (`DashboardView`) | `app/views/dashboard_view_student.py` | A `CourseListView` showing the courses the student has been added to by a teacher. |
| Teacher dashboard (`TeacherDashboardView`) | `app/views/dashboard_view_teacher.py` | A `CourseListView` showing the courses the teacher owns, plus a New course button that opens `CreateCourseView`. |
| New course (`CreateCourseView`) | `app/views/create_course_view.py` | Title entry and multi-line description box. Checks the form locally (`_form_problem`: title required, length limits), then calls `create_course` in the background and returns to the teacher dashboard, which reloads the list. The form is cleared each time it opens. Cancel returns without saving. |
| Course page (`CourseView`) | `app/views/course_view.py` | Shows one course's title, description, and image above two bordered contrast panels: a left sidebar panel and a materials section listing the course's folder tree. `set_course(course, back_view)` fills it. On the teacher dashboard's courses, a name field and Add folder button add a folder at the top level, or inside the folder the teacher clicked (clicking it again clears the choice). Students see the folders without the controls. Folders are kept by course id for the session, so they survive the dashboard refetching its courses, but are lost when the app closes. The image loads through Pillow from `Course.image_path`, and courses without one get a gray placeholder. Back returns to `back_view`, which is `DashboardView` unless the teacher dashboard opened the course. When the teacher dashboard opened a saved course, an Add students button opens `AddStudentView`. |
| Add students (`AddStudentView`) | `app/views/add_student_view.py` | Lists every student account for the course open in `CourseView`, with an Add button per student. Students already in the course show Added. Adding the same student twice (Postgres `23505`) counts as added. `enrollment_error_text` explains a missing setup script and refusals. Done returns to the course page. |

### Adding a view

1. Create `app/views/my_view.py` subclassing `BaseView` and implement `build()`.
2. Export it from `app/views/__init__.py`.
3. Pass it to `self._register_views(...)` in `app/application.py`.
4. Switch to it with `app.show_view("MyView")`.

## Data and state

Accounts and data live in Supabase. Supabase Auth holds emails and passwords. Each table in the `public` schema uses row-level security so a user only reads their own rows:

- `profiles`: `id` (the `auth.users` id), `username`, and `role` (`student` or `teacher`). Rows are created by the `on_auth_user_created` trigger in `supabase/create_profile_on_signup.sql`, which copies `username` and `role` from the sign-up metadata. A missing or unknown role becomes `student`. There is no insert or update policy, so users cannot change their role after sign-up. Run that file once in the Supabase SQL editor.
- Confirmation email: `supabase/confirm_signup_email.html` is the "Confirm signup" template. It shows the code (`{{ .Token }}`) instead of a link, because the app has no web page to land on. Paste it into Authentication > Emails > Confirm signup in the Supabase dashboard.
- `courses`: `id` (a bigint the database generates), `teacher_id` (filled from the caller's token by `auth.uid()`), `title` (1 to 100 characters), `description` (up to 2000), and `created_at`. The table was first made in the Supabase dashboard. `supabase/create_courses_table.sql` adds the description, timestamp, limits, and the insert policy, so run it once in the Supabase SQL editor after the profiles script. Only accounts whose profile role is `teacher` can insert courses. The existing `read visible courses` policy lets a teacher read their own courses and a student read the ones they are enrolled in. There are no update or delete policies yet.
- `enrollments`: `student_id` and `course_id`, made in the Supabase dashboard with a `read own enrollments` policy for students. `supabase/create_enrollment_policies.sql` lets a teacher read and add enrollments for courses they own, and only for student accounts. It also adds `list_students()`, which returns every student to a teacher and nothing to anyone else, since teachers cannot read other profiles. Its helper functions `is_student` and `teaches_course` run as the owner, because the policies cannot read profiles directly, and an enrollments policy that read `courses` would recurse with the courses read policy. Run it once after the courses script. Any teacher can add any student for now; narrowing that belongs in `list_students` and the insert policy.

In the app, `Application.session` holds the Supabase session (`access_token`, `user.id`) and `Application.current_user` holds the profile username. Both are cleared by `log_out`.
- Static assets: `assets/` directory, resolved through `config.ASSETS_DIR` (currently empty except `.gitkeep`).
- Unit tests: `tests/test_app.py` (covers login, role checks, sign-up, email confirmation codes, creating courses as a teacher (validation, database refusals, a missing table), adding students to a course and students seeing those courses, opening a course and going back to the right dashboard, logout, the background task helper, live reload state save and restore, in-place view rebuilds, module reload order, the Supabase request functions, and `.env` parsing; Supabase calls are replaced with fakes so tests never use the network), run with `python -m unittest`.
- Agent rules: `AGENTS.md` holds always-on engineering, UI, style, and workflow rules for AI agents. `CLAUDE.md` imports it with `@AGENTS.md` so Claude Code uses the same rules.
- Agent skill: `.agents/skills/human-code-comments/SKILL.md` provides the on-demand comment audit and 24-pattern prose humanizer workflow. `.claude/skills/human-code-comments/SKILL.md` is a thin Claude Code wrapper that points to it.
- Gemini consult skill: `.claude/skills/ask-gemini/SKILL.md` lets Claude Code ask Gemini for read-only second opinions through the Antigravity CLI (`agy -p --mode plan`): diff reviews with structured findings (`findings.schema.json`), root cause hunts, and design critiques, with per-task model choices. Starting a message with `gemini:` hands the task straight to Gemini, which edits files itself while Claude only relays its reply. Starting with `claude:` keeps Gemini out of the task entirely. It requires a one-time interactive `agy` sign-in.
