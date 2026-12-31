import ctypes
import sys
import threading
import time
import tkinter as tk
import traceback
from collections.abc import Callable
from tkinter import messagebox
from typing import Any

import customtkinter as ctk
from customtkinter.windows.widgets.appearance_mode import AppearanceModeTracker
from customtkinter.windows.widgets.scaling import ScalingTracker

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
    ClassPlanView,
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
from app.widgets.coach import WINDOW_ONLY, Coach
from app.widgets.toast import ReminderClock
from app.session_keeper import SessionKeeper
from app.widgets.sketch import (
    Animator, LogoMark, background_of, resolve_color, scaling, sketch,
)
from app.widgets.still import Morph, idle_ms

LOGO_HEIGHT = 54
TASK_POLL_MS = 15
CLICK_FRESH = 0.9  # Seconds a click explains a page
WARM_AFTER_MS = 1500  # Pause before building pages

VIEWS = (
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
    ClassPlanView,
    CreateStudyPlanView,
    CreateStudySetView,
    StudySetView,
    StudyAssignView,
    StudyAnalyticsView,
)
# Likely next pages, likeliest first
WARM = ("CourseView", "StudySetView", "StudyPlanView", "AssignmentView", "CreateStudySetView",
        "CreateStudyPlanView")


# Pages built on first use
class Pages(dict):
    def __init__(self, app: "Application", classes: tuple[type[BaseView], ...]) -> None:
        super().__init__()
        self.app = app
        self.classes = {cls.__name__: cls for cls in classes}

    def __missing__(self, name: str) -> BaseView:
        view = self[name] = self.classes[name](self.app.container, self.app)
        return view

    def known(self, name: str) -> bool:
        return name in self.classes


class Application(ctk.CTk):
    def __init__(self) -> None:
        # Always dark, so rarely check the system theme
        AppearanceModeTracker.update_loop_interval = 60_000
        ScalingTracker.update_loop_interval = 500
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        ctk.ThemeManager.theme["CTkFont"]["family"] = config.FONT_SANS
        super().__init__(fg_color=config.COLOR_BG)
        # Every child fires the window's own bindings, this tag stays quiet
        self.unbind("<Configure>")
        self.bindtags((WINDOW_ONLY, *self.bindtags()))
        self.bind_class(WINDOW_ONLY, "<Configure>", self._update_dimensions_event)
        self.title(config.APP_NAME)
        self._set_icon()
        self.geometry(self._start_size())
        self.minsize(*config.MIN_SIZE)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.current_view: str | None = None
        self.animator = Animator.of(self)
        self.animator.visible = self._on_screen

        self.menu_bar = MenuBar(self)
        self.menu_bar.pack(side="top", fill="x")

        self.header = ctk.CTkFrame(self, fg_color="transparent")
        self.header.pack(side="top", fill="x", padx=config.PADDING * 2, pady=(12, 0))
        self.logo = LogoMark(self.header, height=LOGO_HEIGHT)
        self.logo.pack(side="left")
        self.account_bar = ctk.CTkFrame(self.header, fg_color="transparent")
        self.logout_btn = ui.secondary_button(self.account_bar, "Log out", self.log_out, width=90)
        self.logout_btn.pack(side="right")
        # Profile chip, avatar and name
        self.profile_chip = ctk.CTkFrame(self.account_bar, fg_color=config.COLOR_BLUE_DEEP,
                                         corner_radius=21, height=42, border_width=0,
                                         border_color=config.COLOR_BORDER)
        sketch(self.profile_chip, width=1.2)
        self.profile_chip.pack(side="right", padx=(0, 12))
        self.avatar = ui.Avatar(self.profile_chip)
        self.avatar.pack(side="left", padx=(12, 8), pady=7)
        self.account_label = ui.body_label(self.profile_chip, muted=True)
        self.account_label.pack(side="left", padx=(0, 18))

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
        self._jobs: list[tuple[threading.Thread, Callable[[], None]]] = []
        self._polling = False
        self._clicked: tuple | None = None  # Spot and time
        self._opened: dict[str, tuple] = {}  # Page, origin and spot
        self.bind_all("<ButtonPress-1>", self._note_click, add="+")

        self.views = Pages(self, VIEWS)

        self.coach = Coach(self)
        self.reminders = ReminderClock(self, self.notes_store, self.open_notes)
        self.session_keeper = SessionKeeper(self)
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
        # An error here would close the app
        try:
            traceback.print_exception(exc, val, tb)
        except (AttributeError, OSError, ValueError):
            pass
        try:
            self.set_status("Something went wrong. Go back and try again.")
        except (AttributeError, tk.TclError):
            pass

    # Get likely pages ready while nobody is typing or clicking
    def _warm_pages(self) -> None:
        likely = (self.home_dashboard, *WARM)
        waiting = [n for n in likely if n not in self.views or not self.views[n].winfo_manager()]
        if not waiting or not self.session:
            return
        if idle_ms() >= WARM_AFTER_MS and not self.animator.busy:
            name = waiting[0]
            # Build and layout in separate pauses
            if name not in self.views:
                self.views[name]
            else:
                self._lay_behind(self.views[name])
        self.after(WARM_AFTER_MS // 3, self._warm_pages)

    def _lay_behind(self, view: BaseView) -> None:
        pad = round(config.PADDING * scaling(self))
        tk.Place.place_configure(view, x=pad, y=pad,
                                 width=self.container.winfo_width() - 2 * pad,
                                 height=self.container.winfo_height() - 2 * pad)
        view.lower(self.backdrop)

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

    # Place, face and page colour of an element
    def _spot(self, widget) -> tuple:
        box = (widget.winfo_rootx() - self.winfo_rootx(),
               widget.winfo_rooty() - self.winfo_rooty(),
               widget.winfo_width(), widget.winfo_height())
        page = background_of(widget.master)
        face = widget.cget("fg_color")
        face = page if face == "transparent" else resolve_color(widget, face)
        return box, face, page

    # Remember the card or button under a click
    def _note_click(self, event) -> None:
        self._clicked = None
        widget = event.widget
        while isinstance(widget, tk.Misc) and widget is not self.container:
            if hasattr(widget, "_sketch") and isinstance(widget, ctk.CTkBaseClass):
                # Whole panels aren't buttons
                if widget.winfo_height() < self.container.winfo_height() / 2:
                    self._clicked = (self._spot(widget), time.monotonic())
                return
            widget = widget.master

    # Clicked card grows, Back shrinks it again
    def _morph_for(self, name: str) -> Callable[[], Morph | None] | None:
        size = (self.winfo_width(), self.winfo_height())
        left = self.current_view
        clicked, self._clicked = self._clicked, None
        origin, spot, old_size = self._opened.get(left or "", (None, None, None))
        if not left or left == name:
            return None
        if origin == name:
            del self._opened[left]
            if old_size != size:
                return None
            start = self._spot(self.views[left].morph_target())
            return lambda: self._morph(start, spot)
        if clicked is None or time.monotonic() - clicked[1] > CLICK_FRESH:
            return None
        start = clicked[0]
        self._opened[name] = (left, start, size)
        return lambda: self._morph(start, self._spot(self.views[name].morph_target()))

    def _morph(self, start: tuple, end: tuple) -> Morph:
        return Morph(start[0], end[0], start[1], end[1], start[2], end[2],
                     config.RADIUS_CARD * scaling(self))

    def show_view(self, name: str) -> None:
        view = self.views[name]
        morph = self._morph_for(name)

        def change() -> None:
            self.current_view = name
            self._lay_out(view)
            view.on_show()
            self.backdrop.tkraise()
            view.tkraise()
            self.refresh_chrome()

        self.animator.swap(change, morph)

    # Show header and account bar
    def refresh_chrome(self) -> None:
        view = self.views.get(self.current_view or "")
        wants_header = view is None or view.show_header()
        if wants_header and not self.header.winfo_manager():
            self.header.pack(side="top", fill="x", padx=config.PADDING * 2, pady=(12, 0),
                             before=self.container)
        elif not wants_header and self.header.winfo_manager():
            self.header.pack_forget()
        if self.session and self.current_user:
            self.account_label.configure(text=f"Signed in as {self.current_user}")
            self.avatar.show(self.current_user)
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

    # Teachers land on Dashboard, students on Study
    def enter_home(self, dashboard: str) -> None:
        self.home_dashboard = dashboard
        self.session_keeper.started(self.session or {})
        if dashboard == "TeacherDashboardView":
            self.show_view(dashboard)
        else:
            self.views["StudyView"].open_for(dashboard, False)
        self.after(WARM_AFTER_MS * 2, self._warm_pages)

    def open_notes(self) -> None:
        if not self.session:
            return
        self.deiconify()
        self.lift()
        study = self.views["StudyView"]
        study.open_for(self.home_dashboard, self.home_dashboard == "TeacherDashboardView",
                       tab="Notes")

    def log_out(self) -> None:
        if "StudyView" in self.views:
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

        def finish() -> None:
            error = outcome.get("error")
            # Unknown errors still end loading
            if error is not None and not isinstance(error, SupabaseError):
                traceback.print_exception(error)
                error = SupabaseError("Something went wrong. Try again.")
            on_done(outcome.get("result"), error)

        worker = threading.Thread(target=target, daemon=True)
        worker.start()
        self._jobs.append((worker, finish))
        if not self._polling:
            self._polling = True
            self.after(TASK_POLL_MS, self._poll_jobs)

    # Warning, Tk isn't thread-safe, poll
    def _poll_jobs(self) -> None:
        ready = [job for job in self._jobs if not job[0].is_alive()]
        # New page first, then its data
        if ready and not self.animator.swapping:
            self._jobs = [job for job in self._jobs if job not in ready]
            self.animator.swap(lambda: self._finish_jobs([finish for _worker, finish in ready]))
        self._polling = bool(self._jobs)
        if self._polling:
            self.after(TASK_POLL_MS, self._poll_jobs)

    # One redraw for replies that land together
    def _finish_jobs(self, finishes: list[Callable[[], None]]) -> None:
        for finish in finishes:
            try:
                finish()
            except Exception as exc:
                self.report_callback_exception(type(exc), exc, exc.__traceback__)
        if self.session_keeper.lapsed and self.session:
            self.sign_in_again()

    # Renewal failed, say so
    def sign_in_again(self) -> None:
        self.session_keeper.lapsed = False
        self.log_out()
        home = self.views["HomeView"]
        home.show_step("login")
        home.feedback_label.configure(text="Your sign-in ran out. Log in again to keep going.")
        self.set_status("Signed out")

    def show_about(self) -> None:
        messagebox.showinfo(
            "About", f"{config.APP_NAME}\nVersion {__version__}", parent=self
        )

    def on_close(self) -> None:
        if "StudyView" in self.views:
            self.views["StudyView"].notes_board.save_now()
        self.withdraw()
        self.destroy()

    def destroy(self) -> None:
        # Cancel queued callbacks
        for after_id in self.tk.eval("after info").split():
            self.tk.call("after", "cancel", after_id)
        # One Tk call beats thousands
        self.tk.call("destroy", *self.tk.splitlist(self.tk.call("winfo", "children", ".")))
        super().destroy()
