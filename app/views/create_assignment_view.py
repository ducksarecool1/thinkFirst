import tkinter as tk
from datetime import date

import customtkinter as ctk

from app import config
from app.assignments import (
    DEFAULT_DUE_TIME,
    Assignment,
    assignment_form_problem,
    local_due_at,
    parse_due_time,
)
from app.courses import Course, Folder
from app.services import SupabaseError, create_assignment
from app.views.assignment_view import assignment_error_text
from app.views.base_view import BaseView
from app.widgets import ui
from app.widgets.calendar import MonthCalendar

INSTRUCTIONS_HEIGHT = 110
NO_FOLDER = "No folder"


class CreateAssignmentView(BaseView):
    def build(self) -> None:
        self.course: Course | None = None

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, config.PADDING))
        self.heading_label = ui.title_label(header, "New assignment")
        self.heading_label.pack(side="left")
        self.cancel_btn = ui.secondary_button(
            header, "Back", lambda: self.app.show_view("CourseView"), width=90)
        self.cancel_btn.pack(side="right", anchor="n")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        form = ctk.CTkFrame(body, fg_color="transparent")
        form.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))
        ui.field_label(form, "Title").pack(anchor="w")
        self.title_var = tk.StringVar()
        self.title_entry = ui.entry(form, self.title_var, height=54, font=(config.FONT_SANS, 20))
        self.title_entry.pack(fill="x", pady=(2, 10))
        ui.field_label(form, "Instructions (optional)").pack(anchor="w")
        self.instructions_box = ui.textbox(form, INSTRUCTIONS_HEIGHT)
        self.instructions_box.pack(fill="both", expand=True, pady=(2, 0))
        self.instructions_box.bind("<Key>", lambda _e: ui.clear_invalid(self.instructions_box))

        # Deadline beside the page
        picker = ui.panel(body)
        picker.grid(row=0, column=1, sticky="ns")
        self.submit_btn = ui.primary_button(picker, "Create assignment", self._on_submit, height=48)
        self.submit_btn.pack(side="bottom", fill="x", padx=18, pady=(6, 20))
        self.feedback_label = ui.error_label(picker, font=config.FONT_SMALL, wraplength=290)
        self.feedback_label.pack(side="bottom", anchor="w", padx=18)
        ui.heading_label(picker, "Due Date").pack(anchor="w", padx=18, pady=(10, 0))
        self.calendar = MonthCalendar(picker, on_pick=self._on_pick_date, cell_size=34)
        self.calendar.pack(padx=18, pady=(0, 2))
        self.due_label = ui.body_label(picker, font=config.FONT_SMALL)
        self.due_label.pack(anchor="w", padx=18)

        choices = ctk.CTkFrame(picker, fg_color="transparent")
        choices.pack(fill="x", padx=18, pady=(4, 0))
        choices.columnconfigure(1, weight=1)
        ui.field_label(choices, "Time").grid(row=0, column=0, sticky="w")
        self.time_var = tk.StringVar(value=DEFAULT_DUE_TIME)
        self.time_entry = ui.entry(choices, self.time_var, width=90)
        self.time_entry.grid(row=1, column=0, sticky="w")
        self.time_var.trace_add("write", lambda *_: self._update_due_label())
        ui.field_label(choices, "Folder").grid(row=0, column=1, sticky="w", padx=(12, 0))
        self.folder_var = tk.StringVar(value=NO_FOLDER)
        self.folder_menu = ui.option_menu(choices, self.folder_var, [NO_FOLDER])
        self.folder_menu.grid(row=1, column=1, sticky="ew", padx=(12, 0))

        self.folder_choices: dict[str, Folder | None] = {NO_FOLDER: None}

    def open_for(self, course: Course, folder: Folder | None = None) -> None:
        self.course = course
        self.heading_label.configure(text=f"New assignment in {course.title}")
        self.title_var.set("")
        self.instructions_box.delete("1.0", "end")
        self.time_var.set(DEFAULT_DUE_TIME)
        self.feedback_label.configure(text="")
        ui.clear_invalid(self.title_entry, self.instructions_box, self.time_entry)

        self.folder_choices = {NO_FOLDER: None}
        for path, each in course.folder_paths():
            if each.id:
                self.folder_choices[path.lstrip("/")] = each
        self.folder_menu.configure(values=list(self.folder_choices))
        label = next((k for k, v in self.folder_choices.items() if v is folder), NO_FOLDER)
        self.folder_var.set(label)

        self.calendar.today = date.today()
        self.calendar.select(None)
        self.calendar.show_month(self.calendar.today.year, self.calendar.today.month)
        self._update_due_label()
        self.app.show_view("CreateAssignmentView")

    def on_show(self) -> None:
        self.app.set_status("Create an assignment")
        self.title_entry.focus_set()

    @property
    def instructions(self) -> str:
        return self.instructions_box.get("1.0", "end").strip()

    def _on_pick_date(self, _day: date) -> None:
        self._update_due_label()

    def _update_due_label(self) -> None:
        day = self.calendar.selected
        if day is None:
            self.due_label.configure(text="Click the day it's due.",
                                     text_color=config.COLOR_TEXT_MUTED)
            return
        at = parse_due_time(self.time_var.get())
        when = f"{day:%A, %B} {day.day}"
        self.due_label.configure(text=f"Due {when}" + (f" at {at:%H:%M}" if at else ""),
                                 text_color=config.COLOR_ACCENT_SOFT)

    def _on_submit(self) -> None:
        if ui.is_disabled(self.submit_btn) or self.course is None:
            return
        title = self.title_var.get().strip()
        instructions = self.instructions
        day = self.calendar.selected
        ui.clear_invalid(self.title_entry, self.instructions_box, self.time_entry)

        problem = assignment_form_problem(title, instructions, day, self.time_var.get())
        if problem:
            text, field = problem
            self._show_error(text)
            widget = {
                "title": self.title_entry,
                "instructions": self.instructions_box,
                "time": self.time_entry,
            }.get(field)
            if widget is not None:
                ui.mark_invalid(widget)
            return
        if not self.app.session or self.app.session.get("offline"):
            self._show_error("Log in with a real account to create assignments.")
            return
        if not self.course.id:
            self._show_error("Save this course before adding assignments.")
            return

        assert day is not None
        # Local time with offset
        due_at = local_due_at(day, parse_due_time(self.time_var.get()))
        folder = self.folder_choices.get(self.folder_var.get())
        token = self.app.session["access_token"]
        course = self.course
        ui.set_enabled(self.submit_btn, False)
        self.feedback_label.configure(text="")
        self.app.set_status("Creating assignment...")
        self.app.run_in_background(
            lambda: create_assignment(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, course.id, title,
                instructions, due_at.isoformat(), folder.id if folder else "",
            ),
            lambda row, error: self._on_submit_done(course, row, error),
        )

    def _on_submit_done(
        self, course: Course, row: dict | None, error: SupabaseError | None
    ) -> None:
        ui.set_enabled(self.submit_btn, True)
        if error is not None or row is None:
            self._show_error(assignment_error_text(error, "add assignments to this course"))
            return
        assignment = Assignment.from_row(row)
        course_view = self.app.views["CourseView"]
        course_view.set_course(course, course_view.back_view)
        self.app.show_view("CourseView")
        self.app.set_status(f"Created {assignment.title}")

    def _show_error(self, text: str) -> None:
        self.feedback_label.configure(text=text)
        self.app.set_status("Assignment not created")
