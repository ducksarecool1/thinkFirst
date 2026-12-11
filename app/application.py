import threading
from collections.abc import Callable
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

from app import __version__, config, saved_session
from app.menu import MenuBar
from app.services import SupabaseError
from app.views import (
    AddStudentView,
    AssignmentView,
    CalendarView,
    CourseView,
    CreateAssignmentView,
    CreateCourseView,
    DashboardView,
    HomeView,
    SignUpView,
    TeacherDashboardView,
    VerifyEmailView,
)
from app.views.base_view import BaseView
from app.widgets import StatusBar

TASK_POLL_MS = 50


class Application(ctk.CTk):
    def __init__(self) -> None:
        # palette in config is dark only, so ignore the OS light mode
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=config.COLOR_BG)
        self.title(config.APP_NAME)
        self.geometry(config.WINDOW_SIZE)
        self.minsize(*config.MIN_SIZE)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.configure(menu=MenuBar(self))

        # Lives on the window rather than in BaseView so every screen shows it without
        # each view's layout having to leave room
        self.logo = ctk.CTkLabel(
            self, text=config.APP_NAME, font=config.FONT_LOGO, text_color=config.COLOR_LOGO
        )
        self.logo.pack(side="top", anchor="w", padx=config.PADDING, pady=(config.PADDING // 2, 0))

        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.pack(fill="both", expand=True)
        self.container.rowconfigure(0, weight=1)
        self.container.columnconfigure(0, weight=1)

        self.status_bar = StatusBar(self)
        self.status_bar.pack(fill="x", side="bottom")

        self.current_user: str | None = None
        # from sign_in: access_token + user id
        self.session: dict | None = None
        self.current_view: str | None = None

        # built once, then just raised
        self.views: dict[str, BaseView] = {}
        self._register_views(
            HomeView,
            SignUpView,
            VerifyEmailView,
            DashboardView,
            TeacherDashboardView,
            CreateCourseView,
            CourseView,
            AddStudentView,
            CreateAssignmentView,
            AssignmentView,
            CalendarView,
        )

        self.show_view("HomeView")
        self.set_status("Ready")
        self.views["HomeView"].restore_saved_session()

    def _register_views(self, *view_classes: type[BaseView]) -> None:
        for view_cls in view_classes:
            view = view_cls(self.container, self)
            view.grid(row=0, column=0, sticky="nsew", padx=config.PADDING, pady=config.PADDING)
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
        saved_session.clear()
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
            except Exception as exc:  # noqa: BLE001 - unexpected worker errors are re-raised on the Tk thread
                outcome["error"] = exc

        worker = threading.Thread(target=target, daemon=True)
        worker.start()

        # Tk isn't thread safe. The worker must never touch a widget, the Tk thread polls for the result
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

    def destroy(self) -> None:
        # CustomTkinter leaves after() callbacks queued (the title bar icon, for one) and they
        # error if they fire once the window is gone, so cancel them all first.
        # Has to be the raw Tcl call. after_cancel also deletes each callback's Tcl command,
        # then the widget that scheduled it (CTkTextbox, e.g.) deletes it again on destroy,
        # and Tk 9 errors on that
        for after_id in self.tk.eval("after info").split():
            self.tk.call("after", "cancel", after_id)
        super().destroy()
