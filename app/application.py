import ctypes
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from typing import Any
from tkinter import ttk, messagebox

from app import __version__, config
from app.menu import MenuBar
from app.services import SupabaseError
from app.views import (
    DashboardView,
    HomeView,
    SignUpView,
    TeacherDashboardView,
    VerifyEmailView,
    
)
from app.views import DashboardView, HomeView, TeacherDashboardView, CourseView
from app.views.base_view import BaseView
from app.views.course_view import CourseView
from app.widgets import StatusBar

TASK_POLL_MS = 50


def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        # Per-monitor v2 keeps text and borders crisp on scaled Windows displays
        ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


class Application(tk.Tk):
    def __init__(self) -> None:
        _enable_dpi_awareness()
        super().__init__()
        self.title(config.APP_NAME)
        self.geometry(config.WINDOW_SIZE)
        self.minsize(*config.MIN_SIZE)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self._setup_style()

        self.config(menu=MenuBar(self))

        self.container = ttk.Frame(self)
        self.container.pack(fill="both", expand=True)
        self.container.rowconfigure(0, weight=1)
        self.container.columnconfigure(0, weight=1)

        self.status_bar = StatusBar(self)
        self.status_bar.pack(fill="x", side="bottom")

        self.current_user: str | None = None
        # Supabase session from sign_in, holds access_token and user id
        self.session: dict | None = None
        self.current_view: str | None = None

        # Views are created once and raised on demand instead of rebuilt
        self.views: dict[str, BaseView] = {}
        self._register_views(
            HomeView, SignUpView, VerifyEmailView, DashboardView, TeacherDashboardView
        )
        self._register_views(HomeView, DashboardView, TeacherDashboardView, CourseView)

        self.show_view("HomeView")
        self.set_status("Ready")

    def _setup_style(self) -> None:
        self.configure(bg=config.COLOR_BG)
        self.option_add("*Font", config.FONT_BODY)

        style = ttk.Style(self)
        # clam is used as the base because Windows native themes ignore color overrides
        if "clam" in style.theme_names():
            style.theme_use("clam")

        style.configure(
            ".",
            background=config.COLOR_BG,
            foreground=config.COLOR_TEXT,
            font=config.FONT_BODY,
            bordercolor=config.COLOR_BORDER,
            lightcolor=config.COLOR_SURFACE,
            darkcolor=config.COLOR_BORDER,
            focuscolor=config.COLOR_ACCENT,
        )
        style.configure("TFrame", background=config.COLOR_BG)
        style.configure("TLabel", background=config.COLOR_BG, foreground=config.COLOR_TEXT)
        style.configure("Title.TLabel", font=config.FONT_TITLE, foreground=config.COLOR_TEXT)

        style.configure(
            "TButton",
            background=config.COLOR_SURFACE,
            foreground=config.COLOR_TEXT,
            borderwidth=1,
            relief="solid",
            padding=(14, 7),
        )
        style.map(
            "TButton",
            background=[("pressed", config.COLOR_BORDER), ("active", config.COLOR_SURFACE_ALT)],
            bordercolor=[("focus", config.COLOR_ACCENT), ("active", config.COLOR_ACCENT)],
        )

        style.configure(
            "Card.TButton",
            background=config.COLOR_SURFACE,
            foreground=config.COLOR_TEXT,
            borderwidth=1,
            relief="solid",
            padding=8,
        )
        style.map(
            "Card.TButton",
            background=[("pressed", config.COLOR_BORDER), ("active", config.COLOR_SURFACE_ALT)],
            bordercolor=[("active", config.COLOR_ACCENT), ("focus", config.COLOR_ACCENT)],
        )

        style.configure(
            "TEntry",
            fieldbackground=config.COLOR_SURFACE,
            foreground=config.COLOR_TEXT,
            insertcolor=config.COLOR_TEXT,
            bordercolor=config.COLOR_BORDER,
            lightcolor=config.COLOR_SURFACE,
            darkcolor=config.COLOR_BORDER,
            padding=(8, 6),
        )
        style.map(
            "TEntry",
            bordercolor=[("focus", config.COLOR_ACCENT)],
            lightcolor=[("focus", config.COLOR_ACCENT)],
            darkcolor=[("focus", config.COLOR_ACCENT)],
        )

        style.configure("TSeparator", background=config.COLOR_BORDER)

        style.configure("Status.TFrame", background=config.COLOR_SURFACE_ALT)
        style.configure(
            "Status.TLabel",
            background=config.COLOR_SURFACE_ALT,
            foreground=config.COLOR_TEXT_MUTED,
            font=config.FONT_SMALL,
        )

    def _register_views(self, *view_classes: type[BaseView]) -> None:
        for view_cls in view_classes:
            view = view_cls(self.container, self)
            view.grid(row=0, column=0, sticky="nsew")
            self.views[view_cls.__name__] = view

    def show_view(self, name: str) -> None:
        view = self.views[name]
        self.current_view = name
        view.on_show()
        view.tkraise()

    def set_status(self, text: str) -> None:
        self.status_bar.set(text)

    def log_out(self) -> None:
        self.current_user = None
        self.session = None
        self.show_view("HomeView")

    def run_in_background(
        self,
        work: Callable[[], Any],
        on_done: Callable[[Any, SupabaseError | None], None],
    ) -> None:
        """Run work() on a worker thread, then call on_done(result, error) on the Tk thread"""
        outcome: dict[str, Any] = {}

        def target() -> None:
            try:
                outcome["result"] = work()
            except Exception as exc:
                outcome["error"] = exc

        worker = threading.Thread(target=target, daemon=True)
        worker.start()

        # Tk is not thread safe, so the worker never touches widgets and the Tk thread polls instead
        def poll() -> None:
            if worker.is_alive():
                self.after(TASK_POLL_MS, poll)
                return
            error = outcome.get("error")
            if error is not None and not isinstance(error, SupabaseError):
                raise error
            on_done(outcome.get("result"), error)

        self.after(TASK_POLL_MS, poll)

    def show_about(self) -> None:
        messagebox.showinfo(
            "About", f"{config.APP_NAME}\nVersion {__version__}", parent=self
        )

    def on_close(self) -> None:
        self.destroy()
