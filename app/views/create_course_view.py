import tkinter as tk

import customtkinter as ctk

from app import config
from app.courses import MAX_DESCRIPTION_LENGTH, MAX_TITLE_LENGTH, Course
from app.services import SupabaseError, create_course
from app.views.base_view import BaseView
from app.views.course_list_view import course_error_text
from app.widgets import ui

DESCRIPTION_HEIGHT = 140


class CreateCourseView(BaseView):
    def build(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, config.PADDING))

        ui.title_label(header, "New course").pack(anchor="w")
        ui.body_label(header, "Give the course a title and a short description.").pack(
            anchor="w", pady=(4, 0)
        )

        ui.separator(self).pack(fill="x", pady=(0, config.PADDING))

        form = ctk.CTkFrame(self, fg_color="transparent")
        form.pack(fill="x", pady=(0, config.PADDING))
        form.columnconfigure(1, weight=1)

        self.title_var = tk.StringVar()
        ui.body_label(form, "Title:").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8))
        self.title_entry = ui.entry(form, self.title_var)
        self.title_entry.grid(row=0, column=1, sticky="ew", pady=(0, 8))

        ui.body_label(form, "Description:").grid(
            row=1, column=0, sticky="nw", padx=(0, 8), pady=(0, 8)
        )
        self.description_box = ctk.CTkTextbox(
            form,
            height=DESCRIPTION_HEIGHT,
            font=config.FONT_BODY,
            fg_color=config.COLOR_SURFACE,
            border_color=config.COLOR_BORDER,
            border_width=2,
            text_color=config.COLOR_TEXT,
            wrap="word",
        )
        self.description_box.grid(row=1, column=1, sticky="ew", pady=(0, 8))

        self.title_entry.bind("<Return>", lambda _e: self.description_box.focus_set())
        # A textbox has no variable to watch, so typing clears its highlight here instead
        self.description_box.bind("<Key>", lambda _e: ui.clear_invalid(self.description_box))

        buttons = ctk.CTkFrame(form, fg_color="transparent")
        buttons.grid(row=2, column=1, sticky="e")
        self.cancel_btn = ui.secondary_button(
            buttons, "Cancel", lambda: self.app.show_view("TeacherDashboardView")
        )
        self.cancel_btn.pack(side="left", padx=(0, 8))
        self.submit_btn = ui.primary_button(buttons, "Create course", self._on_submit)
        self.submit_btn.pack(side="left")

        self.feedback_label = ui.body_label(self)
        self.feedback_label.pack(anchor="w", pady=(config.PADDING, 0))

    def on_show(self) -> None:
        self.title_var.set("")
        self.description_box.delete("1.0", "end")
        self.feedback_label.configure(text="")
        self.app.set_status("Create a course")
        ui.clear_invalid(self.title_entry, self.description_box)
        self.title_entry.focus_set()

    @property
    def description(self) -> str:
        return self.description_box.get("1.0", "end").strip()

    def _on_submit(self) -> None:
        if ui.is_disabled(self.submit_btn):
            return

        title = self.title_var.get().strip()
        description = self.description
        ui.clear_invalid(self.title_entry, self.description_box)
        problem = _form_problem(title, description)
        if problem:
            text, field = problem
            self._show_error(text)
            ui.mark_invalid(self.title_entry if field == "title" else self.description_box)
            return
        if not self.app.session:
            self._show_error("Log in again to create a course.")
            return
        if self.app.session.get("offline"):
            self._show_error("The testteach login is offline, so it cannot save courses.")
            return

        token = self.app.session["access_token"]
        ui.set_enabled(self.submit_btn, False)
        self.feedback_label.configure(text="")
        self.app.set_status("Creating course...")
        self.app.run_in_background(
            lambda: create_course(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, title, description
            ),
            self._on_submit_done,
        )

    def _on_submit_done(self, row: dict | None, error: SupabaseError | None) -> None:
        ui.set_enabled(self.submit_btn, True)
        if error is not None:
            self._show_error(course_error_text(error))
            return
        if row is None:
            self._show_error("Could not create the course.")
            return

        course = Course.from_row(row)
        # The dashboard reloads the course list when shown, so the new course appears there
        self.app.show_view("TeacherDashboardView")
        self.app.set_status(f"Created {course.title}")

    def _show_error(self, text: str) -> None:
        self.feedback_label.configure(text=text)
        self.app.set_status("Course not created")


def _form_problem(title: str, description: str) -> tuple[str, str] | None:
    """Return the message and the field it is about, either title or description"""
    if not title:
        return "Enter a title for the course.", "title"
    if len(title) > MAX_TITLE_LENGTH:
        return f"Keep the title to {MAX_TITLE_LENGTH} characters or fewer.", "title"
    if len(description) > MAX_DESCRIPTION_LENGTH:
        return (
            f"Keep the description to {MAX_DESCRIPTION_LENGTH} characters or fewer.",
            "description",
        )
    return None
