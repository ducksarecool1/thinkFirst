import customtkinter as ctk

from app import config
from app.courses import Course
from app.services import SupabaseError, enroll_student, fetch_enrolled_student_ids, fetch_students
from app.views.base_view import BaseView
from app.widgets import ui

NO_STUDENTS_TEXT = "No student accounts yet. Students appear here once they sign up."


class AddStudentView(BaseView):
    """Lists every student account so the teacher can add them to the open course"""

    def build(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, config.PADDING))
        self.heading_label = ui.title_label(header, "Add students")
        self.heading_label.pack(anchor="w")
        ui.body_label(header, "Select Add next to each student who should join this course.").pack(
            anchor="w", pady=(4, 0)
        )

        ui.separator(self).pack(fill="x", pady=(0, config.PADDING))

        self.message_label = ui.body_label(self, muted=True)
        self.message_label.pack(anchor="w", pady=(0, 8))

        self.list_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list_frame.pack(fill="both", expand=True, pady=(0, config.PADDING))
        self.list_frame.columnconfigure(0, weight=1)

        self.done_btn = ui.secondary_button(self, "Done", lambda: self.app.show_view("CourseView"))
        self.done_btn.pack(anchor="w")

        self.course: Course | None = None
        # Student id to its Add button, so a finished request can update the right row
        self.add_buttons: dict[str, ctk.CTkButton] = {}
        # Counts loads so a slow reply for a course opened earlier cannot fill this one
        self._load_id = 0

    def on_show(self) -> None:
        self.course = getattr(self.app.views["CourseView"], "course", None)
        title = self.course.title if self.course else "course"
        self.heading_label.configure(text=f"Add students to {title}")
        self.app.set_status(f"Add students to {title}")
        self._load_students()

    def _load_students(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        self._show_students([], set(), "Loading students...")
        if not self.app.session:
            self.message_label.configure(text="Log in again to add students.")
            return
        if self.course is None or not self.course.id:
            self.message_label.configure(text="Save this course before adding students.")
            return

        token = self.app.session["access_token"]
        course_id = self.course.id

        def work() -> tuple[list[dict], set[str]]:
            students = fetch_students(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token)
            enrolled = fetch_enrolled_student_ids(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, course_id
            )
            return students, enrolled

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
            self.app.set_status("Could not load students")
            return
        students, enrolled = result
        self._show_students(students, enrolled, "" if students else NO_STUDENTS_TEXT)

    def _show_students(self, students: list[dict], enrolled: set[str], message: str) -> None:
        self.message_label.configure(text=message)
        for child in self.list_frame.winfo_children():
            child.destroy()
        self.add_buttons = {}

        for row, student in enumerate(students):
            ui.body_label(self.list_frame, student["username"]).grid(
                row=row, column=0, sticky="w", pady=(0, 8)
            )
            button = ui.primary_button(
                self.list_frame, "Add", lambda s=student: self._on_add(s), width=90
            )
            button.grid(row=row, column=1, sticky="e", pady=(0, 8))
            self.add_buttons[student["id"]] = button
            if student["id"] in enrolled:
                _mark_added(button)

    def _on_add(self, student: dict) -> None:
        button = self.add_buttons.get(student["id"])
        if button is None or ui.is_disabled(button) or self.course is None:
            return
        if not self.app.session:
            self.message_label.configure(text="Log in again to add students.")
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
            # The list was reloaded while the request ran
            return
        # 23505 means the student is in the course already, which is what the teacher wanted
        if error is not None and error.code != "23505":
            ui.set_enabled(button, True)
            button.configure(text="Add")
            self.message_label.configure(text=enrollment_error_text(error))
            self.app.set_status(f"Could not add {student['username']}")
            return
        _mark_added(button)
        self.message_label.configure(text="")
        self.app.set_status(f"Added {student['username']}")


def _mark_added(button: ctk.CTkButton) -> None:
    button.configure(text="Added")
    ui.set_enabled(button, False)


def enrollment_error_text(error: SupabaseError | None) -> str:
    """Turn a failed student list or enrollment request into a message for the teacher"""
    if error is None:
        return "Could not load the students."
    if error.status == 401:
        return "Your session has expired. Log out and sign in again."
    # PGRST202 is PostgREST finding no list_students function to call
    if error.code in ("PGRST202", "PGRST205", "42P01", "42883"):
        return (
            "Adding students is not set up yet. "
            "Run supabase/create_enrollment_policies.sql in Supabase."
        )
    if error.code == "42501" or error.status == 403:
        return "Only the course's teacher can add students to it."
    return str(error)
