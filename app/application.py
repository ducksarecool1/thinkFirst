import ctypes
import sys
import threading
import tkinter as tk
import traceback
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
from app.widgets.curtain import changing, redraw_area, track_clicks
from app.widgets.sketch import Animator, LogoMark, scaling

LOGO_HEIGHT = 54
TASK_POLL_MS = 50


class Application(ctk.CTk):
    def __init__(self) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        ctk.ThemeManager.theme["CTkFont"]["family"] = config.FONT_SANS
        super().__init__(fg_color=config.COLOR_BG)
        self.title(config.APP_NAME)
        self._set_icon()
        self.geometry(self._start_size())
        self.minsize(*config.MIN_SIZE)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.current_view: str | None = None
        self._trail: list[str] = []  # Recent views for direction
        self.animator = Animator.of(self)
        self.animator.visible = self._on_screen
        track_clicks(self)

        self.menu_bar = MenuBar(self)
        self.configure(menu=self.menu_bar)

        self.header = ctk.CTkFrame(self, fg_color="transparent")
        self.header.pack(side="top", fill="x", padx=config.PADDING * 2, pady=(12, 0))
        self.logo = LogoMark(self.header, height=LOGO_HEIGHT)
        self.logo.pack(side="left")
        self.account_bar = ctk.CTkFrame(self.header, fg_color="transparent")
        self.logout_btn = ui.secondary_button(self.account_bar, "Log out", self.log_out, width=90)
        self.logout_btn.pack(side="right")
        # Profile chip, avatar and name
        self.profile_chip = ctk.CTkFrame(self.account_bar, fg_color=config.COLOR_BLUE_DEEP,
                                         corner_radius=21, height=42)
        self.profile_chip.pack(side="right", padx=(0, 12))
        self.avatar = ctk.CTkLabel(self.profile_chip, text="", width=30, height=30,
                                   corner_radius=15, fg_color=config.COLOR_ACCENT,
                                   text_color=config.COLOR_ON_ACCENT,
                                   font=(config.FONT_SANS_BOLD, 15, "bold"))
        self.avatar.pack(side="left", padx=(6, 8), pady=6)
        self.account_label = ui.body_label(self.profile_chip, muted=True)
        self.account_label.pack(side="left", padx=(0, 16))

        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.pack(fill="both", expand=True)
        # Hide taller pages behind
        self.backdrop = tk.Frame(self.container, bg=config.COLOR_BG)
        self.backdrop.place(relwidth=1, relheight=1)
        self.status_bar = StatusBar(self)
        # Order matters, pack before container
        self.status_bar.pack(fill="x", side="bottom", before=self.container)

        self.current_user: str | None = None
        self.session: dict | None = None
        # Last dashboard shown
        self.home_dashboard = "DashboardView"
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

    # Fit smaller screens
    def _start_size(self) -> str:
        scale = scaling(self)
        room = (self.winfo_screenwidth() / scale - 20, self.winfo_screenheight() / scale - 110)
        width, height = (max(least, min(wanted, round(space))) for least, wanted, space
                         in zip(config.MIN_SIZE, config.WINDOW_SIZE, room))
        return f"{width}x{height}"

    def _set_icon(self) -> None:
        if sys.platform != "win32":
            return
        # Own taskbar button, not Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ThinkFirst.App")
        try:
            self.iconbitmap(str(config.ASSETS_DIR / config.ICON_FILE))
        except tk.TclError:
            pass

    # Tell the user, keep the traceback
    def report_callback_exception(self, exc, val, tb) -> None:
        traceback.print_exception(exc, val, tb)
        try:
            self.set_status("Something went wrong. Go back and try again.")
        except (AttributeError, tk.TclError):
            pass

    def _register_views(self, *view_classes: type[BaseView]) -> None:
        for view_cls in view_classes:
            view = view_cls(self.container, self)
            self.views[view_cls.__name__] = view

    # Resize open page, freeze hidden
    def _lay_out(self, view: BaseView) -> None:
        for other in self.views.values():
            if other is not view and other.winfo_manager() and other._follows:
                other._follows = False
                tk.Place.place_configure(other, relwidth=0, relheight=0,
                                         width=other.winfo_width(), height=other.winfo_height())
        if not view._follows:
            view._follows = True
            pad = round(config.PADDING * scaling(self))
            tk.Place.place_configure(view, x=pad, y=pad, relwidth=1, relheight=1,
                                     width=-2 * pad, height=-2 * pad)

    def show_view(self, name: str) -> None:
        view = self.views[name]
        same = self.current_view == name
        back = len(self._trail) > 1 and self._trail[-2] == name
        self._trail = self._trail[:-1] if back else (self._trail + [name])[-12:]

        def change() -> None:
            self.current_view = name
            self._lay_out(view)
            view.on_show()
            self.backdrop.tkraise()
            view.tkraise()
            self.refresh_chrome()

        if same:
            change()
            self.animator.play_entrance(view)
            return
        # Redraw all when logo toggles
        moves = bool(self.header.winfo_manager()) != view.show_header()
        redraw_area(self if moves else self.container, change, entrance=view, back=back, grow=True)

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
            self.avatar.configure(text=self.current_user[:1].upper())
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
            # a rebuild in the middle of a page change would make it stutter
            if changing(self):
                self.after(TASK_POLL_MS, poll)
                return
            error = outcome.get("error")
            # Unknown errors still end loading
            if error is not None and not isinstance(error, SupabaseError):
                traceback.print_exception(error)
                error = SupabaseError("Something went wrong. Try again.")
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
