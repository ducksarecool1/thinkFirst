# ThinkFirst agent guide

Python 3 desktop app using standard library Tkinter (`ttk`) with no external dependencies.

## Commands
- Run app: `python main.py` (or VS Code launch config `.vscode/launch.json`)
- Run tests: `python -m unittest -v`
- Windows note: `python.exe` is a WindowsApps alias that fails inside sandboxed shells. Try sandboxed first; if it fails with "file cannot be accessed by the system", rerun the test command alone outside the sandbox (in Antigravity, `BypassSandbox: true`).

## Key paths
- `main.py`: entry point (`Application().mainloop()`).
- `app/application.py`: `Application(tk.Tk)` root window, Windows DPI awareness, default `clam`-based `ttk` theme, view registry, `current_user`, `current_view`, `show_view()`, `set_status()`.
- `app/config.py`: window sizes, paths (`BASE_DIR`, `ASSETS_DIR`), fonts (`FONT_*`), `PADDING`, palette (`COLOR_*`).
- `app/views/`: screens inheriting `BaseView(ttk.Frame)` (`base_view.py`). Currently `HomeView` (`home_view.py`), `DashboardView` (`dashboard_view_student.py`), `TeacherDashboardView` (`dashboard_view_teacher.py`).
- `app/widgets/`: reusable widgets (`StatusBar`).
- `tests/test_app.py`: `unittest` GUI tests using `app.withdraw()` and `app.destroy()`.
- `README.md`: canonical architecture and component map. Read it instead of scanning the repo when locating features.
- `CLAUDE.md`: imports this file for Claude Code. Keep shared rules here.

## Implementation rules
- Grounding and scope: read existing files before editing, match local conventions, keep diffs focused without drive-by refactors, and do not invent abstractions or wrappers for a single use case.
- Logic and state: fail fast at input and external boundaries, handle empty, null, and error states explicitly, prefer flat early-return control flow, and avoid duplicating derived state.
- Debugging: reproduce and trace root cause from evidence before patching, fix the underlying cause rather than broad `except` fallbacks, and add a focused regression test.
- UI craft: reuse `config.py` tokens and `_setup_style()`, account for empty, error, disabled, and keyboard focus states, and avoid generic template clutter.
- New views: subclass `BaseView`, build widgets in `build()`, refresh in `on_show()`, export from `app/views/__init__.py`, register in `Application._register_views(...)`, and navigate with `self.app.show_view("<ClassName>")`.
- Tkinter pitfalls: never mix `.pack()` and `.grid()` in the same parent frame, keep `tk.PhotoImage` references on `self` so Tk does not garbage collect them, and use `ttk` widgets so views inherit `_setup_style()`.
- Architecture: keep non-UI business logic and persistence out of `app/views/` and `app/widgets/` (place in `app/models/` or `app/services/` and attach to `Application`).
- Tests: add or update focused unit tests in `tests/test_app.py` when changing views or logic. Store widget references on views when tests need `.invoke()` or state checks.

## Style and definition of done
- Comments and naming: never write obvious comments, AI meta-comments, or decorative hyphens and divider bars. Use plain text and normal punctuation only, explaining why a non-obvious constraint or trade-off exists. Use domain-specific names and leave no unused imports or dead code.
- Responses: write direct, plain prose with no filler intros or sign-offs, no em dashes, and no bold inline-header bullet lists. State what changed, why, what was verified, and any caveats honestly.
- Skill pointer: load `.agents/skills/human-code-comments/SKILL.md` when doing a full prose or documentation humanizer pass or a comment audit. `.claude/skills/human-code-comments/SKILL.md` is a pointer to the same file; edit only the `.agents` copy.
- Update `README.md` in the same change whenever major components, views, widgets, data stores, or features are added, moved, or removed.
- Before finishing: run `python -m unittest -v` (for Python changes) and check `git status --short`.
