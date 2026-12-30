import tkinter as tk

import customtkinter as ctk

from app import config
from app.courses import MAX_DESCRIPTION_LENGTH, MAX_TITLE_LENGTH, Course
from app.services import SupabaseError, create_course
from app.views.base_view import BaseView
from app.views.course_list_view import course_error_text
from app.widgets import ui
from app.widgets.sketch import SketchIcon

DESCRIPTION_HEIGHT = 140
PREVIEW_WIDTH = 300


class CreateCourseView(BaseView):
    def build(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, config.PADDING))

        ui.title_label(header, "New course").pack(side="left")
        self.cancel_btn = ui.secondary_button(
            header, "Back", lambda: self.app.show_view("TeacherDashboardView"), width=90)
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
        ui.field_label(form, "Description (optional)").pack(anchor="w")
        self.description_box = ui.textbox(form, DESCRIPTION_HEIGHT)
        self.description_box.pack(fill="both", expand=True, pady=(2, 0))

        self.title_entry.bind("<Return>", lambda _e: self.description_box.focus_set())
        self.description_box.bind("<Key>", lambda _e: ui.clear_invalid(self.description_box))
        # Preview on key release
        self.description_box.bind("<KeyRelease>", lambda _e: self._update_preview(), add="+")
        self.title_var.trace_add("write", lambda *_a: self._update_preview())

        preview = ui.panel(body, width=PREVIEW_WIDTH)
        preview.grid(row=0, column=1, sticky="nsew")
        preview.pack_propagate(False)
        self.submit_btn = ui.primary_button(preview, "Create course", self._on_submit, height=48)
        self.submit_btn.pack(side="bottom", fill="x", padx=20, pady=(6, 20))
        self.feedback_label = ui.error_label(preview, font=config.FONT_SMALL,
                                             wraplength=PREVIEW_WIDTH - 44)
        self.feedback_label.pack(side="bottom", anchor="w", padx=20)
        ui.heading_label(preview, "Preview").pack(anchor="w", padx=20, pady=(12, 2))
        self.preview_card = ui.course_card(preview, "", meta="0 assignments", due="Nothing due")
        self.preview_card.pack(fill="x", padx=20, pady=(8, 12))
        ui.body_label(preview, "Then open it to add", font=config.FONT_SMALL, muted=True).pack(
            anchor="w", padx=20, pady=(6, 0))
        for icon, text in (("person", "Students"), ("clipboard", "Assignments"),
                           ("cards", "Study sets")):
            line = ctk.CTkFrame(preview, fg_color="transparent")
            line.pack(anchor="w", padx=20, pady=5)
            SketchIcon(line, icon, size=26, color=config.COLOR_ACCENT, width=2.2).pack(side="left")
            ui.body_label(line, text).pack(side="left", padx=12)

    def _update_preview(self) -> None:
        title = self.title_var.get().strip()
        self.preview_card.configure(
            text=title or "Course title",
            text_color=config.COLOR_TEXT if title else config.COLOR_TEXT_MUTED,
        )
        self.preview_card.configure(description=self.description)

    def on_show(self) -> None:
        self.title_var.set("")
        self.description_box.delete("1.0", "end")
        self._update_preview()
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
            self._show_error("The testteach login is offline, so it can't save courses.")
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
            self._show_error("Couldn't create the course.")
            return

        course = Course.from_row(row)
        self.app.show_view("TeacherDashboardView")
        self.app.set_status(f"Created {course.title}")

    def _show_error(self, text: str) -> None:
        self.feedback_label.configure(text=text)
        self.app.set_status("Course not created")


def _form_problem(title: str, description: str) -> tuple[str, str] | None:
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
