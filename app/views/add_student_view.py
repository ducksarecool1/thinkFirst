import tkinter as tk

import customtkinter as ctk

from app import config
from app.courses import Course
from app.services import SupabaseError, enroll_student, fetch_enrolled_student_ids, fetch_students
from app.services.at_once import at_once
from app.views.base_view import BaseView
from app.widgets import ui
from app.widgets.sketch import card_face, sketch

NO_STUDENTS_TEXT = "No student accounts yet. Students appear here once they sign up."


class AddStudentView(BaseView):

    def build(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, config.PADDING))
        self.heading_label = ui.title_label(header, "Add students")
        self.heading_label.pack(side="left")
        self.done_btn = ui.primary_button(
            header, "Done", lambda: self.app.show_view("CourseView"), width=100)
        self.done_btn.pack(side="right", anchor="n")

        self.panel = ui.panel(self)
        self.panel.pack(fill="both", expand=True)
        bar = ctk.CTkFrame(self.panel, fg_color="transparent")
        bar.pack(fill="x", padx=20, pady=(14, 8))
        self.count_label = ui.split_label(bar, "Students", muted=False,
                                          font=config.FONT_CARD_TITLE)
        self.count_label.pack(side="left")
        self.search_var = tk.StringVar()
        self.search_entry = ui.entry(bar, self.search_var, width=220)
        self.search_label = ui.body_label(bar, "Find", muted=True)
        self.search_var.trace_add("write", lambda *_: self._filter())

        self.message_label = ui.body_label(self.panel, muted=True)
        self.pencil = ui.loader(self.panel, "Loading students", small=True)
        self.list_frame = ui.scrollable(self.panel)
        self.list_frame.pack(fill="both", expand=True, padx=(20, 10), pady=(4, 14))

        self.course: Course | None = None
        self.add_buttons: dict[str, ctk.CTkButton] = {}
        self.rows: list[tuple[str, ctk.CTkFrame]] = []
        self.added: set[str] = set()
        self._load_id = 0

    def on_show(self) -> None:
        self.course = getattr(self.app.views["CourseView"], "course", None)
        title = self.course.title if self.course else "course"
        self.heading_label.configure(text=f"Add students to {title}")
        self.app.set_status(f"Add students to {title}")
        self._load_students()

    def _say(self, text: str) -> None:
        self.message_label.configure(text=text)
        if text:
            self.message_label.pack(anchor="w", padx=20, before=self.list_frame._parent_frame)
        else:
            self.message_label.pack_forget()

    def _load_students(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        self._show_students([], set(), "", loading=True)
        if not self.app.session:
            self._say("Log in again to add students.")
            return
        if self.course is None or not self.course.id:
            self._say("Save this course before adding students.")
            return

        token = self.app.session["access_token"]
        course_id = self.course.id

        def work() -> tuple[list[dict], set[str]]:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            return tuple(at_once(
                lambda: fetch_students(url, key, token),
                lambda: fetch_enrolled_student_ids(url, key, token, course_id)))

        self.app.run_in_background(
            work, lambda result, error: self._on_students_loaded(load_id, result, error)
        )

    def _on_students_loaded(
        self,
        load_id: int,
        result: tuple[list[dict], set[str]] | None,
        error: SupabaseError | None,
    ) -> None:
        if load_id != self._load_id:
            return
        if error is not None or result is None:
            self._show_students([], set(), enrollment_error_text(error))
            self.app.set_status("Couldn't load students")
            return
        students, enrolled = result
        self._show_students(students, enrolled, "" if students else NO_STUDENTS_TEXT)

    def _show_students(
        self, students: list[dict], enrolled: set[str], message: str, loading: bool = False
    ) -> None:
        self._say(message)
        if loading:
            self.pencil.show(before=self.list_frame._parent_frame, anchor="w", padx=20, pady=(0, 8))
        else:
            self.pencil.hide()
        for child in self.list_frame.winfo_children():
            child.destroy()
        self.add_buttons = {}
        self.rows = []
        self.added = {s["id"] for s in students if s["id"] in enrolled}
        self.search_var.set("")
        if students:
            self.search_entry.pack(side="right")
            self.search_label.pack(side="right", padx=(0, 10))
        else:
            self.search_entry.pack_forget()
            self.search_label.pack_forget()

        # Students still to add come first
        for student in sorted(students, key=lambda s: s["id"] in enrolled):
            self._student_row(student)
        self._show_count()
        self._filter()

    def _student_row(self, student: dict) -> None:
        name = student["username"]
        row = ctk.CTkFrame(self.list_frame, fg_color=config.COLOR_BLUE_DEEP, corner_radius=16,
                           border_width=0, border_color=config.COLOR_BORDER)
        card_face(row)
        sketch(row, width=1.2)
        ui.Avatar(row, name, size=32).pack(side="left", padx=(16, 12), pady=(12, 16))
        button = ui.secondary_button(row, "Add", lambda: self._on_add(student), width=90,
                                     height=38)
        button.pack(side="right", padx=(8, 14), pady=(9, 13))
        ui.body_label(row, name, anchor="w").pack(side="left", fill="x", expand=True, pady=(0, 4))
        self.rows.append((name, row))
        self.add_buttons[student["id"]] = button
        if student["id"] in self.added:
            _mark_added(button)

    def _show_count(self) -> None:
        total = len(self.add_buttons)
        self.count_label.configure(
            text=f"Students | {len(self.added)} of {total} added" if total else "Students")

    def _filter(self) -> None:
        typed = self.search_var.get().strip()
        shown = [row for name, row in self.rows if typed.lower() in name.lower()]
        for _name, row in self.rows:
            row.grid_forget()
        for column in range(2):
            self.list_frame.columnconfigure(column, weight=1, uniform="student")
        for index, row in enumerate(shown):
            row.grid(row=index // 2, column=index % 2, sticky="ew", padx=(0, 12), pady=(0, 10))
        if self.rows:
            self.message_label.configure(
                text="" if shown else f"No student matches \"{typed}\".")

    def _on_add(self, student: dict) -> None:
        button = self.add_buttons.get(student["id"])
        if button is None or ui.is_disabled(button) or self.course is None:
            return
        if not self.app.session:
            self._say("Log in again to add students.")
            return

        token = self.app.session["access_token"]
        course_id = self.course.id
        ui.set_enabled(button, False)
        button.configure(text="Adding...")
        self.app.set_status(f"Adding {student['username']}...")
        self.app.run_in_background(
            lambda: enroll_student(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, course_id, student["id"]
            ),
            lambda _result, error: self._on_add_done(student, error),
        )

    def _on_add_done(self, student: dict, error: SupabaseError | None) -> None:
        button = self.add_buttons.get(student["id"])
        if button is None:
            return
        # Ignore duplicate enrollment
        if error is not None and error.code != "23505":
            ui.set_enabled(button, True)
            button.configure(text="Add")
            self._say(enrollment_error_text(error))
            self.app.set_status(f"Couldn't add {student['username']}")
            return
        _mark_added(button)
        self.added.add(student["id"])
        self._show_count()
        self._say("")
        self.app.set_status(f"Added {student['username']}")


def _mark_added(button: ctk.CTkButton) -> None:
    button.configure(text="Added")
    ui.set_enabled(button, False)


def enrollment_error_text(error: SupabaseError | None) -> str:
    if error is None:
        return "Couldn't load the students."
    if error.status == 401:
        return "Your session has expired. Log out and sign in again."
    # Missing script objects
    if error.code in ("PGRST202", "PGRST205", "42P01", "42883"):
        return (
            "Adding students isn't set up yet. Run supabase/create_enrollment_policies.sql in "
            "Supabase."
        )
    if error.code == "42501" or error.status == 403:
        return "Only the course's teacher can add students to it."
    return str(error)
