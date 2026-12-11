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
NO_FOLDER = "Materials (no folder)"


class CreateAssignmentView(BaseView):
    def build(self) -> None:
        self.course: Course | None = None

        self.heading_label = ui.title_label(self, "New assignment")
        self.heading_label.pack(anchor="w")
        ui.separator(self).pack(fill="x", pady=(8, config.PADDING))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)

        form = ctk.CTkFrame(body, fg_color="transparent")
        form.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))
        form.columnconfigure(1, weight=1)

        self.title_var = tk.StringVar()
        ui.body_label(form, "Title:").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8))
        self.title_entry = ui.entry(form, self.title_var)
        self.title_entry.grid(row=0, column=1, sticky="ew", pady=(0, 8))

        ui.body_label(form, "Instructions:").grid(
            row=1, column=0, sticky="nw", padx=(0, 8), pady=(0, 8)
        )
        self.instructions_box = ctk.CTkTextbox(
            form,
            height=INSTRUCTIONS_HEIGHT,
            font=config.FONT_BODY,
            fg_color=config.COLOR_SURFACE,
            border_color=config.COLOR_BORDER,
            border_width=2,
            text_color=config.COLOR_TEXT,
            wrap="word",
        )
        self.instructions_box.grid(row=1, column=1, sticky="ew", pady=(0, 8))
        self.instructions_box.bind("<Key>", lambda _e: ui.clear_invalid(self.instructions_box))

        ui.body_label(form, "Folder:").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=(0, 8))
        self.folder_var = tk.StringVar(value=NO_FOLDER)
        self.folder_menu = ctk.CTkOptionMenu(
            form,
            variable=self.folder_var,
            values=[NO_FOLDER],
            font=config.FONT_BODY,
            dropdown_font=config.FONT_BODY,
            fg_color=config.COLOR_SURFACE,
            button_color=config.COLOR_SURFACE_ALT,
            button_hover_color=config.COLOR_BORDER,
            text_color=config.COLOR_TEXT,
        )
        self.folder_menu.grid(row=2, column=1, sticky="w", pady=(0, 8))

        ui.body_label(form, "Due time:").grid(
            row=3, column=0, sticky="w", padx=(0, 8), pady=(0, 8)
        )
        self.time_var = tk.StringVar(value=DEFAULT_DUE_TIME)
        self.time_entry = ui.entry(form, self.time_var)
        self.time_entry.configure(width=90)
        self.time_entry.grid(row=3, column=1, sticky="w", pady=(0, 8))

        self.due_label = ui.body_label(form, muted=True)
        self.due_label.grid(row=4, column=1, sticky="w", pady=(0, 8))
        self.time_var.trace_add("write", lambda *_: self._update_due_label())

        buttons = ctk.CTkFrame(form, fg_color="transparent")
        buttons.grid(row=5, column=1, sticky="e")
        self.cancel_btn = ui.secondary_button(
            buttons, "Cancel", lambda: self.app.show_view("CourseView")
        )
        self.cancel_btn.pack(side="left", padx=(0, 8))
        self.submit_btn = ui.primary_button(buttons, "Create assignment", self._on_submit)
        self.submit_btn.pack(side="left")

        self.feedback_label = ui.body_label(form, wraplength=380)
        self.feedback_label.grid(row=6, column=0, columnspan=2, sticky="w", pady=(config.PADDING, 0))

        picker = ctk.CTkFrame(
            body, fg_color=config.COLOR_SURFACE_ALT, border_width=1,
            border_color=config.COLOR_BORDER, corner_radius=8,
        )
        picker.grid(row=0, column=1, sticky="n")
        ui.body_label(picker, "Due date").pack(anchor="w", padx=12, pady=(10, 4))
        self.calendar = MonthCalendar(picker, on_pick=self._on_pick_date)
        self.calendar.pack(padx=12, pady=(0, 12))

        # folder menu label -> folder, None for Materials
        self.folder_choices: dict[str, Folder | None] = {NO_FOLDER: None}

    def open_for(self, course: Course, folder: Folder | None = None) -> None:
        """Reset the form for a new assignment in this course, filed in `folder`"""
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
            self.due_label.configure(text="Pick the due date on the calendar")
            return
        at = parse_due_time(self.time_var.get())
        when = f"{day:%A, %B} {day.day}"
        self.due_label.configure(text=f"Due {when}" + (f" at {at:%H:%M}" if at else ""))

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

        assert day is not None  # checked by assignment_form_problem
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
        # CourseView reloads its assignments when the course is set again
        course_view = self.app.views["CourseView"]
        course_view.set_course(course, course_view.back_view)
        self.app.show_view("CourseView")
        self.app.set_status(f"Created {assignment.title}")

    def _show_error(self, text: str) -> None:
        self.feedback_label.configure(text=text)
        self.app.set_status("Assignment not created")
