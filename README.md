# ThinkFirst

Reference for running ThinkFirst and locating its system components, data, and features. Update this file whenever major components, views, widgets, data stores, or features are added, moved, or removed.

## Run and test

```powershell
python main.py
python -m unittest
```

## Core system components

| Component | Location | Responsibility |
| :--- | :--- | :--- |
| Entry point | `main.py` | Instantiates `Application` and starts the Tkinter main loop. |
| Package metadata | `app/__init__.py` | Holds `__version__`. |
| Configuration and theme tokens | `app/config.py` | Window dimensions (`APP_NAME`, `WINDOW_SIZE`, `MIN_SIZE`), paths (`BASE_DIR`, `ASSETS_DIR`), fonts (`FONT_TITLE`, `FONT_BODY`, `FONT_SMALL`), padding, and color palette (`COLOR_*`). |
| Main window and router | `app/application.py` | `Application(tk.Tk)` owns the menu bar, central view container, status bar, view registry (`self.views`), and navigation (`show_view`, `set_status`, `show_about`, `on_close`). Also enables Windows DPI awareness (`_enable_dpi_awareness`) and configures the default `clam`-based `ttk` theme (`_setup_style`). |
| Top menu bar | `app/menu.py` | `MenuBar(tk.Menu)` wires File -> Exit and Help -> About to methods on `Application`. |
| Status bar widget | `app/widgets/status_bar.py` | `StatusBar(ttk.Frame)` displays status messages at the bottom of the window via `set(text)`. Re-exported in `app/widgets/__init__.py`. |

## Views and UI features

All screens inherit from `BaseView(ttk.Frame)` in `app/views/base_view.py`, build widgets in `build()`, and refresh state in `on_show()`. Views are exported in `app/views/__init__.py` and instantiated once at startup by `Application._register_views(...)`, then raised on demand with `app.show_view("<ClassName>")`.

| View | Location | Current behavior |
| :--- | :--- | :--- |
| Login (`HomeView`) | `app/views/home_view.py` | Default startup screen. Student and Teacher buttons toggle the login role and update the label above the form (`Sign in as student` / `Sign in as teacher`); Login validates against `USERS[role]`, sets `app.current_user`, and navigates to `DashboardView` or `TeacherDashboardView`. |
| Student dashboard (`DashboardView`) | `app/views/dashboard_view_student.py` | Shows signed-in user, a 3-column grid of course buttons (`_render_courses`) using a `180x100` placeholder `PhotoImage` and `Card.TButton` style, and a logout button back to `HomeView`. Clicking a course updates the status bar (`_on_open_course`). |
| Teacher dashboard (`TeacherDashboardView`) | `app/views/dashboard_view_teacher.py` | Minimal shell with heading, signed-in label, and logout button. Reached by selecting Teacher and signing in on `HomeView`. |

### Adding a view

1. Create `app/views/my_view.py` subclassing `BaseView` and implement `build()`.
2. Export it from `app/views/__init__.py`.
3. Pass it to `self._register_views(...)` in `app/application.py`.
4. Switch to it with `app.show_view("MyView")`.

## Data and state

There is no database or file persistence yet. Current state is held in memory:

- Active session user: `Application.current_user` (`str | None`) in `app/application.py`.
- Login credentials: temporary hardcoded role-scoped dict `USERS` (`student` and `teacher` entries) in `app/views/home_view.py`.
- Course list: temporary hardcoded list `["Course 1", "Course 2", "Course 3"]` passed to `_render_courses` in `app/views/dashboard_view_student.py`.
- Static assets: `assets/` directory, resolved through `config.ASSETS_DIR` (currently empty except `.gitkeep`).

## Tests and workspace config

- Unit tests: `tests/test_app.py` (covers startup and student/teacher login flows), run with `python -m unittest`.
- Launch config: `.vscode/launch.json` runs `main.py` from the workspace root regardless of the active editor file.
- Agent rules: `AGENTS.md` holds always-on engineering, UI, style, and workflow rules for AI agents. `CLAUDE.md` imports it with `@AGENTS.md` so Claude Code uses the same rules.
- Agent skill: `.agents/skills/human-code-comments/SKILL.md` provides the on-demand comment audit and 24-pattern prose humanizer workflow. `.claude/skills/human-code-comments/SKILL.md` is a thin Claude Code wrapper that points to it.
- Gemini consult skill: `.claude/skills/ask-gemini/SKILL.md` lets Claude Code ask Gemini for read-only second opinions through the Antigravity CLI (`agy -p --mode plan`): diff reviews with structured findings (`findings.schema.json`), root cause hunts, and design critiques, with per-task model choices. Starting a message with `gemini:` hands the task straight to Gemini, which edits files itself while Claude only relays its reply. Starting with `claude:` keeps Gemini out of the task entirely. It requires a one-time interactive `agy` sign-in.
