import time
from datetime import date, datetime, timedelta

import customtkinter as ctk

from app import config
from app.activity import time_mark
from app.assignments import Assignment, Submission
from app.courses import Course
from app.notes import upcoming_reminders
from app.services import (
    SupabaseError, fetch_all_submissions, fetch_assignments, fetch_class_plans, fetch_courses,
    fetch_item_progress,
    fetch_study_assignments, fetch_study_plans, fetch_study_sessions, fetch_study_sets,
    fetch_study_submissions,
)
from app.services.at_once import at_once
from app.study import StudyPlan
from app.study_sets import ItemProgress, StudyAssignment, StudySet, StudySubmission
from app.views.assignment_view import assignment_error_text
from app.views.base_view import BaseView
from app.views.study_common import study_set_error_text
from app.views.study_plan_view import study_error_text
from app.views.study_tabs.focus_tab import MODES, FocusTab, format_clock
from app.views.study_tabs.materials_tab import MaterialsTab
from app.views.study_tabs.plans_tab import PlansTab
from app.views.study_tabs.sets_tab import SetsTab
from app.views.study_tabs.sidebar import StudySidebar
from app.views.study_tabs.today_panel import SIDE_WIDTH, TodayPanel, open_work
from app.widgets import ui
from app.widgets.sticky_notes import NotesBoard
from app.widgets.study_intro import StudyIntro

# Helpers tests import from here
__all__ = ["StudyView", "format_clock", "open_work"]

# Home is Sets for students, Materials for teachers
TABS = ("Sets", "Materials", "Library", "Assigned", "Plans", "Notes", "Focus")
HOMES = ("Sets", "Materials")
# Sidebar rows the other role gets
TEACHER_HIDDEN = {"Sets", "Plans", "Focus", "Mine", "From classes", "To review"}
STUDENT_HIDDEN = {"Materials", "In courses", "Not shared"}
TEACHER_TAGLINE = "Make study sets and plans, then give them to your classes."
STREAK_DAYS = 60
# Minimum pencil time
MIN_LOADING_MS = 350
PLAY_INTRO = True  # Tests switch this off


class StudyView(SetsTab, MaterialsTab, PlansTab, FocusTab, TodayPanel, BaseView):
    _loaded_for: tuple = ()
    _desk_of: tuple | None = None  # Who the desk was filled for

    def build(self) -> None:
        self.back_view = "DashboardView"
        self.is_teacher = False
        self.plans: list[StudyPlan] = []
        self.plans_problem = ""
        self.class_plans: list[StudyPlan] = []  # Teacher's, every course
        self.courses: list[Course] = []
        self.assignments: list[Assignment] = []
        self.submissions: list[Submission] = []
        self.study_sets: list[StudySet] = []
        self.sets_problem = ""
        self.item_progress: list[ItemProgress] = []
        self.study_assignments: list[StudyAssignment] = []
        self.study_submissions: list[StudySubmission] = []
        self.session_days: set[date] = set()
        self._shown_fingerprint: str | None = None
        self._intro: StudyIntro | None = None
        self._load_id = 0
        self._loading_since = 0.0
        self._reveal_after: str | None = None

        self.mode = "Focus"
        self.remaining = float(MODES["Focus"])
        self._deadline: float | None = None  # Countdown end time
        self._timer_after: str | None = None
        self.sessions: dict[date, int] = {}

        # Nav sidebar, title and back
        self.sidebar = StudySidebar(self, self._pick, self._go_back)
        self.sidebar.pack(side="left", fill="y", padx=(0, config.PADDING))
        self.sidebar.pack_propagate(False)
        self.title_label = self.sidebar.title_label
        self.back_btn = self.sidebar.back_btn
        # Stats state, not shown
        self.stats_label = ui.split_label(self)

        self.pencil = ui.loader(self, "Loading your study desk")

        self.desk = ctk.CTkFrame(self, fg_color="transparent")
        self.desk.columnconfigure(0, weight=1)
        self.desk.rowconfigure(0, weight=1)
        self.main = ui.panel(self.desk, strokes=2)
        self.main.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))
        self.side = ui.panel(self.desk, width=SIDE_WIDTH)
        self.side.grid(row=0, column=1, sticky="ns")
        self.side.pack_propagate(False)

        self.tab_area = ctk.CTkFrame(self.main, fg_color="transparent")
        self.tab_area.pack(fill="both", expand=True, padx=(20, 14), pady=16)
        self.tab_frames = {n: ctk.CTkFrame(self.tab_area, fg_color="transparent") for n in TABS}

        self._build_sets(self.tab_frames["Sets"])
        self._build_materials(self.tab_frames["Materials"])
        self._build_plans(self.tab_frames["Plans"])
        self.notes_board = NotesBoard(self.tab_frames["Notes"], self.app.notes_store,
                                      on_saved=self._fill_side)
        self.notes_board.pack(fill="both", expand=True)
        self._build_focus(self.tab_frames["Focus"])
        self._build_side()
        self.tab_frames["Sets"].pack(fill="both", expand=True)
        self.sidebar.select("Sets")
        self._set_role(False)

    # Teachers make material, students study it
    def _set_role(self, is_teacher: bool) -> None:
        self.is_teacher = is_teacher
        self.name = "Materials" if is_teacher else "Study"
        self.title_label.configure(text=self.name)
        self.sidebar.hide(self._hidden)
        self._show_filters()
        self.pencil.set_text("Loading your materials" if is_teacher else "Loading your study desk")
        if self.current_tab in self._hidden:
            self.show_tab(self.home_tab)

    @property
    def _hidden(self) -> set[str]:
        return TEACHER_HIDDEN if self.is_teacher else STUDENT_HIDDEN

    @property
    def home_tab(self) -> str:
        return "Materials" if self.is_teacher else "Sets"

    # Role and courses for pages opened before the desk
    def prime(self, is_teacher: bool, courses: list[Course]) -> None:
        self._set_role(is_teacher)
        if self._desk_of != self._desk_key():
            self._clear_sets()
            self.courses = courses

    def open_for(self, back_view: str, is_teacher: bool, tab: str = "") -> None:
        self.back_view = back_view
        self._loaded_for = ()  # Fetch fresh from dashboard
        self._set_role(is_teacher)
        if tab in TABS:
            self.show_tab(tab)
        self.app.show_view("StudyView")

    def coach_key(self) -> str:
        # No tour while loading
        if self.pencil.winfo_manager() or self._intro is not None:
            return ""
        if self.current_tab in HOMES:
            return f"StudyView:{'teacher' if self.is_teacher else 'student'}"
        return "StudyView:teacher-tools" if self.is_teacher else "StudyView"

    def _desk_key(self) -> tuple:
        return (*self._session_key(), self.is_teacher)

    def _session_key(self) -> tuple:
        session = self.app.session or {}
        return (self.app.current_user, session.get("access_token"))

    def on_show(self) -> None:
        self.app.set_status(self.name)
        self.app.notes_store.use(self.app.current_user or "")
        self.notes_board.render()
        fresh = self._loaded_for == self._session_key()
        keep = bool(self.desk.winfo_manager()) and (fresh or self._desk_of == self._desk_key())
        if keep:
            # Redraw on return
            self._sync_progress_from_set_page()
            # nothing changed since last time, so skip the rebuild
            shown = self._desk_fingerprint()
            if shown != self._shown_fingerprint:
                self._fill_sets()
                self._fill_plans()
                self._fill_side()
                self._show_stats(open_work(self.assignments, self.submissions, self.is_teacher))
                self._shown_fingerprint = shown
        if not (keep and fresh):
            self._load(keep)

    # Everything the desk shows
    def _desk_fingerprint(self) -> str:
        reminders = upcoming_reminders(self.app.notes_store.notes)
        mark = time_mark((*(x.due_at for x in (*self.assignments, *self.study_assignments,
                                               *self.item_progress)),
                          *(n.reminder for n in reminders)))
        return repr((
            self.class_plans, self.courses, mark, [(n.label, n.remind_at) for n in reminders], self.is_teacher, self.study_sets, sorted(map(repr, self.item_progress)),
            self.plans, self.assignments, self.submissions, self.study_assignments,
            self.study_submissions, sorted(map(str, self.session_days)), date.today(),
        ))

    def reload(self) -> None:
        self._loaded_for = ()
        self._load()

    def show_tab(self, name: str) -> None:
        if name in self._hidden:
            name = self.home_tab
        self.sidebar.select(name)
        self._on_tab(TABS.index(name))

    def _pick(self, key: str) -> None:
        if key in TABS:
            self.show_tab(key)
            return
        # Library rows set the filter
        if self.current_tab != "Library":
            self._on_tab(TABS.index("Library"))
        self.sidebar.select(key)
        self.filter_var.set(key)

    @property
    def current_tab(self) -> str:
        return next((n for n, f in self.tab_frames.items() if f.winfo_manager()), "")

    def _on_tab(self, index: int) -> None:
        shown = self.tab_frames[TABS[index]]

        def change() -> None:
            for frame in self.tab_frames.values():
                frame.pack_forget()
            shown.pack(fill="both", expand=True)
            if TABS[index] == "Notes":
                self.notes_board.render()  # Redraw for new reminders

        if self.app.current_view != "StudyView" or not self.desk.winfo_manager():
            change()
        elif self.current_tab != TABS[index]:
            self.app.animator.swap(change)
        if self.app.current_view == "StudyView":
            self.app.set_status(f"{self.name}: {'Home' if TABS[index] in HOMES else TABS[index]}")
            self.app.refresh_chrome()  # Sets tab tour

    def _load(self, keep: bool = False) -> None:
        self._load_id += 1
        load_id = self._load_id
        self._cancel_reveal()
        session = self.app.session
        self._loaded_for = self._session_key()
        if not session or session.get("offline"):
            self.plans, self.courses, self.assignments, self.submissions = [], [], [], []
            self._clear_sets()
            self.plans_problem = ("Log in with a real account to make study plans."
                                  if session else "Log in again to see your study plans.")
            self.sets_problem = ("Log in with a real account to make study sets."
                                 if session else "Log in again to see your study sets.")
            self._fill_all("Log in with a real account to see your work here."
                           if session else "Log in again to see your work.")
            self._reveal()
            return
        # Same person keeps the desk while it refreshes
        if not keep:
            self.desk.pack_forget()
            self.pencil.show(expand=True, pady=(0, 60))
        self._loading_since = time.monotonic()
        token = session["access_token"]
        user_id = self._user_id()
        since = (datetime.now().astimezone() - timedelta(days=STREAK_DAYS)).isoformat()

        def sets_work(url: str, key: str) -> tuple:
            try:
                return (*at_once(
                    lambda: fetch_study_sets(url, key, token),
                    lambda: fetch_item_progress(url, key, token, user_id=user_id),
                    lambda: fetch_study_assignments(url, key, token),
                    lambda: fetch_study_submissions(url, key, token),
                    lambda: fetch_study_sessions(url, key, token, user_id, since)), "")
            except SupabaseError as exc:
                return [], [], [], [], [], study_set_error_text(exc, "load your study sets")

        def plans_work(url: str, key: str) -> tuple:
            try:
                return fetch_study_plans(url, key, token), ""
            except SupabaseError as exc:
                return [], study_error_text(exc, "load your study plans")

        is_teacher = self.is_teacher

        # Sets still load without this table
        def class_work(url: str, key: str) -> list[dict]:
            try:
                return fetch_class_plans(url, key, token) if is_teacher else []
            except SupabaseError:
                return []

        def work() -> tuple:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            plans, courses, assignments, submissions, sets, class_rows = at_once(
                lambda: plans_work(url, key),
                lambda: fetch_courses(url, key, token),
                lambda: fetch_assignments(url, key, token),
                lambda: fetch_all_submissions(url, key, token),
                lambda: sets_work(url, key),
                lambda: class_work(url, key))
            return *plans, courses, assignments, submissions, sets, class_rows

        self.app.run_in_background(
            work, lambda result, error: self._on_loaded(load_id, result, error)
        )

    def _on_loaded(self, load_id: int, result, error: SupabaseError | None) -> None:
        if load_id != self._load_id:
            return
        held = self._held_plans()
        kept = not self.pencil.winfo_manager()
        if error is not None or result is None:
            self.plans, self.courses, self.assignments, self.submissions = held, [], [], []
            self._clear_sets()
            self.plans_problem = study_error_text(error, "load your study plans")
            self.sets_problem = study_set_error_text(error, "load your study sets")
            self._fill_all(assignment_error_text(error, "see your work"))
            self.app.set_status("Couldn't load your work")
            self._loaded_for = ()
            self._desk_of = None
        else:
            (plan_rows, self.plans_problem, course_rows, rows, submission_rows, sets,
             class_rows) = result
            self._take_sets(*sets)
            self.class_plans = [StudyPlan.from_row(r) for r in class_rows]
            self._merge_plans(held, plan_rows)
            self.courses = [Course.from_row(r) for r in course_rows]
            self.assignments = [Assignment.from_row(r) for r in rows]
            self.submissions = [Submission.from_row(r) for r in submission_rows]
            self._desk_of = self._desk_key()
            if kept and self._desk_fingerprint() == self._shown_fingerprint:
                return
            self._fill_all("")
        if kept:
            return
        waited = (time.monotonic() - self._loading_since) * 1000
        if waited >= MIN_LOADING_MS:
            self._reveal()
        else:
            self._reveal_after = self.after(round(MIN_LOADING_MS - waited), self._reveal)

    # Plans only this run knows
    def _held_plans(self) -> list[StudyPlan]:
        return [p for p in self.plans if p.owner and p.owner == str(self._user_id())
                and not p.dropped and not p.id]

    def _merge_plans(self, kept: list[StudyPlan], rows: list[dict]) -> None:
        self.plans = list(kept)
        kept_ids = {p.id for p in kept if p.id}
        for row in rows:
            if str(row.get("id")) in kept_ids:
                continue
            try:
                self.plans.append(StudyPlan.from_row(row))
            except (KeyError, ValueError, TypeError):
                continue  # Skip damaged row
        self.plans.sort(key=lambda p: p.due_date)

    # Plans fetched by the course page
    def adopt_plans(self, rows: list[dict]) -> None:
        loaded = self._loaded_for == self._session_key()
        self._merge_plans(self.plans if loaded else self._held_plans(), rows)

    # Assigned sets from course
    def adopt_work(self, work: list[StudyAssignment], submissions: list[StudySubmission]) -> None:
        ids = {a.id for a in work}
        done = {s.assignment_id for s in self.study_submissions if s.status == "complete"}
        self.study_assignments = sorted(
            [*(a for a in self.study_assignments if a.id not in ids), *work],
            key=lambda a: a.due_at)
        fresh = [s for s in submissions if s.assignment_id in ids - done]
        taken = {s.assignment_id for s in fresh}
        self.study_submissions = [
            *(s for s in self.study_submissions if s.assignment_id not in taken), *fresh]

    def _clear_sets(self) -> None:
        self.study_sets, self.item_progress, self.class_plans = [], [], []
        self.study_assignments, self.study_submissions = [], []
        self.session_days = set()

    def _take_sets(self, set_rows, progress_rows, assignment_rows, submission_rows,
                   session_rows, problem: str) -> None:
        def parse(rows, make) -> list:
            parsed = []
            for row in rows:
                try:
                    parsed.append(make(row))
                except (KeyError, ValueError, TypeError):
                    continue  # Skip damaged row
            return parsed

        self.sets_problem = problem
        self.study_sets = parse(set_rows, StudySet.from_row)
        self.item_progress = parse(progress_rows, ItemProgress.from_row)
        user_id = self._user_id()
        assignments = parse(assignment_rows, StudyAssignment.from_row)
        # Student's own assignments only
        self.study_assignments = assignments if self.is_teacher else [
            a for a in assignments if a.is_for(user_id)]
        self.study_submissions = parse(submission_rows, StudySubmission.from_row)
        self.session_days = set()
        for row in session_rows:
            stamp = row.get("started_at") or row.get("ended_at") if isinstance(row, dict) else None
            try:
                self.session_days.add(datetime.fromisoformat(
                    str(stamp).replace("Z", "+00:00")).astimezone().date())
            except ValueError:
                continue

    def _fill_all(self, work_message: str) -> None:
        self._fill_sets()
        self._fill_plans()
        self._fill_up_next(work_message)
        self._fill_side()
        self._shown_fingerprint = self._desk_fingerprint()

    def _cancel_reveal(self) -> None:
        if self._reveal_after is not None:
            self.after_cancel(self._reveal_after)
            self._reveal_after = None

    def _reveal(self) -> None:
        self._reveal_after = None

        def change() -> None:
            self.pencil.hide()
            if not self.desk.winfo_manager():
                self.desk.pack(fill="both", expand=True)

        self.app.animator.swap(change)
        if self.app.current_view == "StudyView":
            if PLAY_INTRO and not getattr(self.app, "study_intro_played", False):
                self.app.study_intro_played = True  # Once per session
                self._intro = StudyIntro(self, self._intro_done, self.name, TEACHER_TAGLINE) if (
                    self.is_teacher) else StudyIntro(self, self._intro_done)
                self._intro.play()
                return
            self.app.refresh_chrome()  # Tour after desk

    def _intro_done(self) -> None:
        self._intro = None
        if self.app.current_view == "StudyView":
            self.app.refresh_chrome()

    def _go_back(self) -> None:
        self._load_id += 1  # Drop pending loads
        self._cancel_reveal()
        if self.pencil.winfo_manager():
            self._loaded_for = ()  # Reload next time
        self.notes_board.save_now()
        self.app.show_view(self.back_view)
