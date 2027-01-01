# Assign study set screen

import tkinter as tk
from datetime import date

import customtkinter as ctk

from app import config
from app.assignments import DEFAULT_DUE_TIME, local_due_at, parse_due_time
from app.services import (
    SupabaseError, create_study_assignment, fetch_enrollments, fetch_students,
)
from app.services.at_once import at_once
from app.study_sets import StudyAssignment, StudySet, assignment_form_problem
from app.views.base_view import BaseView
from app.views.study_common import study_set_error_text
from app.widgets import ui
from app.widgets.calendar import MonthCalendar

WHOLE, CHOSEN = "whole", "chosen"


class StudyAssignView(BaseView):
    def build(self) -> None:
        self.study_set: StudySet | None = None
        self.roster: dict[str, list[str]] = {}  # Course id to student ids
        self.names: dict[str, str] = {}
        self.course_vars: dict[str, tk.BooleanVar] = {}
        self.student_vars: dict[str, tk.BooleanVar] = {}
        self.due_day: date | None = None
        self._load_id = 0
        self.back_view = "StudySetView"

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x")
        self.title_label = ui.title_label(header, "Assign")
        self.title_label.pack(side="left")
        self.back_btn = ui.secondary_button(header, "Back", self._go_back, width=90)
        self.back_btn.pack(side="right", anchor="n")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, pady=(config.PADDING, 0))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        form = ui.scrollable(body)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))
        self.form = form

        def heading(text: str) -> None:
            ui.field_label(form, text).pack(anchor="w", pady=(10, 2))

        heading("Title")
        self.name_var = tk.StringVar()
        self.name_entry = ui.entry(form, self.name_var, height=48, font=(config.FONT_SANS, 18))
        self.name_entry.pack(fill="x")
        heading("Instructions (optional)")
        self.instructions_box = ui.textbox(form, 60)
        self.instructions_box.pack(fill="x")

        heading("Classes")
        self.course_list = ctk.CTkFrame(form, fg_color="transparent")
        self.course_list.pack(fill="x")
        self._fit_courses = ui.flow(self.course_list, 200, (3, 2, 1))
        heading("Who")
        who = self.who_row = ctk.CTkFrame(form, fg_color="transparent")
        who.pack(anchor="w")
        self.who_var = tk.StringVar(value=WHOLE)
        for value, text in ((WHOLE, "Everyone in those classes"), (CHOSEN, "Only some students")):
            radio = ui.radio(who, text, value, self.who_var)
            radio.configure(command=self._fill_students)
            radio.pack(side="left", padx=(0, 16))
        self.student_list = ctk.CTkFrame(form, fg_color="transparent")

        heading("Done when the student has")
        self.mode_vars = {
            "flashcards": tk.BooleanVar(value=False),
            "learn": tk.BooleanVar(value=True),
            "test": tk.BooleanVar(value=False),
        }
        ui.checkbox(form, "Reviewed every flashcard", self.mode_vars["flashcards"]).pack(
            anchor="w", pady=2)
        ui.checkbox(form, "Mastered every term in Learn", self.mode_vars["learn"]).pack(
            anchor="w", pady=2)
        test_row = ctk.CTkFrame(form, fg_color="transparent")
        test_row.pack(anchor="w", pady=2)
        ui.checkbox(test_row, "Scored at least", self.mode_vars["test"]).pack(side="left")
        self.score_var = tk.StringVar(value="80")
        self.score_entry = ui.entry(test_row, self.score_var, width=70)
        self.score_entry.pack(side="left", padx=6)
        ui.body_label(test_row, "% on a practice test").pack(side="left")

        # Buttons stay in view
        picker = ui.panel(body)
        picker.grid(row=0, column=1, sticky="ns")
        self.submit_btn = ui.primary_button(picker, "Assign", self._on_submit, height=44)
        self.submit_btn.pack(side="bottom", fill="x", padx=18, pady=(4, 14))
        self.feedback_label = ui.error_label(picker, font=config.FONT_SMALL, wraplength=290)
        self.due_label = ui.body_label(picker, "", muted=True, font=config.FONT_SMALL)
        head = ctk.CTkFrame(picker, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(10, 0))
        ui.heading_label(head, "Due Date").pack(side="left")
        self.time_var = tk.StringVar(value=DEFAULT_DUE_TIME)
        self.time_entry = ui.entry(head, self.time_var, width=80)
        self.time_entry.pack(side="right")
        ui.body_label(head, "Due time").pack(side="right", padx=8)
        self.calendar = MonthCalendar(picker, on_pick=self._on_pick, cell_size=33)
        self.calendar.pack(padx=18, pady=(4, 2))

    # One line, problem or due day
    def _say(self, problem: str = "") -> None:
        self.feedback_label.configure(text=problem)
        shown, other = self.feedback_label, self.due_label
        if not problem:
            shown, other = other, shown
        other.pack_forget()
        shown.pack(side="bottom", anchor="w", padx=18, before=self.calendar)

    # Open the form

    def open_for(self, study_set: StudySet, back_view: str = "StudySetView",
                 course_id: str = "") -> None:
        self.study_set = study_set
        self.back_view = back_view
        self.title_label.configure(text=f"Assign {study_set.title}")
        self.name_var.set(f"Study: {study_set.title}"[:100])
        self.instructions_box.delete("1.0", "end")
        self.who_var.set(WHOLE)
        for name, var in self.mode_vars.items():
            var.set(name == "learn")
        self.score_var.set("80")
        self.time_var.set(DEFAULT_DUE_TIME)
        self.due_day = None
        self.calendar.select(None)
        self.due_label.configure(text="Click the day it's due.")
        self._say()
        study = self.app.views["StudyView"]
        for child in self.course_list.winfo_children():
            child.destroy()
        self.course_vars = {}
        # a teacher with one course gets it ticked already
        for course in study.courses:
            ticked = course.id == course_id if course_id else course.id in study_set.course_ids
            var = tk.BooleanVar(value=len(study.courses) == 1 or ticked)
            box = ui.checkbox(self.course_list, course.title, var)
            box.configure(command=self._fill_students)
            self.course_vars[course.id] = var
        if not study.courses:
            ui.body_label(self.course_list, "Make a course first, then assign sets to it.",
                          muted=True)
        self._fit_courses()
        self.roster, self.names, self.student_vars = {}, {}, {}
        self._fill_students()
        self._load_roster()
        self.app.show_view("StudyAssignView")

    def on_show(self) -> None:
        self.app.set_status("Assign a study set")

    def _go_back(self) -> None:
        # bumping the id makes a roster load still in flight drop its result
        self._load_id += 1
        self.app.show_view(self.back_view)

    def _load_roster(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        session = self.app.session or {}
        if not session.get("access_token") or session.get("offline"):
            return
        token = session["access_token"]

        def work() -> tuple:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            return tuple(at_once(lambda: fetch_enrollments(url, key, token),
                                 lambda: fetch_students(url, key, token)))

        def done(result, error: SupabaseError | None) -> None:
            if load_id != self._load_id or error is not None or result is None:
                return
            enrollments, students = result
            self.names = {s["id"]: s["username"] for s in students}
            self.roster = {}
            for row in enrollments:
                self.roster.setdefault(str(row["course_id"]), []).append(row["student_id"])
            self._fill_students()

        self.app.run_in_background(work, done)

    def chosen_courses(self) -> list[str]:
        return [cid for cid, var in self.course_vars.items() if var.get()]

    def _fill_students(self) -> None:
        for child in self.student_list.winfo_children():
            child.destroy()
        # Empty frames keep their old height
        self.student_list.pack_forget()
        if self.who_var.get() != CHOSEN:
            return
        self.student_list.pack(fill="x", padx=(20, 0), after=self.who_row)
        # ordered dedupe: a student in two picked classes is listed once
        ids = list(dict.fromkeys(sid for cid in self.chosen_courses()
                                 for sid in self.roster.get(cid, [])))
        if not ids:
            ui.body_label(self.student_list, "No students in the classes picked yet.", muted=True,
                          font=config.FONT_SMALL).pack(anchor="w")
            return
        for sid in sorted(ids, key=lambda i: self.names.get(i, i).lower()):
            var = self.student_vars.setdefault(sid, tk.BooleanVar(value=False))
            ui.checkbox(self.student_list, self.names.get(sid, "A student"), var).pack(
                anchor="w", pady=1)

    def _on_pick(self, day: date) -> None:
        self.due_day = day
        self.calendar.select(day)
        self.due_label.configure(text=f"Due {day:%a %b} {day.day}.")
        self._say()

    # Save assignment

    def build_rows(self) -> tuple[list[dict], str]:
        modes = [m for m, var in self.mode_vars.items() if var.get()]
        at = parse_due_time(self.time_var.get())
        if at is None:
            return [], "Type the time as hours:minutes, like 23:59."
        due_at = local_due_at(self.due_day, at) if self.due_day else None
        courses = self.chosen_courses()
        problem = assignment_form_problem(self.name_var.get(), courses, due_at, modes,
                                          self.score_var.get())
        if problem:
            return [], problem
        chosen = None
        if self.who_var.get() == CHOSEN:
            chosen = {sid for sid, var in self.student_vars.items() if var.get()}
            if not chosen:
                return [], "Tick the students this is for, or pick everyone."
        rows = []
        for course_id in courses:
            student_ids = None  # None means the whole class
            if chosen is not None:
                student_ids = sorted(chosen & set(self.roster.get(course_id, [])))
                if not student_ids:
                    continue
            rows.append({
                "set_id": int(self.study_set.id) if self.study_set.id.isdigit() else self.study_set.id,
                "course_id": int(course_id) if course_id.isdigit() else course_id,
                "title": self.name_var.get().strip(),
                "instructions": self.instructions_box.get("1.0", "end-1c").strip(),
                "due_at": due_at.isoformat(),
                "student_ids": student_ids,
                "modes": modes,
                "min_score": float(self.score_var.get()) if "test" in modes else 80,
            })
        if not rows:
            return [], "None of the students picked are in those classes."
        return rows, ""

    def _on_submit(self) -> None:
        rows, problem = self.build_rows()
        if problem:
            self._say(problem)
            return
        session = self.app.session or {}
        if not session.get("access_token") or session.get("offline"):
            self._say("Log in with a real account to assign sets.")
            return
        self._say()
        ui.set_enabled(self.submit_btn, False)
        token = session["access_token"]

        def work() -> list[dict]:
            return [create_study_assignment(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                            row) for row in rows]

        self.app.run_in_background(work, self._on_saved)

    def _on_saved(self, made: list[dict] | None, error: SupabaseError | None) -> None:
        ui.set_enabled(self.submit_btn, True)
        if error is not None or not made:
            self._say(study_set_error_text(error, "assign this set"))
            return
        assignments = [StudyAssignment.from_row(row) for row in made]
        study = self.app.views["StudyView"]
        study.study_assignments.extend(assignments)
        study.study_assignments.sort(key=lambda a: a.due_at)
        count = len(assignments)
        self.app.set_status(f"Assigned to {count} class{'' if count == 1 else 'es'}")
        # Results go back to the set page
        page = self.app.views["StudySetView"]
        if page.study_set is None or page.study_set.id != self.study_set.id:
            page.open_for(self.study_set, back_view=self.back_view)
        self.app.views["StudyAnalyticsView"].open_for(self.study_set,
                                                      assignment_id=assignments[0].id)
