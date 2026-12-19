import threading
import time
import tkinter as tk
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
    CreateStudySetView,
    DashboardView,
    HomeView,
    SignUpView,
    StudyAnalyticsView,
    StudyAssignView,
    StudyPlanView,
    StudySetView,
    StudyView,
    TeacherDashboardView,
    VerifyEmailView,
)
from app.views.base_view import BaseView
from app.widgets import StatusBar, ui
from app.notes import NotesStore
from app.widgets.coach import Coach
from app.widgets.toast import ReminderClock
from app.widgets.sketch import Animator, LogoMark, ease_out_cubic

LOGO_HEIGHT = 54
TASK_POLL_MS = 50
PAGE_MS = 360  # Page slide time
PAGE_SHIFT = 46  # Page slide distance px
SETTLE_LIMIT_S = 1.0  # Longest wait on a slide


class Application(ctk.CTk):
    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        # Default font for CTk widgets
        ctk.ThemeManager.theme["CTkFont"]["family"] = config.FONT_SANS
        super().__init__(fg_color=config.COLOR_BG)
        self.title(config.APP_NAME)
        self.geometry(config.WINDOW_SIZE)
        self.minsize(*config.MIN_SIZE)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.current_view: str | None = None
        self._trail: list[str] = []  # Recent views for direction
        self._morph: tuple | None = None
        self._morph_started = 0.0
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
        # Order matters, pack before container
        self.status_bar.pack(fill="x", side="bottom", before=self.container)

        self.current_user: str | None = None
        self.session: dict | None = None
        # Last dashboard shown
        self.home_dashboard = "DashboardView"
        # Shared notes store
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
            CreateStudySetView,
            StudySetView,
            StudyAssignView,
            StudyAnalyticsView,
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
        previous = self.views.get(self.current_view or "")
        back = len(self._trail) > 1 and self._trail[-2] == name
        self._trail = self._trail[:-1] if back else (self._trail + [name])[-12:]
        self.current_view = name
        view.on_show()
        view.tkraise()
        self.refresh_chrome()
        direction = -1 if back else 1
        if previous is not None and previous is not view:
            self._slide_in(view, previous, direction)
        if settings.current.animations:
            # Start clocks once loading ends
            self.after(1, lambda: self._start_page(name))
        else:
            self.animator.play_entrance(view)

    def _start_page(self, name: str) -> None:
        if self.current_view != name:
            return
        view = self.views[name]
        morph = self._morph
        if morph is not None and morph[0] is view:
            self._morph_started = time.monotonic()
            self.animator.tween(PAGE_MS, morph[2], ease_out_cubic, key="page-morph",
                                done=lambda: self._morph is morph and self._end_morph())
        self.animator.play_entrance(view)

    # Slide new page into place
    def _slide_in(self, view: BaseView, previous: BaseView, direction: int) -> None:
        self._end_morph()
        if not settings.current.animations:
            return
        # Slide toward the grid spot
        pad = round(view._apply_widget_scaling(config.PADDING))  # CTk scales grid pads
        home = (pad, pad, self.container.winfo_width() - 2 * pad,
                self.container.winfo_height() - 2 * pad)
        # Hide old page under the gap
        previous.grid_remove()
        view.grid_remove()

        def step(t: float) -> None:
            shift = round(PAGE_SHIFT * (1 - t)) * direction
            x, y, width, height = home
            # Tk place, CTk blocks width here
            tk.Place.place_configure(view, x=x + shift, y=y, width=width, height=height)

        self._morph = (view, previous, step)
        self._morph_started = time.monotonic()
        step(0.0)

    def _end_morph(self) -> None:
        if self._morph is None:
            return
        view, previous, _step = self._morph
        self._morph = None
        self.animator.cancel("page-morph")
        if view.winfo_manager() == "place":
            view.place_forget()
            view.grid()
        if not previous.winfo_manager():
            previous.grid()
        # Order matters, keep current page on top
        self.views[self.current_view or "HomeView"].tkraise()

    # Show header and account bar
    def refresh_chrome(self) -> None:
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
        # Tell visible view by path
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
                self.coach.reset()  # Replay every tour
            view = self.views.get(self.current_view or "")
            self.coach.show_for(view.coach_key() if view is not None else "")

    def set_status(self, text: str) -> None:
        self.status_bar.set(text)

    # Land on Study after sign-in
    def enter_home(self, dashboard: str) -> None:
        self.home_dashboard = dashboard
        self.views["StudyView"].open_for(dashboard, dashboard == "TeacherDashboardView")

    # Open the Notes tab
    def open_notes(self) -> None:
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

    # Run work off Tk thread
    def run_in_background(
        self,
        work: Callable[[], Any],
        on_done: Callable[[Any, SupabaseError | None], None],
    ) -> None:
        outcome: dict[str, Any] = {}

        def target() -> None:
            try:
                outcome["result"] = work()
            except Exception as exc:
                outcome["error"] = exc

        worker = threading.Thread(target=target, daemon=True)
        worker.start()

        # Warning, Tk isn't thread-safe, poll
        def poll() -> None:
            if worker.is_alive():
                self.after(TASK_POLL_MS, poll)
                return
            # Rebuild after the slide
            if self._morph is not None and time.monotonic() - self._morph_started < SETTLE_LIMIT_S:
                self.after(TASK_POLL_MS, poll)
                return
            error = outcome.get("error")
            # Raise non-Supabase errors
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
        # Cancel queued callbacks
        for after_id in self.tk.eval("after info").split():
            self.tk.call("after", "cancel", after_id)
        super().destroy()
