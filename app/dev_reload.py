# Live reload for dev

import ast
import dataclasses
import importlib
import json
import os
import sys
import traceback
from pathlib import Path
from typing import TYPE_CHECKING

from app import config

if TYPE_CHECKING:
    from app.application import Application

STATE_ENV_VAR = "THINKFIRST_DEV_STATE"
RELOAD_EXIT_CODE = 3
POLL_MS = 200
WATCHED_SUFFIXES = {".py", ".png", ".jpg", ".jpeg", ".gif"}
RESTART_FILES = {
    config.BASE_DIR / "main.py",
    config.BASE_DIR / ".env",
    config.BASE_DIR / "app" / "__init__.py",
    config.BASE_DIR / "app" / "application.py",
    config.BASE_DIR / "app" / "menu.py",
    config.BASE_DIR / "app" / "dev_reload.py",
}


# Map files to mtimes
def watched_files() -> dict[Path, float]:
    roots = [config.BASE_DIR / "app", config.ASSETS_DIR]
    files = [config.BASE_DIR / "main.py", config.BASE_DIR / ".env"]
    for root in roots:
        files.extend(p for p in root.rglob("*") if p.suffix.lower() in WATCHED_SUFFIXES)
    mtimes = {}
    for path in files:
        try:
            mtimes[path] = path.stat().st_mtime
        except OSError:
            continue
    return mtimes


def snapshot(app: "Application") -> dict:
    course_view = app.views["CourseView"]
    course = getattr(course_view, "course", None)
    return {
        "view": app.current_view,
        "current_user": app.current_user,
        "session": app.session,
        "course": dataclasses.asdict(course) if course else None,
        "course_back_view": course_view.back_view,
        "geometry": app.geometry(),
    }


def restore(app: "Application", state: dict) -> None:
    app.current_user = state.get("current_user")
    app.session = state.get("session")
    if state.get("geometry"):
        app.geometry(state["geometry"])

    from app.courses import Course

    view = state.get("view")
    # Fall back to course view
    if view in ("CreateAssignmentView", "AssignmentView", "CalendarView"):
        view = "CourseView" if (state.get("course") or {}).get("id") else state.get(
            "course_back_view", "DashboardView"
        )
    if view in ("CourseView", "AddStudentView"):
        saved = state.get("course") or {}
        back_view = state.get("course_back_view", "DashboardView")
        if not saved.get("id"):
            view = back_view
        else:
            app.views["CourseView"].set_course(Course.from_row(saved), back_view)
    if view in app.views and (app.session or view in {"HomeView", "SignUpView"}):
        app.show_view(view)


# Find app imports
def _app_imports(module) -> set[str]:
    path = getattr(module, "__file__", None)
    if not path:
        return set()
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return {name for name in found if name.startswith("app.")}


# Order modules by imports
def reload_order() -> list[str]:
    names = {
        name for name in sys.modules
        if name.startswith("app.") and name != __name__
    }
    deps = {name: _app_imports(sys.modules[name]) & names for name in names}
    ordered: list[str] = []
    seen: set[str] = set()

    def visit(name: str) -> None:
        if name in seen:
            return
        seen.add(name)
        for dep in sorted(deps[name]):
            visit(dep)
        ordered.append(name)

    for name in sorted(names):
        visit(name)
    return ordered


# Hot-reload modules and views
def hot_reload(app: "Application") -> None:
    state = snapshot(app)
    state.pop("geometry")  # Keep window position

    # Order matters, dependencies first
    for name in reload_order():
        importlib.reload(sys.modules[name])

    application = sys.modules["app.application"]
    views = sys.modules["app.views"]
    widgets = sys.modules["app.widgets"]
    app.__class__ = application.Application  # Swap methods in place

    # Build new views first
    new_views = {}
    try:
        for name in app.views:
            new_views[name] = getattr(views, name)(app.container, app)
    except Exception:
        for view in new_views.values():
            view.destroy()
        raise

    for view in app.views.values():
        view.destroy()
    for view in new_views.values():
        view.grid(row=0, column=0, sticky="nsew", padx=config.PADDING, pady=config.PADDING)
    app.views = new_views

    app.status_bar.destroy()
    app.status_bar = widgets.StatusBar(app)
    app.status_bar.pack(fill="x", side="bottom", before=app.container)
    app.configure(fg_color=config.COLOR_BG)

    restore(app, state)


def _restart(app: "Application", state_file: Path) -> None:
    state_file.write_text(json.dumps(snapshot(app)), encoding="utf-8")
    app.destroy()
    raise SystemExit(RELOAD_EXIT_CODE)


# Restore state, watch files
def install(app: "Application") -> None:
    state_path = os.environ.get(STATE_ENV_VAR)
    if not state_path:
        return
    state_file = Path(state_path)

    if state_file.is_file():
        try:
            restore(app, json.loads(state_file.read_text(encoding="utf-8")))
        except (ValueError, KeyError) as exc:
            print(f"[dev] Could not restore the previous state: {exc}", flush=True)

    baseline = watched_files()

    def poll() -> None:
        nonlocal baseline
        current = watched_files()
        changed = [p for p, t in current.items() if baseline.get(p) != t]
        changed += [p for p in baseline if p not in current]
        baseline = current
        if not changed:
            app.after(POLL_MS, poll)
            return

        names = ", ".join(str(p.relative_to(config.BASE_DIR)) for p in changed)
        if any(p in RESTART_FILES for p in changed):
            print(f"[dev] {names} changed, restarting", flush=True)
            _restart(app, state_file)

        try:
            hot_reload(app)
        except Exception as exc:
            traceback.print_exc()
            app.set_status(f"Reload failed, waiting for a fix: {type(exc).__name__}: {exc}")
        else:
            print(f"[dev] {names} changed, reloaded", flush=True)
            app.set_status(f"Reloaded {names}")
        app.after(POLL_MS, poll)

    app.after(POLL_MS, poll)
    app.set_status("Live reload on")
