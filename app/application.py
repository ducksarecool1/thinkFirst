import threading
from collections.abc import Callable
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

from app import __version__, config, saved_session, settings
from app.menu import MenuBar
from app.services import SupabaseError
from app.views import (
    AddStudentView,
    AssignmentView,
    CalendarView,
    CourseView,
    CreateAssignmentView,
    CreateCourseView,
    CreateStudyPlanView,
    DashboardView,
    HomeView,
    SignUpView,
    StudyPlanView,
    StudyView,
    TeacherDashboardView,
    VerifyEmailView,
)
from app.views.base_view import BaseView
from app.widgets import StatusBar, ui
from app.notes import NotesStore
from app.widgets.coach import Coach
from app.widgets.toast import ReminderClock
from app.widgets.sketch import Animator, LogoMark

LOGO_HEIGHT = 54
TASK_POLL_MS = 50


class Application(ctk.CTk):
    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        # anything built without a font of its own (dropdown lists, the CTk dialogs) would
        # otherwise come out in Roboto, or whatever Windows swaps in when that's missing
        ctk.ThemeManager.theme["CTkFont"]["family"] = config.FONT_SANS
        super().__init__(fg_color=config.COLOR_BG)
        self.title(config.APP_NAME)
        self.geometry(config.WINDOW_SIZE)
        self.minsize(*config.MIN_SIZE)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.current_view: str | None = None
        self.animator = Animator.of(self)
        self.animator.visible = self._on_screen

        self.menu_bar = MenuBar(self)
        self.configure(menu=self.menu_bar)

        self.header = ctk.CTkFrame(self, fg_color="transparent")
        self.header.pack(side="top", fill="x", padx=config.PADDING * 2, pady=(12, 0))
        self.logo = LogoMark(self.header, height=LOGO_HEIGHT)
        self.logo.pack(side="left")
        self.account_bar = ctk.CTkFrame(self.header, fg_color="transparent")
        self.logout_btn = ui.secondary_button(self.account_bar, "Log out", self.log_out, width=90)
        self.logout_btn.pack(side="right")
        self.account_label = ui.body_label(self.account_bar, muted=True)
        self.account_label.pack(side="right", padx=(0, 12))

        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.pack(fill="both", expand=True)
        self.container.rowconfigure(0, weight=1)
        self.container.columnconfigure(0, weight=1)

        self.status_bar = StatusBar(self)
        # pack hands out space in packing order, so this has to go in ahead of the container.
        # Packed after it, a tall screen squeezes the status bar off the bottom of the window
        self.status_bar.pack(fill="x", side="bottom", before=self.container)

        self.current_user: str | None = None
        self.session: dict | None = None
        # the dashboard last shown, so a reminder or the study screen knows where home is
        self.home_dashboard = "DashboardView"
        # one copy of the notes for the whole window: the board edits it, the clock reads it
        self.notes_store = NotesStore()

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
            StudyView,
            StudyPlanView,
            CreateStudyPlanView,
        )

        self.coach = Coach(self)
        self.reminders = ReminderClock(self, self.notes_store, self.open_notes)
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
        self.refresh_chrome()
        self.animator.play_entrance(view)

    def refresh_chrome(self) -> None:
        """Show the header logo and account bar where the current screen wants them"""
        view = self.views.get(self.current_view or "")
        wants_header = view is None or view.show_header()
        if wants_header and not self.header.winfo_manager():
            self.header.pack(side="top", fill="x", padx=config.PADDING * 2, pady=(12, 0),
                             before=self.container)
            self.logo.draw_on()
        elif not wants_header and self.header.winfo_manager():
            self.header.pack_forget()
        if self.session and self.current_user:
            self.account_label.configure(text=f"Signed in as {self.current_user}")
            if not self.account_bar.winfo_manager():
                self.account_bar.pack(side="right", anchor="n", pady=(8, 0))
        elif self.account_bar.winfo_manager():
            self.account_bar.pack_forget()
        self.coach.show_for(view.coach_key() if view is not None else "")

    def _on_screen(self, widget) -> bool:
        # every view sits in the same grid cell and is only raised over the others, so they
        # all count as mapped. Going by the widget path is the only way to tell
        path = str(widget)
        if path.startswith(str(self.header) + "."):
            return bool(self.header.winfo_manager())
        if path.startswith(str(self.container) + "."):
            view = self.views.get(self.current_view or "")
            return view is not None and path.startswith(str(view) + ".")
        return True

    def set_setting(self, name: str, value: bool) -> None:
        setattr(settings.current, name, value)
        settings.save(settings.current)
        self.menu_bar.sync()
        self.animator.refresh_all()
        home = self.views.get("HomeView")
        if home is not None and hasattr(home, "walkthrough_var"):
            home.walkthrough_var.set(settings.current.walkthrough)
        if name == "walkthrough":
            if value:
                self.coach.reset()  # switched back on: every screen's tour plays again
            view = self.views.get(self.current_view or "")
            self.coach.show_for(view.coach_key() if view is not None else "")

    def set_status(self, text: str) -> None:
        self.status_bar.set(text)

    def open_notes(self) -> None:
        """Where a reminder's Open notes goes: the Notes tab of the study screen"""
        if not self.session:
            return
        self.deiconify()
        self.lift()
        study = self.views["StudyView"]
        study.open_for(self.home_dashboard, self.home_dashboard == "TeacherDashboardView",
                       tab="Notes")

    def log_out(self) -> None:
        self.views["StudyView"].notes_board.save_now()
        self.reminders.dismiss_all()
        self.notes_store.use("")
        self.current_user = None
        self.session = None
        saved_session.clear()
        self.views["HomeView"].show_step("choose")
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

        # Tk is not thread-safe: the worker never touches widgets, the Tk side polls for it
        def poll() -> None:
            if worker.is_alive():
                self.after(TASK_POLL_MS, poll)
                return
            error = outcome.get("error")
            # anything but a SupabaseError is a bug. Let it blow up, not turn into a status line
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
        # animator ticks and background polls are still queued, drop them before the window goes
        for after_id in self.tk.eval("after info").split():
            self.tk.call("after", "cancel", after_id)
        super().destroy()
