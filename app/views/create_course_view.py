import tkinter as tk

import customtkinter as ctk

from app import config
from app.courses import MAX_DESCRIPTION_LENGTH, MAX_TITLE_LENGTH, Course
from app.services import SupabaseError, create_course
from app.views.base_view import BaseView
from app.views.course_list_view import course_error_text
from app.widgets import ui

DESCRIPTION_HEIGHT = 140  # the least it gets; it grows with the window
PREVIEW_WIDTH = 300
PREVIEW_DESCRIPTION = 220  # characters of description shown under the preview card


class CreateCourseView(BaseView):
    def build(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, config.PADDING))

        ui.title_label(header, "New course").pack(anchor="w")
        ui.body_label(header, "Give the course a title and a short description.").pack(
            anchor="w", pady=(4, 0)
        )


        self.feedback_label = ui.error_label(self)
        self.feedback_label.pack(side="bottom", anchor="w", pady=(config.PADDING, 0))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        form = ctk.CTkFrame(body, fg_color="transparent")
        form.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING * 2))
        form.columnconfigure(1, weight=1)
        # the description takes whatever height is left, rather than leaving it empty under the form
        form.rowconfigure(1, weight=1)

        self.title_var = tk.StringVar()
        ui.body_label(form, "Title").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 8))
        self.title_entry = ui.entry(form, self.title_var)
        self.title_entry.grid(row=0, column=1, sticky="ew", pady=(0, 8))

        ui.body_label(form, "Description").grid(
            row=1, column=0, sticky="nw", padx=(0, 8), pady=(0, 8)
        )
        self.description_box = ui.textbox(form, DESCRIPTION_HEIGHT)
        self.description_box.grid(row=1, column=1, sticky="nsew", pady=(0, 8))

        self.title_entry.bind("<Return>", lambda _e: self.description_box.focus_set())
        self.description_box.bind("<Key>", lambda _e: ui.clear_invalid(self.description_box))
        # <Key> fires before the character lands in the box, so the preview listens on release
        self.description_box.bind("<KeyRelease>", lambda _e: self._update_preview(), add="+")
        self.title_var.trace_add("write", lambda *_a: self._update_preview())

        preview = ui.panel(body, width=PREVIEW_WIDTH)
        preview.grid(row=0, column=1, sticky="nsew")
        preview.pack_propagate(False)
        ui.heading_label(preview, "Preview").pack(anchor="w", padx=20, pady=(14, 2))
        ui.body_label(
            preview, "How the course shows up on dashboards", muted=True, font=config.FONT_SMALL
        ).pack(anchor="w", padx=20)
        self.preview_card = ui.course_card(preview, "")
        self.preview_card.pack(anchor="w", padx=20, pady=(16, 12))
        self.preview_description = ui.body_label(
            preview, muted=True, wraplength=PREVIEW_WIDTH - 44
        )
        self.preview_description.pack(anchor="w", padx=20)
        ui.body_label(
            preview, "Once it's made, open it to add students and assignments.",
            font=config.FONT_SMALL, muted=True, wraplength=PREVIEW_WIDTH - 44,
        ).pack(side="bottom", anchor="w", padx=20, pady=(0, 18))

        buttons = ctk.CTkFrame(form, fg_color="transparent")
        buttons.grid(row=2, column=1, sticky="e")
        self.cancel_btn = ui.secondary_button(
            buttons, "Cancel", lambda: self.app.show_view("TeacherDashboardView")
        )
        self.cancel_btn.pack(side="left", padx=(0, 8))
        self.submit_btn = ui.primary_button(buttons, "Create course", self._on_submit)
        self.submit_btn.pack(side="left")

    def _update_preview(self) -> None:
        title = self.title_var.get().strip()
        self.preview_card.configure(
            text=title or "Course title",
            text_color=config.COLOR_TEXT if title else config.COLOR_TEXT_MUTED,
        )
        description = self.description
        if len(description) > PREVIEW_DESCRIPTION:
            description = description[:PREVIEW_DESCRIPTION].rstrip() + "…"
        self.preview_description.configure(text=description)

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
