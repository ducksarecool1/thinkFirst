from collections import Counter
from datetime import date, datetime, timedelta

import customtkinter as ctk

from app import config, settings
from app.assignments import Assignment, Submission, format_due, format_time
from app.courses import Course
from app.mathtext import plain
from app.notes import format_reminder, upcoming_reminders
from app.study import StudyPlan, missed_sessions, sessions_between
from app.study_sets import due_for_review, study_streak
from app.widgets import ui
from app.widgets.cross_off import CrossOff
from app.widgets.sketch import sketch_toggle

SIDE_WIDTH = 270
SIDE_REVIEW_SETS = 4
UP_NEXT_LIMIT = 8
SIDE_REMINDERS = 3
SIDE_ASSIGNED = 5
CROSSED_MS = 450  # Hold before the list refills


# Open work, late first
def open_work(
    assignments: list[Assignment], submissions: list[Submission], is_teacher: bool,
    now: datetime | None = None,
) -> list[tuple[Assignment, bool]]:
    now = now or datetime.now().astimezone()
    handed_in = {s.assignment_id for s in submissions}
    if is_teacher:
        todo = [a for a in assignments if a.due_at >= now]
    else:
        todo = [a for a in assignments if a.id not in handed_in]
    late = sorted((a for a in todo if a.due_at < now), key=lambda a: a.due_at)
    ahead = sorted((a for a in todo if a.due_at >= now), key=lambda a: a.due_at)
    return [(a, True) for a in late] + [(a, False) for a in ahead]


class TodayPanel:

    def _build_side(self) -> None:
        self.side_title = ctk.CTkLabel(self.side, text="Today", font=config.FONT_TITLE,
                                       text_color=config.COLOR_TEXT)
        self.side_title.pack(anchor="w", padx=18, pady=(10, 0))
        self.next_due_label = ctk.CTkLabel(self.side, text="", font=config.FONT_BODY,
                                           text_color=config.COLOR_ACCENT_SOFT, anchor="w",
                                           justify="left", wraplength=SIDE_WIDTH - 40)
        self.next_due_label.pack(anchor="w", padx=18)
        self.side_list = ui.scrollable(self.side)
        self.side_list.pack(fill="both", expand=True, padx=8, pady=(6, 14))
        self.side_fill = ui.fill_under(self.side_list, "timer", "Ready to start?",
                                       [("Start a timer", lambda: self.show_tab("Focus"))],
                                       size=64, wrap=SIDE_WIDTH - 50)
        self.session_boxes: dict[tuple[str, int], ctk.CTkCheckBox] = {}

    def _fill_side(self) -> None:
        for child in self.side_list.winfo_children():
            child.destroy()
        self.session_boxes = {}
        self.side_title.configure(text="Coming Up" if self.is_teacher else "Today")
        if self.is_teacher:
            self.next_due_label.pack_forget()
            self.side_fill.set("clipboard", "")
            self._side_due_next()
            self._side_reminders()
            return
        self.next_due_label.pack(anchor="w", padx=18, after=self.side_title)
        today = date.today()
        plans = self.plans
        self.side_fill.set("timer", "Ready to start?",
                           [("Start a timer", lambda: self.show_tab("Focus"))])
        running = [p for p in plans if p.due_date >= today]
        if running:
            soonest = min(running, key=lambda p: p.due_date)
            self.next_due_label.configure(text=f"{soonest.title}: {soonest.due_text().lower()}")
        else:
            self.next_due_label.configure(text="")

        self._side_section("Due for Review")
        now = datetime.now().astimezone()
        waiting = Counter(p.set_id for p in due_for_review(self.item_progress, now))
        by_id = {s.id: s for s in self.study_sets}
        shown = [(by_id[i], n) for i, n in waiting.most_common() if i in by_id]
        if not shown:
            ui.body_label(self.side_list, "All caught up. Cards come back here when it's time to"
                                          " see them again." if self.study_sets else
                          "Make a study set and the cards to review show up here.",
                          muted=True, font=config.FONT_SMALL, wraplength=SIDE_WIDTH - 50).pack(
                anchor="w", padx=8)
        else:
            ui.body_label(self.side_list, "It's time to see these cards again, before you forget "
                                          "them.", muted=True, font=config.FONT_SMALL,
                          wraplength=SIDE_WIDTH - 50).pack(anchor="w", padx=8)
        for study_set, count in shown[:SIDE_REVIEW_SETS]:
            row = ctk.CTkFrame(self.side_list, fg_color="transparent", corner_radius=10,
                               cursor="hand2")
            row.pack(fill="x", pady=1)
            labels = [
                ctk.CTkLabel(row, text=study_set.title, font=config.FONT_BODY, anchor="w",
                             text_color=config.COLOR_TEXT, height=20),
                ctk.CTkLabel(row, text=f"{count} card{'' if count == 1 else 's'} to review",
                             font=config.FONT_SMALL, anchor="w",
                             text_color=config.COLOR_ACCENT_SOFT, height=16),
            ]
            for label in labels:
                label.pack(anchor="w", padx=6)
            for widget in (row, *labels):
                widget.bind("<Button-1>", lambda _e, s=study_set: self.open_set(s, "flashcards"),
                            add="+")

        self._side_section("Study Sessions")
        todays = sessions_between(plans, today, today)
        if not todays:
            ui.body_label(self.side_list, "Nothing planned today." if self.plans
                          else "Make a study plan and its sessions show up here.",
                          muted=True, font=config.FONT_SMALL, wraplength=SIDE_WIDTH - 50).pack(
                anchor="w", padx=8)
        for event in todays:
            self._session_row(event)
        missed = missed_sessions(plans, today)[:4]
        if missed:
            self._side_section("Catch Up", config.COLOR_ERROR)
            for event in missed:
                self._session_row(event, with_date=True)

        self._side_reminders()

    def _side_section(self, title: str, color: str = config.COLOR_TEXT) -> None:
        ctk.CTkLabel(self.side_list, text=title, font=config.FONT_CARD_TITLE,
                     text_color=color, anchor="w").pack(anchor="w", padx=6, pady=(6, 0))

    # Sets still out with a class
    def _side_due_next(self) -> None:
        self._side_section("Assigned Sets")
        coming = self.due_next()[:SIDE_ASSIGNED]
        if not coming:
            ui.body_label(self.side_list, "Assign a set and its due date shows up here.",
                          muted=True, font=config.FONT_SMALL, wraplength=SIDE_WIDTH - 50).pack(
                anchor="w", padx=8)
        for a in coming:
            row = ctk.CTkFrame(self.side_list, fg_color="transparent", corner_radius=10,
                               cursor="hand2")
            row.pack(fill="x", pady=1)
            labels = [
                ctk.CTkLabel(row, text=ui.clip(a.title, 28), font=config.FONT_BODY, anchor="w",
                             text_color=config.COLOR_TEXT, height=20),
                ctk.CTkLabel(row, text=f"Due {format_due(a.due_at)}", font=config.FONT_SMALL,
                             anchor="w", text_color=config.COLOR_ACCENT_SOFT, height=16),
                ui.SplitLabel(row, text=ui.SEPARATOR.join(
                    t for t in (ui.clip(a.course_title, 18), self.finished_text(a)) if t),
                    font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED, height=16),
            ]
            for label in labels:
                label.pack(anchor="w", padx=6)
            for widget in (row, *labels):
                widget.bind("<Button-1>", lambda _e, x=a: self.open_assignment(x), add="+")

    def _side_reminders(self) -> None:
        self._side_section("Reminders")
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
                ctk.CTkLabel(row, text=note.label, font=config.FONT_BODY, anchor="w",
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
            command=lambda: self._tick_session(plan, index, var.get(), title),
        )
        sketch_toggle(box)
        box.pack(side="left", anchor="n", padx=(4, 6), pady=2)
        texts = ctk.CTkFrame(row, fg_color="transparent", cursor="hand2")
        texts.pack(side="left", fill="x", expand=True)
        when = f"{session.day:%a %b} {session.day.day}  |  " if with_date else ""
        title = CrossOff(texts, plain(session.title), SIDE_WIDTH - 90, done=var.get())
        labels = [
            title,
            ui.SplitLabel(texts, text=f"{when}{plan.title}  |  {plan.minutes} min",
                         font=config.FONT_SMALL, anchor="w", text_color=config.COLOR_ACCENT_SOFT,
                         height=16),
        ]
        for label in labels:
            label.pack(anchor="w")
        for widget in (texts, *labels):
            widget.bind("<Button-1>", lambda _e: self.open_plan(plan, level=index), add="+")
        self.session_boxes[(plan.id, index)] = box

    # Save first, then cross it off
    def _tick_session(self, plan: StudyPlan, index: int, done: bool, title: CrossOff) -> None:
        self._save_session(plan, index, done)
        if done and settings.current.animations:
            title.cross(lambda: self.after(CROSSED_MS, self._refill_sessions))
        else:
            self._refill_sessions()

    def _save_session(self, plan: StudyPlan, index: int, done: bool) -> None:
        plan_view = self.app.views["StudyPlanView"]
        plan_view.plan = plan
        plan.set_session_done(index, done)
        plan_view.save_progress()

    def _refill_sessions(self) -> None:
        self._fill_side()
        self._fill_plans()

    def set_session_done(self, plan: StudyPlan, index: int, done: bool) -> None:
        self._save_session(plan, index, done)
        self._refill_sessions()

    def _fill_up_next(self, message: str) -> None:
        for child in self.up_next_list.winfo_children():
            child.destroy()
        self.up_next_buttons = {}
        items = [] if message else open_work(self.assignments, self.submissions, self.is_teacher)
        if not message and not items:
            message = ("Nothing due coming up."
                       if self.is_teacher else "Nothing left to hand in. Nice work.")
        self.up_next_message.configure(text=message)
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
        when = f"{'Was due' if late else 'Due'} {due:%b} {due.day}, {format_time(due)}"
        detail = ui.SEPARATOR.join(p for p in (assignment.course_title, when) if p)
        line = ui.SplitLabel(texts, text=detail, font=config.FONT_SMALL, anchor="w",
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
        streak = study_streak(self.session_days)
        if streak:
            parts.append(f"{streak} day streak")
        due = len(due_for_review(self.item_progress))
        if due:
            parts.append(f"{due} card{'' if due == 1 else 's'} to review")
        if self.plans:
            parts.append(f"{sessions_today} study session{'' if sessions_today == 1 else 's'} "
                         "today")
        parts.append(f"{focus} focus session{'' if focus == 1 else 's'} done")
        self.stats_label.configure(text=ui.SEPARATOR.join(parts))

    def _open_assignment(self, assignment: Assignment) -> None:
        course = next((c for c in self.courses if c.id == assignment.course_id), None) or Course(
            title=assignment.course_title, description="", id=assignment.course_id
        )
        self.app.views["AssignmentView"].open_for(
            assignment, course, self.is_teacher, back_view="StudyView"
        )
