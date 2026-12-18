"""New study plan: what it's for, when, how to pace it, and how to study. Making it hands the
plan to the study engine, which reads the course materials and writes everything"""

import tkinter as tk
from datetime import date, timedelta

import customtkinter as ctk

from app import config
from app.courses import Course
from app.services import SupabaseError, create_study_plan, generate_study_materials
from app.study import KINDS, MODES, PACES, StudyPlan, engine_request, plan_form_problem
from app.views.base_view import BaseView
from app.views.study_plan_view import study_error_text
from app.widgets import ui
from app.widgets.calendar import MonthCalendar

ALL_COURSES = "All my courses"
DAYS_PER_WEEK = [f"{n} day{'' if n == 1 else 's'} a week" for n in range(1, 8)]
MINUTES = ["15 min", "20 min", "30 min", "45 min", "60 min", "90 min"]
PICK_DUE, PICK_START = "Test date", "Start date"
# what the pencil writes while the engine works; it moves on every few seconds
WORKING_STEPS = (
    "Reading your course materials",
    "Picking out what matters",
    "Mapping out your sessions",
    "Writing your flashcards",
    "Writing practice questions",
    "Almost there",
)
STEP_MS = 3500


class CreateStudyPlanView(BaseView):
    def build(self) -> None:
        self.courses: list[Course] = []
        self.back_view = "StudyView"
        self.start_date = date.today()
        self.due_date: date | None = None
        self._job = 0
        self._step_after: str | None = None
        self._step = 0

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x")
        self.heading_label = ui.title_label(header, "New study plan")
        self.heading_label.pack(side="left")

        self.pencil = ui.loader(self, WORKING_STEPS[0])
        self.wait_label = ui.body_label(
            self, "This takes up to a minute. You can keep this window open while it works.",
            muted=True,
        )

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, pady=(config.PADDING, 0))
        self.body.columnconfigure(0, weight=1)
        self.body.rowconfigure(0, weight=1)

        form = self.form = ctk.CTkFrame(self.body, fg_color="transparent")
        form.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))
        form.columnconfigure(1, weight=1)
        row = 0

        def label(text: str, sticky: str = "w") -> None:
            ui.body_label(form, text).grid(row=row, column=0, sticky=sticky, padx=(0, 12),
                                           pady=(0, 10))

        label("Name")
        self.title_var = tk.StringVar()
        self.title_entry = ui.entry(form, self.title_var)
        self.title_entry.grid(row=row, column=1, sticky="ew", pady=(0, 10))
        row += 1

        label("It's a")
        kinds = ctk.CTkFrame(form, fg_color="transparent")
        kinds.grid(row=row, column=1, sticky="w", pady=(0, 10))
        self.kind_var = tk.StringVar(value="test")
        self.kind_radios = {}
        for value, text in KINDS.items():
            radio = ui.radio(kinds, text, value, self.kind_var)
            radio.configure(command=self._sync_kind)
            radio.pack(side="left", padx=(0, 16))
            self.kind_radios[value] = radio
        row += 1

        label("Course")
        self.course_var = tk.StringVar(value=ALL_COURSES)
        self.course_menu = ui.option_menu(form, self.course_var, [ALL_COURSES])
        self.course_menu.grid(row=row, column=1, sticky="w", pady=(0, 10))
        row += 1

        label("What's on it", sticky="nw")
        self.topic_box = ui.textbox(form, 84)
        self.topic_box.grid(row=row, column=1, sticky="ew", pady=(0, 2))
        row += 1
        ui.body_label(form, "Chapters, units, ideas you're unsure about. The more specific, the "
                            "better your materials.", muted=True, font=config.FONT_SMALL).grid(
            row=row, column=1, sticky="w", pady=(0, 10))
        row += 1

        label("How often")
        often = ctk.CTkFrame(form, fg_color="transparent")
        often.grid(row=row, column=1, sticky="w", pady=(0, 10))
        self.days_var = tk.StringVar(value=DAYS_PER_WEEK[3])
        ui.option_menu(often, self.days_var, DAYS_PER_WEEK).pack(side="left")
        self.minutes_var = tk.StringVar(value="30 min")
        ui.option_menu(often, self.minutes_var, MINUTES).pack(side="left", padx=10)
        row += 1

        label("Roadmap", sticky="nw")
        paces = ctk.CTkFrame(form, fg_color="transparent")
        paces.grid(row=row, column=1, sticky="w", pady=(0, 10))
        self.pace_var = tk.StringVar(value="steady")
        for value, text in PACES.items():
            ui.radio(paces, text, value, self.pace_var).pack(anchor="w", pady=2)
        row += 1

        label("Study with")
        modes = ctk.CTkFrame(form, fg_color="transparent")
        modes.grid(row=row, column=1, sticky="w", pady=(0, 10))
        self.mode_vars = {name: tk.BooleanVar(value=True) for name in MODES}
        for name, text in MODES.items():
            ui.checkbox(modes, text, self.mode_vars[name]).pack(side="left", padx=(0, 14))
        row += 1

        buttons = ctk.CTkFrame(form, fg_color="transparent")
        buttons.grid(row=row, column=1, sticky="e", pady=(6, 0))
        self.cancel_btn = ui.secondary_button(buttons, "Cancel",
                                              lambda: self.app.show_view(self.back_view))
        self.cancel_btn.pack(side="left", padx=(0, 8))
        self.submit_btn = ui.primary_button(buttons, "Make my plan", self._on_submit)
        self.submit_btn.pack(side="left")
        row += 1
        self.feedback_label = ui.error_label(form, wraplength=460)
        self.feedback_label.grid(row=row, column=0, columnspan=2, sticky="w", pady=(10, 0))

        picker = ui.panel(self.body)
        picker.grid(row=0, column=1, sticky="n")
        self.pick_var = tk.StringVar(value=PICK_DUE)
        self.pick_switch = ctk.CTkSegmentedButton(
            picker, values=[PICK_DUE, PICK_START], variable=self.pick_var,
            font=config.FONT_SMALL, selected_color=config.COLOR_ACCENT_HOVER,
            selected_hover_color=config.COLOR_ACCENT_HOVER, unselected_color=config.COLOR_SURFACE_ALT,
            unselected_hover_color=config.COLOR_HOVER, text_color=config.COLOR_TEXT,
            fg_color=config.COLOR_SURFACE_ALT,
        )
        self.pick_switch.pack(padx=18, pady=(14, 6))
        self.calendar = MonthCalendar(picker, on_pick=self._on_pick_date)
        self.calendar.pack(padx=18, pady=(0, 6))
        self.dates_label = ui.body_label(picker, muted=True, font=config.FONT_SMALL,
                                         wraplength=300)
        self.dates_label.pack(anchor="w", padx=18, pady=(0, 14))

    # opening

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
        for var in self.mode_vars.values():
            var.set(True)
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

    # dates

    def _on_pick_date(self, day: date) -> None:
        if self.pick_var.get() == PICK_START:
            self.start_date = day
            if self.due_date is not None and self.due_date <= day:
                self.due_date = None
            # straight on to the test date, the usual next pick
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

    # making the plan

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
            modes=[name for name, var in self.mode_vars.items() if var.get()],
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
        self._show_working()
        self._job += 1
        job = self._job
        token = session["access_token"]
        request = engine_request(plan)

        def work() -> dict:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            materials = generate_study_materials(url, key, token, request)
            if not isinstance(materials, dict):
                raise SupabaseError("The study engine sent back something unreadable. Try again.")
            plan.apply_materials(materials)
            if not plan.sessions or not (plan.flashcards or plan.questions):
                raise SupabaseError("The study engine came back empty. Try again, maybe with a "
                                    "more specific topic.")
            return create_study_plan(url, key, token, plan.to_row(materials))

        self.app.run_in_background(work, lambda row, error: self._on_made(job, row, error))

    def _on_made(self, job: int, row: dict | None, error: SupabaseError | None) -> None:
        if job != self._job:
            return
        self._show_form()
        if error is not None or row is None:
            self.feedback_label.configure(text=study_error_text(error, "make the plan"))
            self.app.set_status("Couldn't make the study plan")
            return
        plan = StudyPlan.from_row(row)
        if not plan.course_title and plan.course_id:
            plan.course_title = next((c.title for c in self.courses if c.id == plan.course_id),
                                     "")
        study = self.app.views["StudyView"]
        study.plans.append(plan)
        study.plans.sort(key=lambda p: p.due_date)
        self.app.set_status(f"Made {plan.title}")
        self.app.views["StudyPlanView"].open_for(plan, back_view="StudyView")

    # the pencil while it works

    def _show_working(self) -> None:
        self.body.pack_forget()
        self._step = 0
        self.pencil.set_text(WORKING_STEPS[0])
        self.pencil.show(expand=True, pady=(40, 0))
        self.wait_label.pack(pady=(0, 120))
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
        self.pencil.hide()
        self.wait_label.pack_forget()
        if not self.body.winfo_manager():
            self.body.pack(fill="both", expand=True, pady=(config.PADDING, 0))

    @property
    def working(self) -> bool:
        return bool(self.pencil.winfo_manager())

    def coach_key(self) -> str:
        return "" if self.working else "CreateStudyPlanView"
