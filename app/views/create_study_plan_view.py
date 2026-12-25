import tkinter as tk
from datetime import date

import customtkinter as ctk

from app import config
from app.courses import Course
from app.services import SupabaseError, create_study_plan, generate_study_materials
from app.starter_plans import starter_materials
from app.study import (
    KINDS, MODES, PACES, StudyPlan, engine_request, level_days, plan_form_problem,
    usable_materials,
)
from app.views.base_view import BaseView
from app.views.study_plan_view import study_error_text
from app.widgets import ui
from app.widgets.calendar import MonthCalendar
from app.widgets.sketch import SketchIcon, sketch

ALL_COURSES = "All my courses"
DAYS_PER_WEEK = [f"{n} day{'' if n == 1 else 's'} a week" for n in range(1, 8)]
MINUTES = ["15 min", "20 min", "30 min", "45 min", "60 min", "90 min"]
PICK_DUE, PICK_START = "Test date", "Start date"
KIND_TILES = (("test", "clipboard", "A date to be ready by"),
              ("project", "board", "Something to hand in"))
# Short pace names for tiles
PACE_WORDS = {
    "steady": ("Steady", "Evenly spread out"),
    "build": ("Build up", "More as it gets close"),
    "final": ("Final push", "Every day right before"),
}
# Pencil steps while working
WORKING_STEPS = (
    "Reading your course materials",
    "Picking out what matters",
    "Mapping out your sessions",
    "Writing your flashcards",
    "Writing practice questions",
    "Finishing your plan",
)
STEP_MS = 2500
STARTER_WAIT_MS = 15000  # Longest wait before a starter
# Setup and login errors
FORM_ERRORS = (400, 401, 403, 404)


class CreateStudyPlanView(BaseView):
    def build(self) -> None:
        self.courses: list[Course] = []
        self.back_view = "StudyView"
        self.start_date = date.today()
        self.due_date: date | None = None
        self._job = 0
        self._step_after: str | None = None
        self._step = 0
        self._starter_after: str | None = None
        self._pending: StudyPlan | None = None

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x")
        self.heading_label = ui.title_label(header, "New study plan")
        self.heading_label.pack(side="left")

        self.pencil = ui.loader(self, WORKING_STEPS[0])
        self.wait_label = ui.body_label(
            self, "If this takes over 15 seconds, you'll start with a starter plan and get the "
                  "full one when it's ready.",
            muted=True,
        )
        self.wait_buttons = ctk.CTkFrame(self, fg_color="transparent")
        self.starter_btn = ui.primary_button(self.wait_buttons, "Start now",
                                             self._skip_wait, width=130)
        self.starter_btn.pack(side="left", padx=6)
        self.stop_btn = ui.secondary_button(self.wait_buttons, "Cancel", self._cancel, width=100)
        self.stop_btn.pack(side="left", padx=6)

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, pady=(config.PADDING, 0))
        self.body.columnconfigure(0, weight=1)
        self.body.rowconfigure(0, weight=1)

        form = self.form = ui.scrollable(self.body)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))

        basics = self._card(form, "clipboard", "The basics")
        ctk.CTkLabel(basics, text="Name", font=config.FONT_SMALL, anchor="w",
                     text_color=config.COLOR_TEXT_MUTED, height=16).pack(anchor="w")
        self.title_var = tk.StringVar()
        self.title_entry = ui.entry(basics, self.title_var)
        self.title_entry.pack(fill="x", pady=(0, 10))
        kinds = ctk.CTkFrame(basics, fg_color="transparent")
        kinds.pack(fill="x")
        self.kind_var = tk.StringVar(value="test")
        self.kind_radios: dict[str, ui.ChoiceTile] = {}
        for column, (value, icon, hint) in enumerate(KIND_TILES):
            kinds.columnconfigure(column, weight=1, uniform="kind")
            tile = ui.ChoiceTile(kinds, icon, KINDS[value], hint,
                                 command=lambda v=value: self._pick_kind(v))
            tile.grid(row=0, column=column, sticky="ew", padx=(0, 10))
            self.kind_radios[value] = tile
        course_row = ctk.CTkFrame(kinds, fg_color="transparent")
        course_row.grid(row=0, column=len(KIND_TILES), sticky="e")
        ctk.CTkLabel(course_row, text="Course", font=config.FONT_SMALL, anchor="w",
                     text_color=config.COLOR_TEXT_MUTED, height=16).pack(anchor="w")
        self.course_var = tk.StringVar(value=ALL_COURSES)
        self.course_menu = ui.option_menu(course_row, self.course_var, [ALL_COURSES])
        self.course_menu.pack(anchor="w")

        topic = self._card(form, "note", "What's on it")
        self.topic_box = ui.textbox(topic, 84)
        self.topic_box.pack(fill="x")
        ui.body_label(topic, "List chapters, units and ideas you're unsure about. Specific "
                             "topics get you better materials.", muted=True, font=config.FONT_SMALL).pack(
            anchor="w", pady=(4, 0))

        rhythm = self._card(form, "timer", "Your schedule")
        often = ctk.CTkFrame(rhythm, fg_color="transparent")
        often.pack(fill="x", pady=(0, 10))
        self.days_var = tk.StringVar(value=DAYS_PER_WEEK[3])
        ui.option_menu(often, self.days_var, DAYS_PER_WEEK).pack(side="left")
        self.minutes_var = tk.StringVar(value="30 min")
        ui.option_menu(often, self.minutes_var, MINUTES).pack(side="left", padx=10)
        paces = ctk.CTkFrame(rhythm, fg_color="transparent")
        paces.pack(fill="x")
        self.pace_var = tk.StringVar(value="steady")
        self.pace_tiles: dict[str, ui.ChoiceTile] = {}
        for column, value in enumerate(PACES):
            paces.columnconfigure(column, weight=1, uniform="pace")
            title, hint = PACE_WORDS[value]
            tile = ui.ChoiceTile(paces, value, title, hint,
                                 command=lambda v=value: self.pace_var.set(v))
            tile.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 10, 0))
            self.pace_tiles[value] = tile

        # Buttons stay in view
        buttons = ctk.CTkFrame(self.body, fg_color="transparent")
        buttons.grid(row=1, column=0, sticky="ew", padx=(0, config.PADDING), pady=(10, 0))
        self.submit_btn = ui.primary_button(buttons, "Make my plan", self._on_submit, width=150)
        self.submit_btn.pack(side="right")
        self.cancel_btn = ui.secondary_button(buttons, "Cancel",
                                              lambda: self.app.show_view(self.back_view))
        self.cancel_btn.pack(side="right", padx=(0, 8))
        self.feedback_label = ui.error_label(buttons, wraplength=460)
        self.feedback_label.pack(side="left")

        side = ctk.CTkFrame(self.body, fg_color="transparent")
        side.grid(row=0, column=1, rowspan=2, sticky="n")
        picker = ctk.CTkFrame(side, fg_color=config.COLOR_BLUE, corner_radius=16, border_width=0)
        sketch(picker, width=1.3)
        picker.pack(fill="x")
        self.pick_var = tk.StringVar(value=PICK_DUE)
        self.pick_switch = ui.segmented(picker, [PICK_DUE, PICK_START], self.pick_var)
        self.pick_switch.pack(padx=18, pady=(14, 6))
        self.calendar = MonthCalendar(picker, on_pick=self._on_pick_date)
        self.calendar.pack(padx=18, pady=(0, 6))
        self.dates_label = ui.body_label(picker, muted=True, font=config.FONT_SMALL,
                                         wraplength=300)
        self.dates_label.pack(anchor="w", padx=18, pady=(0, 14))

        # Live plan chips
        ctk.CTkLabel(side, text="Your plan", font=config.FONT_CARD_TITLE,
                     text_color=config.COLOR_TEXT, anchor="w").pack(anchor="w", pady=(14, 6))
        stats = ctk.CTkFrame(side, fg_color="transparent")
        stats.pack(fill="x")
        self.plan_stats: dict[str, ctk.CTkLabel] = {}
        for column, (key, note) in enumerate((("days", "days to go"), ("sessions", "levels"),
                                              ("hours", "hours total"))):
            stats.columnconfigure(column, weight=1, uniform="stat")
            chip, value = ui.stat_chip(stats, note)
            chip.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 8, 0))
            self.plan_stats[key] = value
            if key == "days":
                self.days_note = chip.note
        for var in (self.pace_var, self.days_var, self.minutes_var):
            var.trace_add("write", lambda *_: self._paint_choices())

    def _card(self, master, icon: str, title: str) -> ctk.CTkFrame:
        card = ctk.CTkFrame(master, fg_color=config.COLOR_BLUE, corner_radius=16, border_width=0)
        sketch(card, width=1.3)
        card.pack(fill="x", pady=(0, 12), padx=(0, 6))
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(12, 8))
        SketchIcon(head, icon, size=20, color=config.COLOR_ACCENT, width=1.8).pack(side="left")
        ctk.CTkLabel(head, text=title, font=config.FONT_CARD_TITLE, text_color=config.COLOR_TEXT,
                     anchor="w").pack(side="left", padx=(8, 0))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=(0, 14))
        return inner

    def _pick_kind(self, value: str) -> None:
        self.kind_var.set(value)
        self._sync_kind()

    # Selected tiles and live chips
    def _paint_choices(self) -> None:
        for value, tile in self.kind_radios.items():
            tile.select(self.kind_var.get() == value)
        for value, tile in self.pace_tiles.items():
            tile.select(self.pace_var.get() == value)
        if self.due_date is None:
            for value in self.plan_stats.values():
                value.configure(text="–")
            return
        days = max(1, (self.due_date - self.start_date).days)
        per_week = DAYS_PER_WEEK.index(self.days_var.get()) + 1
        sessions = len(level_days(self.start_date, self.due_date, per_week, self.pace_var.get()))
        hours = sessions * int(self.minutes_var.get().split()[0]) / 60
        self.plan_stats["days"].configure(text=str(days))
        self.days_note.configure(text="day to go" if days == 1 else "days to go")
        self.plan_stats["sessions"].configure(text=str(sessions))
        self.plan_stats["hours"].configure(text=f"{hours:.1f}".rstrip("0").rstrip("."))

    def open_for(self, courses: list[Course], back_view: str = "StudyView",
                 course: Course | None = None) -> None:
        self.courses = courses
        self.back_view = back_view
        self._show_form()
        self.title_var.set("")
        self.topic_box.delete("1.0", "end")
        self.kind_var.set("test")
        self.pace_var.set("steady")
        self.days_var.set(DAYS_PER_WEEK[3])
        self.minutes_var.set("30 min")
        self.feedback_label.configure(text="")
        ui.clear_invalid(self.title_entry, self.topic_box)
        names = [ALL_COURSES] + [c.title for c in courses]
        self.course_menu.configure(values=names)
        self.course_var.set(course.title if course else ALL_COURSES)
        today = date.today()
        self.start_date = today
        self.due_date = None
        self.pick_var.set(PICK_DUE)
        self.calendar.today = today
        self.calendar.select(None)
        self.calendar.show_month(today.year, today.month)
        self._sync_kind()
        self._show_dates()
        self.app.show_view("CreateStudyPlanView")

    def on_show(self) -> None:
        self.app.set_status("New study plan")

    def _sync_kind(self) -> None:
        word = "Test date" if self.kind_var.get() == "test" else "Due date"
        values = [word, PICK_START]
        was_start = self.pick_var.get() == PICK_START
        self.pick_switch.configure(values=values)
        self.pick_var.set(PICK_START if was_start else word)
        self._paint_choices()

    def _on_pick_date(self, day: date) -> None:
        if self.pick_var.get() == PICK_START:
            self.start_date = day
            if self.due_date is not None and self.due_date <= day:
                self.due_date = None
            # Jump to test date
            self.pick_var.set(self.pick_switch.cget("values")[0])
        else:
            self.due_date = day
        self._show_dates()

    def _show_dates(self) -> None:
        self.calendar.set_marks([self.start_date], {self.start_date: config.COLOR_ACCENT_SOFT})
        self.calendar.select(self.due_date)
        start = "today" if self.start_date == date.today() else \
            f"{self.start_date:%a %b} {self.start_date.day}"
        if self.due_date is None:
            text = f"Studying from {start}. Click the day of the " \
                   f"{'test' if self.kind_var.get() == 'test' else 'due date'}."
        else:
            days = (self.due_date - self.start_date).days
            text = (f"Studying from {start} to {self.due_date:%a %b} {self.due_date.day}, "
                    f"{days} day{'' if days == 1 else 's'}.")
        self.dates_label.configure(text=text)
        self._paint_choices()

    def build_plan(self) -> StudyPlan:
        course = next((c for c in self.courses if c.title == self.course_var.get()), None)
        return StudyPlan(
            title=self.title_var.get().strip(),
            topic=self.topic_box.get("1.0", "end-1c").strip(),
            kind=self.kind_var.get(),
            start_date=self.start_date,
            due_date=self.due_date or self.start_date,
            days_per_week=DAYS_PER_WEEK.index(self.days_var.get()) + 1,
            minutes=int(self.minutes_var.get().split()[0]),
            pace=self.pace_var.get(),
            modes=list(MODES),  # Mixed per level
            course_id=course.id if course else "",
            course_title=course.title if course else "",
        )

    def _on_submit(self) -> None:
        plan = self.build_plan()
        problem = plan_form_problem(plan.title, plan.topic, self.start_date, self.due_date,
                                    plan.modes)
        if problem:
            self.feedback_label.configure(text=problem)
            if "name" in problem.lower():
                ui.mark_invalid(self.title_entry)
            elif "covers" in problem or "topic" in problem:
                ui.mark_invalid(self.topic_box)
            return
        session = self.app.session
        if not session or session.get("offline"):
            self.feedback_label.configure(
                text="Log in with a real account to make study plans.")
            return
        self.feedback_label.configure(text="")
        plan.owner = str(self.app.views["StudyView"]._user_id())
        self._pending = plan
        self._job += 1
        job = self._job
        self._show_working()
        self._starter_after = self.after(STARTER_WAIT_MS, self._skip_wait)
        token = session["access_token"]
        request = engine_request(plan)
        self.app.run_in_background(
            lambda: generate_study_materials(config.SUPABASE_URL, config.SUPABASE_ANON_KEY,
                                             token, request),
            lambda raw, error: self._on_materials(job, plan, token, raw, error),
        )

    def _on_materials(self, job: int, plan: StudyPlan, token: str, raw,
                      error: SupabaseError | None) -> None:
        # Starter already open
        if plan.starter:
            self.app.views["StudyPlanView"].materials_arrived(plan, raw, error)
            return
        if job != self._job:
            return
        if error is not None and error.status in FORM_ERRORS:
            self._fail(error)
            return
        materials = {} if error is not None else usable_materials(raw)
        if not materials:
            reason = study_error_text(error, "make the plan") if error is not None else \
                "The study engine came back empty."
            self._open_starter(reason)
            return
        self._stop_starter_timer()
        plan.apply_materials(materials)
        row = plan.to_row(materials)
        self.app.run_in_background(
            lambda: create_study_plan(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, row),
            lambda saved, problem: self._on_made(job, plan, saved, problem),
        )

    def _on_made(self, job: int, plan: StudyPlan, row: dict | None,
                 error: SupabaseError | None) -> None:
        # Cancelled mid-save, adopt nothing
        if job != self._job:
            if row is not None:
                plan.id = str(row["id"])
                self.app.views["StudyPlanView"].remove_saved(plan)
            return
        if error is not None and error.status in FORM_ERRORS:
            self._fail(error)
            return
        if error is not None or row is None:
            plan.save_problem = study_error_text(error, "save the plan")
        else:
            plan.id = str(row["id"])
        self._open(plan)

    def _fail(self, error: SupabaseError) -> None:
        self._pending = None
        self._show_form()
        self.feedback_label.configure(text=study_error_text(error, "make the plan"))
        self.app.set_status("Couldn't make the study plan")

    # Starter now, engine keeps going
    def _skip_wait(self) -> None:
        self._open_starter("", waiting=True)

    def _open_starter(self, reason: str, waiting: bool = False) -> None:
        plan = self._pending
        if plan is None:
            return
        # Full plan already saving
        if plan.materials and not plan.starter:
            return
        if not self.app.session:
            self._cancel()
            return
        plan.apply_materials(starter_materials(plan))
        plan.waiting, plan.note = waiting, reason
        self._open(plan)
        self.app.views["StudyPlanView"].save_plan(plan)

    def _open(self, plan: StudyPlan) -> None:
        self._pending = None
        self._show_form()
        study = self.app.views["StudyView"]
        study.plans.append(plan)
        study.plans.sort(key=lambda p: p.due_date)
        self.app.set_status(f"Made {plan.title}")
        self.app.views["StudyPlanView"].open_for(plan, back_view="StudyView")

    # Back to the filled form
    def _cancel(self) -> None:
        self._job += 1
        self._pending = None
        self._show_form()

    def _stop_starter_timer(self) -> None:
        if self._starter_after is not None:
            self.after_cancel(self._starter_after)
            self._starter_after = None

    def _show_working(self) -> None:
        self.body.pack_forget()
        self._step = 0
        self.pencil.set_text(WORKING_STEPS[0])
        self.pencil.show(expand=True, pady=(40, 0))
        self.wait_label.pack(pady=(0, 16))
        self.wait_buttons.pack(pady=(0, 100))
        self._step_after = self.after(STEP_MS, self._next_step)
        self.app.coach.show_for("")

    def _next_step(self) -> None:
        self._step = min(self._step + 1, len(WORKING_STEPS) - 1)
        self.pencil.set_text(WORKING_STEPS[self._step])
        if self._step < len(WORKING_STEPS) - 1:
            self._step_after = self.after(STEP_MS, self._next_step)
        else:
            self._step_after = None

    def _show_form(self) -> None:
        if self._step_after is not None:
            self.after_cancel(self._step_after)
            self._step_after = None
        self._stop_starter_timer()
        self.pencil.hide()
        self.wait_label.pack_forget()
        self.wait_buttons.pack_forget()
        if not self.body.winfo_manager():
            self.body.pack(fill="both", expand=True, pady=(config.PADDING, 0))

    @property
    def working(self) -> bool:
        return bool(self.pencil.winfo_manager())

    def coach_key(self) -> str:
        return "" if self.working else "CreateStudyPlanView"
