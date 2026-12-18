"""The study dashboard, opened from the Study tab on either dashboard

Laid out like the course dashboard: tabs on the left (study plans, sticky notes, the focus
timer with the work still to do), and today's study sessions and reminders down the right
"""

import time
from datetime import date, datetime, timedelta

import customtkinter as ctk

from app import config
from app.assignments import Assignment, Submission, format_time
from app.mathtext import plain
from app.courses import Course
from app.notes import format_reminder, upcoming_reminders
from app.services import (
    SupabaseError, fetch_all_submissions, fetch_assignments, fetch_courses, fetch_study_plans,
)
from app.study import KINDS, StudyPlan, missed_sessions, sessions_between
from app.views.assignment_view import assignment_error_text
from app.views.base_view import BaseView
from app.views.study_plan_view import study_error_text
from app.widgets import ui
from app.widgets.diagram_pad import DiagramPad
from app.widgets.focus_ring import FocusRing
from app.widgets.sketch import TabBar, sketch
from app.widgets.sticky_notes import NotesBoard

TABS = ("Plans", "Notes", "Focus", "Diagrams")
MODES = {"Focus": 25 * 60, "Break": 5 * 60}
UP_NEXT_LIMIT = 8
SIDE_WIDTH = 300
PLAN_COLUMNS = 3
PLAN_CARD_SIZE = (214, 136)
SIDE_REMINDERS = 3
# the pencil gets to write at least this much before the desk replaces it, or a fast load
# just flickers it on and off
MIN_LOADING_MS = 1100


def open_work(
    assignments: list[Assignment], submissions: list[Submission], is_teacher: bool,
    now: datetime | None = None,
) -> list[tuple[Assignment, bool]]:
    """(assignment, overdue) for everything still to do: late work first, then by due date.
    A student's handed-in work is done; a teacher sees every assignment that isn't past due"""
    now = now or datetime.now().astimezone()
    handed_in = {s.assignment_id for s in submissions}
    if is_teacher:
        todo = [a for a in assignments if a.due_at >= now]
    else:
        todo = [a for a in assignments if a.id not in handed_in]
    late = sorted((a for a in todo if a.due_at < now), key=lambda a: a.due_at)
    ahead = sorted((a for a in todo if a.due_at >= now), key=lambda a: a.due_at)
    return [(a, True) for a in late] + [(a, False) for a in ahead]


def format_clock(seconds: float) -> str:
    seconds = max(0, round(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class StudyView(BaseView):
    _loaded_for: tuple = ()

    def build(self) -> None:
        self.back_view = "DashboardView"
        self.is_teacher = False
        self.plans: list[StudyPlan] = []
        self.plans_problem = ""
        self.courses: list[Course] = []
        self.assignments: list[Assignment] = []
        self.submissions: list[Submission] = []
        self._load_id = 0
        self._loading_since = 0.0
        self._reveal_after: str | None = None

        self.mode = "Focus"
        self.remaining = float(MODES["Focus"])
        self._deadline: float | None = None  # monotonic time the running countdown ends
        self._timer_after: str | None = None
        self.sessions: dict[date, int] = {}

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 10))
        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left")
        self.title_label = ui.title_label(titles, "Study")
        self.title_label.pack(anchor="w")
        self.stats_label = ui.body_label(titles, muted=True)
        self.stats_label.pack(anchor="w")
        self.back_btn = ui.secondary_button(header, "Back", self._go_back, width=90)
        self.back_btn.pack(side="right", anchor="n")

        self.pencil = ui.loader(self, "Getting your desk ready")

        self.desk = ctk.CTkFrame(self, fg_color="transparent")
        self.desk.columnconfigure(0, weight=1)
        self.desk.rowconfigure(0, weight=1)
        self.main = ui.panel(self.desk, strokes=2)
        self.main.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))
        self.side = ui.panel(self.desk, width=SIDE_WIDTH)
        self.side.grid(row=0, column=1, sticky="ns")
        self.side.pack_propagate(False)

        tab_shell = ui.panel(self.main, radius=26)
        tab_shell.pack(anchor="w", padx=18, pady=(16, 10))
        self.tab_bar = TabBar(tab_shell, TABS, self._on_tab)
        self.tab_bar.pack(padx=(22, 16), pady=(10, 12))
        self.tab_area = ctk.CTkFrame(self.main, fg_color="transparent")
        self.tab_area.pack(fill="both", expand=True, padx=(20, 14), pady=(0, 16))
        self.tab_frames = {n: ctk.CTkFrame(self.tab_area, fg_color="transparent") for n in TABS}

        self._build_plans(self.tab_frames["Plans"])
        self.notes_board = NotesBoard(self.tab_frames["Notes"], self.app.notes_store,
                                      on_saved=self._fill_side)
        self.notes_board.pack(fill="both", expand=True)
        self._build_focus(self.tab_frames["Focus"])
        self.diagram_pad = DiagramPad(self.tab_frames["Diagrams"])
        self.diagram_pad.pack(fill="both", expand=True)
        self._build_side()
        self.tab_frames["Plans"].pack(fill="both", expand=True)

    # plans tab

    def _build_plans(self, tab) -> None:
        bar = ctk.CTkFrame(tab, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 8))
        ui.heading_label(bar, "Your study plans").pack(side="left")
        self.new_plan_btn = ui.primary_button(bar, "New plan", self.new_plan)
        self.new_plan_btn.pack(side="right")
        self.plans_message = ui.error_label(tab, wraplength=600)
        self.plans_grid = ui.scrollable(tab)
        self.plans_empty = ui.EmptyState(tab, config.GRAD_CAP_FILE, "New plan", self.new_plan)
        self.plan_cards: dict[str, ctk.CTkFrame] = {}

    def new_plan(self) -> None:
        self.app.views["CreateStudyPlanView"].open_for(self.courses, back_view="StudyView")

    def _fill_plans(self) -> None:
        for child in self.plans_grid.winfo_children():
            child.destroy()
        self.plan_cards = {}
        self.plans_message.configure(text=self.plans_problem)
        empty = "" if self.plans or self.plans_problem else (
            "No study plans yet. Pick a test or project and its date, say what it covers, and "
            "you'll get a roadmap, flashcards, a practice test and Learn mode, all made from "
            "your course materials."
        )
        ui.show_body(self.plans_grid._parent_frame, self.plans_empty, empty, self.plans_message)
        if self.plans_problem and not self.plans:
            self.plans_grid._parent_frame.pack_forget()
        for index, plan in enumerate(self.plans):
            card = self._plan_card(plan)
            row, column = divmod(index, PLAN_COLUMNS)
            card.grid(row=row, column=column, padx=(0, config.PADDING),
                      pady=(0, config.PADDING), sticky="nw")
            self.plan_cards[plan.id or str(index)] = card

    def _plan_card(self, plan: StudyPlan) -> ctk.CTkFrame:
        width, height = PLAN_CARD_SIZE
        card = ctk.CTkFrame(self.plans_grid, width=width, height=height, fg_color="transparent",
                            corner_radius=config.RADIUS_CARD, border_width=0,
                            border_color=config.COLOR_BORDER, cursor="hand2")
        sketch(card, width=1.4, hover=True, hover_color=config.COLOR_ACCENT)
        card.pack_propagate(False)
        left = plan.days_left()
        tone = config.COLOR_ERROR if left < 0 else (
            config.COLOR_ACCENT if left <= 3 else config.COLOR_ACCENT_SOFT)
        kind = KINDS.get(plan.kind, "Test")
        meta = f"{kind} · {plan.course_title}" if plan.course_title else kind
        widgets = [
            ctk.CTkLabel(card, text=meta, font=config.FONT_SMALL,
                         text_color=config.COLOR_TEXT_MUTED, anchor="w", height=16),
            ctk.CTkLabel(card, text=plan.title, font=config.FONT_CARD_TITLE,
                         text_color=config.COLOR_TEXT, anchor="w", justify="left",
                         wraplength=width - 36),
            ctk.CTkLabel(card, text=plan.due_text(), font=config.FONT_BODY, text_color=tone,
                         anchor="w", height=20),
        ]
        widgets[0].pack(anchor="w", padx=18, pady=(14, 0))
        widgets[1].pack(anchor="w", padx=18)
        widgets[2].pack(anchor="w", padx=18)
        bar = ctk.CTkProgressBar(card, height=6, fg_color=config.COLOR_SURFACE_ALT,
                                 progress_color=config.COLOR_ACCENT, width=width - 36)
        bar.set(plan.percent_done() / 100)
        bar.pack(side="bottom", anchor="w", padx=18, pady=(0, 16))
        widgets.append(bar)
        for widget in [card, *widgets]:
            widget.bind("<Button-1>", lambda _e, p=plan: self.open_plan(p), add="+")
        return card

    def open_plan(self, plan: StudyPlan, mode: str = "") -> None:
        self.app.views["StudyPlanView"].open_for(plan, back_view="StudyView", mode=mode)

    # focus tab: the timer and the assignments still to do

    def _build_focus(self, tab) -> None:
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(0, weight=1)
        timer = self.timer_panel = ctk.CTkFrame(tab, fg_color="transparent")
        timer.grid(row=0, column=0, sticky="n", padx=(0, config.PADDING))
        ui.body_label(timer, "One thing at a time, then a short break.", muted=True,
                      font=config.FONT_SMALL).pack(anchor="w")
        self.ring = FocusRing(timer, size=200)
        self.ring.pack(pady=(8, 6))
        modes = ctk.CTkFrame(timer, fg_color="transparent")
        modes.pack(pady=(0, 6))
        self.mode_buttons = {}
        for name, seconds in MODES.items():
            button = ui.link_button(modes, f"{name} {seconds // 60}",
                                    lambda n=name: self.set_mode(n))
            button.pack(side="left", padx=4)
            self.mode_buttons[name] = button
        controls = ctk.CTkFrame(timer, fg_color="transparent")
        controls.pack(pady=(0, 6))
        self.start_btn = ui.primary_button(controls, "Start", self.toggle_timer, width=100)
        self.start_btn.pack(side="left", padx=(0, 8))
        self.reset_btn = ui.secondary_button(controls, "Reset", self.reset_timer, width=90)
        self.reset_btn.pack(side="left")
        self.sessions_label = ui.body_label(timer, muted=True, font=config.FONT_SMALL)
        self.sessions_label.pack(pady=(4, 0))

        work = self.up_next_panel = ui.panel(tab)
        work.grid(row=0, column=1, sticky="nsew")
        ui.heading_label(work, "Up next").pack(anchor="w", padx=18, pady=(10, 0))
        self.up_next_message = ui.body_label(work, muted=True, wraplength=380)
        self.up_next_message.pack(anchor="w", padx=18)
        self.up_next_list = ui.scrollable(work)
        self.up_next_buttons: dict[str, ctk.CTkFrame] = {}
        self.assigned_icon = ui.assignment_icon((24, 28))
        self.overdue_icon = ui.assignment_icon((24, 28), overdue=True)
        self._show_timer()

    # side panel: today's sessions and upcoming reminders

    def _build_side(self) -> None:
        ctk.CTkLabel(self.side, text="Today", font=config.FONT_TITLE,
                     text_color=config.COLOR_TEXT).pack(anchor="w", padx=18, pady=(10, 0))
        self.next_due_label = ctk.CTkLabel(self.side, text="", font=config.FONT_BODY,
                                           text_color=config.COLOR_ACCENT_SOFT, anchor="w",
                                           justify="left", wraplength=SIDE_WIDTH - 40)
        self.next_due_label.pack(anchor="w", padx=18)
        self.side_list = ui.scrollable(self.side)
        self.side_list.pack(fill="both", expand=True, padx=(6, 4), pady=(6, 10))
        self.session_boxes: dict[tuple[str, int], ctk.CTkCheckBox] = {}

    def _fill_side(self) -> None:
        for child in self.side_list.winfo_children():
            child.destroy()
        self.session_boxes = {}
        today = date.today()
        running = [p for p in self.plans if p.due_date >= today]
        if running:
            soonest = min(running, key=lambda p: p.due_date)
            self.next_due_label.configure(text=f"{soonest.title}: {soonest.due_text().lower()}")
        else:
            self.next_due_label.configure(text="")

        def section(title: str, color: str = config.COLOR_TEXT) -> None:
            ctk.CTkLabel(self.side_list, text=title, font=config.FONT_CARD_TITLE,
                         text_color=color, anchor="w").pack(anchor="w", padx=6, pady=(6, 0))

        section("Study sessions")
        todays = sessions_between(self.plans, today, today)
        if not todays:
            ui.body_label(self.side_list, "Nothing planned today." if self.plans
                          else "Make a study plan and its sessions show up here.",
                          muted=True, font=config.FONT_SMALL, wraplength=SIDE_WIDTH - 50).pack(
                anchor="w", padx=8)
        for event in todays:
            self._session_row(event)
        missed = missed_sessions(self.plans, today)[:4]
        if missed:
            section("Catch up", config.COLOR_ERROR)
            for event in missed:
                self._session_row(event, with_date=True)

        section("Reminders")
        self.app.notes_store.use(self.app.current_user or "")
        coming = upcoming_reminders(self.app.notes_store.notes)[:SIDE_REMINDERS]
        if not coming:
            ui.body_label(self.side_list, "No reminders set. Add one to any note.", muted=True,
                          font=config.FONT_SMALL).pack(anchor="w", padx=8)
        for note in coming:
            row = ctk.CTkFrame(self.side_list, fg_color="transparent", corner_radius=10,
                               cursor="hand2")
            row.pack(fill="x", pady=1)
            labels = [
                ctk.CTkLabel(row, text=f"⏰ {note.label}", font=config.FONT_BODY, anchor="w",
                             text_color=config.COLOR_TEXT, height=20),
                ctk.CTkLabel(row, text=format_reminder(note.reminder), font=config.FONT_SMALL,
                             anchor="w", text_color=config.COLOR_ACCENT_SOFT, height=16),
            ]
            for label in labels:
                label.pack(anchor="w", padx=6)
            for widget in (row, *labels):
                widget.bind("<Button-1>", lambda _e: self.show_tab("Notes"), add="+")

    def _session_row(self, event, with_date: bool = False) -> None:
        plan, index, session = event.plan, event.index, event.session
        row = ctk.CTkFrame(self.side_list, fg_color="transparent")
        row.pack(fill="x", pady=2)
        var = ctk.BooleanVar(value=index in plan.done_sessions)
        box = ctk.CTkCheckBox(
            row, text="", variable=var, width=24, checkbox_width=20, checkbox_height=20,
            corner_radius=6, border_width=2, fg_color=config.COLOR_ACCENT,
            hover_color=config.COLOR_ACCENT_SOFT, border_color=config.COLOR_BORDER,
            checkmark_color=config.COLOR_ON_ACCENT,
            command=lambda: self.set_session_done(plan, index, var.get()),
        )
        box.pack(side="left", anchor="n", padx=(4, 6), pady=2)
        texts = ctk.CTkFrame(row, fg_color="transparent", cursor="hand2")
        texts.pack(side="left", fill="x", expand=True)
        when = f"{session.day:%a %b} {session.day.day} · " if with_date else ""
        labels = [
            ctk.CTkLabel(texts, text=plain(session.title), font=config.FONT_BODY, anchor="w",
                         justify="left", text_color=config.COLOR_TEXT, height=20,
                         wraplength=SIDE_WIDTH - 90),
            ctk.CTkLabel(texts, text=f"{when}{plan.title} · {plan.minutes} min",
                         font=config.FONT_SMALL, anchor="w", text_color=config.COLOR_ACCENT_SOFT,
                         height=16),
        ]
        for label in labels:
            label.pack(anchor="w")
        for widget in (texts, *labels):
            widget.bind("<Button-1>", lambda _e: self.open_plan(plan, session.mode), add="+")
        self.session_boxes[(plan.id, index)] = box

    def set_session_done(self, plan: StudyPlan, index: int, done: bool) -> None:
        plan_view = self.app.views["StudyPlanView"]
        plan_view.plan = plan
        plan.set_session_done(index, done)
        plan_view.save_progress()
        self._fill_side()
        self._fill_plans()

    # opening and loading

    def open_for(self, back_view: str, is_teacher: bool, tab: str = "") -> None:
        self.back_view = back_view
        self.is_teacher = is_teacher
        self._loaded_for = ()  # coming in from a dashboard always fetches fresh
        if tab:
            self.show_tab(tab)
        self.app.show_view("StudyView")

    def coach_key(self) -> str:
        # no tour over the pencil: it would point at a desk that isn't there yet
        return "" if self.pencil.winfo_manager() else "StudyView"

    def _session_key(self) -> tuple:
        session = self.app.session or {}
        return (self.app.current_user, session.get("access_token"))

    def on_show(self) -> None:
        self.app.set_status("Study")
        self.app.notes_store.use(self.app.current_user or "")
        self.notes_board.render()
        if self.desk.winfo_manager() and self._loaded_for == self._session_key():
            # back from a plan or the form: what's here is current, just redraw it
            self._fill_plans()
            self._fill_side()
            return
        self._load()

    def reload(self) -> None:
        self._loaded_for = ()
        self._load()

    def show_tab(self, name: str) -> None:
        index = TABS.index(name)
        if self.tab_bar.selected != index:
            self.tab_bar.select(index)
        else:
            self._on_tab(index)

    @property
    def current_tab(self) -> str:
        return next((n for n, f in self.tab_frames.items() if f.winfo_manager()), "")

    def _on_tab(self, index: int) -> None:
        for frame in self.tab_frames.values():
            frame.pack_forget()
        shown = self.tab_frames[TABS[index]]
        shown.pack(fill="both", expand=True)
        if TABS[index] == "Notes":
            self.notes_board.render()  # a reminder may have fired since it was drawn
        if self.app.current_view == "StudyView":
            self.app.animator.play_entrance(shown)
            self.app.set_status(f"Study: {TABS[index]}")

    def _load(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        self._cancel_reveal()
        session = self.app.session
        self._loaded_for = self._session_key()
        if not session or session.get("offline"):
            self.plans, self.courses, self.assignments, self.submissions = [], [], [], []
            self.plans_problem = ("Log in with a real account to make study plans."
                                  if session else "Log in again to see your study plans.")
            self._fill_all("Log in with a real account to see your work here."
                           if session else "Log in again to see your work.")
            self._reveal()
            return
        self.desk.pack_forget()
        self.pencil.show(expand=True, pady=(0, 60))
        self._loading_since = time.monotonic()
        token = session["access_token"]

        def work() -> tuple:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            try:
                plans, problem = fetch_study_plans(url, key, token), ""
            except SupabaseError as exc:
                plans, problem = [], study_error_text(exc, "load your study plans")
            return (plans, problem, fetch_courses(url, key, token),
                    fetch_assignments(url, key, token), fetch_all_submissions(url, key, token))

        self.app.run_in_background(
            work, lambda result, error: self._on_loaded(load_id, result, error)
        )

    def _on_loaded(self, load_id: int, result, error: SupabaseError | None) -> None:
        if load_id != self._load_id:
            return
        if error is not None or result is None:
            self.plans, self.courses, self.assignments, self.submissions = [], [], [], []
            self.plans_problem = study_error_text(error, "load your study plans")
            self._fill_all(assignment_error_text(error, "see your work"))
            self.app.set_status("Could not load your work")
            self._loaded_for = ()
        else:
            plan_rows, self.plans_problem, course_rows, rows, submission_rows = result
            self.plans = []
            for row in plan_rows:
                try:
                    self.plans.append(StudyPlan.from_row(row))
                except (KeyError, ValueError, TypeError):
                    continue  # one damaged row shouldn't hide the rest
            self.courses = [Course.from_row(r) for r in course_rows]
            self.assignments = [Assignment.from_row(r) for r in rows]
            self.submissions = [Submission.from_row(r) for r in submission_rows]
            self._fill_all("")
        waited = (time.monotonic() - self._loading_since) * 1000
        if waited >= MIN_LOADING_MS:
            self._reveal()
        else:
            self._reveal_after = self.after(round(MIN_LOADING_MS - waited), self._reveal)

    def _fill_all(self, work_message: str) -> None:
        self._fill_plans()
        self._fill_up_next(work_message)
        self._fill_side()

    def _cancel_reveal(self) -> None:
        if self._reveal_after is not None:
            self.after_cancel(self._reveal_after)
            self._reveal_after = None

    def _reveal(self) -> None:
        self._reveal_after = None
        self.pencil.hide()
        if not self.desk.winfo_manager():
            self.desk.pack(fill="both", expand=True)
        if self.app.current_view == "StudyView":
            self.app.animator.play_entrance(self.desk)
            self.app.refresh_chrome()  # the tour waits for the desk, not the pencil

    def _go_back(self) -> None:
        self._load_id += 1  # anything still loading is for a screen nobody is looking at
        self._cancel_reveal()
        if self.pencil.winfo_manager():
            self._loaded_for = ()  # never finished, so load again next time
        self.notes_board.save_now()
        self.app.show_view(self.back_view)

    # the work list

    def _fill_up_next(self, message: str) -> None:
        for child in self.up_next_list.winfo_children():
            child.destroy()
        self.up_next_buttons = {}
        items = [] if message else open_work(self.assignments, self.submissions, self.is_teacher)
        if not message and not items:
            message = ("Nothing due coming up. A good time to plan the next unit."
                       if self.is_teacher else "Nothing left to hand in. Nice work.")
        self.up_next_message.configure(text=message)
        # an empty scrollable frame still shows a scrollbar, so it goes away when there's nothing
        outer = self.up_next_list._parent_frame
        if items:
            outer.pack(fill="both", expand=True, padx=(8, 4), pady=(4, 10))
        else:
            outer.pack_forget()
        for assignment, late in items[:UP_NEXT_LIMIT]:
            self._add_row(assignment, late)
        self._show_stats(items)

    def _add_row(self, assignment: Assignment, late: bool) -> None:
        row = ctk.CTkFrame(self.up_next_list, fg_color="transparent", corner_radius=10)
        row.pack(fill="x", pady=2)
        icon = ctk.CTkLabel(row, text="", image=self.overdue_icon if late else self.assigned_icon)
        icon.pack(side="left", padx=(6, 12))
        texts = ctk.CTkFrame(row, fg_color="transparent")
        texts.pack(side="left", fill="x", expand=True)
        title = ctk.CTkLabel(texts, text=assignment.title, font=config.FONT_BODY, anchor="w",
                             text_color=config.COLOR_ERROR if late else config.COLOR_TEXT,
                             height=22)
        title.pack(anchor="w")
        due = assignment.due_at.astimezone()
        when = f"{'Was due' if late else 'Due'} {due:%a %b} {due.day}, {format_time(due)}"
        detail = "  ·  ".join(p for p in (assignment.course_title, when) if p)
        line = ctk.CTkLabel(texts, text=detail, font=config.FONT_SMALL, anchor="w",
                            text_color=config.COLOR_TEXT_MUTED, height=16)
        line.pack(anchor="w")
        for widget in (row, icon, texts, title, line):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _e, a=assignment: self._open_assignment(a))
            widget.bind("<Enter>", lambda _e, r=row: r.configure(fg_color=config.COLOR_HOVER))
            widget.bind("<Leave>", lambda _e, r=row: r.configure(fg_color="transparent"))
        self.up_next_buttons[assignment.id] = row

    def _show_stats(self, items: list[tuple[Assignment, bool]]) -> None:
        today = date.today()
        week_end = datetime.now().astimezone() + timedelta(days=7)
        late = sum(1 for _a, overdue in items if overdue)
        this_week = sum(1 for a, overdue in items if not overdue and a.due_at <= week_end)
        sessions_today = len(sessions_between(self.plans, today, today))
        focus = self.sessions.get(today, 0)
        parts = [f"{this_week} due this week"]
        if late:
            parts.append(f"{late} overdue")
        if self.plans:
            parts.append(f"{sessions_today} study session{'' if sessions_today == 1 else 's'} "
                         "today")
        parts.append(f"{focus} focus session{'' if focus == 1 else 's'} done")
        self.stats_label.configure(text="  ·  ".join(parts))

    def _open_assignment(self, assignment: Assignment) -> None:
        course = next((c for c in self.courses if c.id == assignment.course_id), None) or Course(
            title=assignment.course_title, description="", id=assignment.course_id
        )
        self.app.views["AssignmentView"].open_for(
            assignment, course, self.is_teacher, back_view="StudyView"
        )

    # the timer

    def set_mode(self, mode: str) -> None:
        self._pause()
        self.mode = mode
        self.remaining = float(MODES[mode])
        self._show_timer()

    def toggle_timer(self) -> None:
        if self._deadline is None:
            self._deadline = time.monotonic() + self.remaining
            self._tick()
        else:
            self._pause()
        self._show_timer()

    def reset_timer(self) -> None:
        self.set_mode(self.mode)

    def _pause(self) -> None:
        if self._deadline is not None:
            self.remaining = max(0.0, self._deadline - time.monotonic())
            self._deadline = None
        if self._timer_after is not None:
            self.after_cancel(self._timer_after)
            self._timer_after = None

    def _tick(self) -> None:
        self._timer_after = None
        if self._deadline is None:
            return
        self.remaining = max(0.0, self._deadline - time.monotonic())
        if self.remaining <= 0:
            self._finish()
            return
        self._show_timer()
        # wake just after the next whole second, so the clock never skips one
        self._timer_after = self.after(int((self.remaining % 1) * 1000) + 20, self._tick)

    def _finish(self) -> None:
        self._deadline = None
        if self.mode == "Focus":
            today = date.today()
            self.sessions[today] = self.sessions.get(today, 0) + 1
            self.app.set_status("Focus session done. Take a break.")
            next_mode = "Break"
        else:
            self.app.set_status("Break's over. Ready for another one?")
            next_mode = "Focus"
        self.bell()
        self.set_mode(next_mode)
        self._show_stats(open_work(self.assignments, self.submissions, self.is_teacher))

    def _show_timer(self) -> None:
        running = self._deadline is not None
        if running:
            caption = "focusing" if self.mode == "Focus" else "on a break"
        else:
            caption = "paused" if self.remaining < MODES[self.mode] else "ready"
        self.ring.set(self.remaining / MODES[self.mode], format_clock(self.remaining), caption)
        self.start_btn.configure(text="Pause" if running else "Start")
        for name, button in self.mode_buttons.items():
            button.configure(text_color=config.COLOR_ACCENT if name == self.mode
                             else config.COLOR_TEXT_MUTED)
        done = self.sessions.get(date.today(), 0)
        self.sessions_label.configure(
            text=f"{done} focus session{'' if done == 1 else 's'} today"
        )
