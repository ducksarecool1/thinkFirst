import customtkinter as ctk

from app import config
from app.courses import Course
from app.services import SupabaseError, fetch_courses
from app.views.base_view import BaseView
from app.widgets import ui


class CourseListView(BaseView):
    """A dashboard that loads the signed-in user's courses from Supabase each time it is shown

    Row-level security decides which courses come back: a teacher gets the courses they own,
    a student the ones they are enrolled in
    """

    # Set by each dashboard
    empty_text = "No courses yet."

    def build_course_list(self) -> None:
        """Create the message and card grid, call from build() where the list should go"""
        # Packed above the cards only while there is something to say
        self.courses_message = ui.body_label(self, muted=True)

        self.courses_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.courses_frame.pack(fill="both", expand=True, pady=(0, config.PADDING))

        self.courses: list[Course] = []
        # Counts course loads so a slow reply for an earlier sign-in cannot overwrite a newer one
        self._load_id = 0

    def on_show(self) -> None:
        user = self.app.current_user or "Guest"
        self.welcome_label.configure(text=f"Signed in as {user}")
        self.app.set_status(f"Signed in as {user}")
        self._load_courses()

    def _load_courses(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        self._show_courses([], "Loading courses...")
        if not self.app.session:
            self.courses_message.configure(text="Log in again to see your courses.")
            return
        if self.app.session.get("offline"):
            self._show_courses([], OFFLINE_TEXT)
            return

        token = self.app.session["access_token"]
        self.app.run_in_background(
            lambda: fetch_courses(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token),
            lambda rows, error: self._on_courses_loaded(load_id, rows, error),
        )

    def _on_courses_loaded(
        self, load_id: int, rows: list[dict] | None, error: SupabaseError | None
    ) -> None:
        if load_id != self._load_id:
            return
        if error is not None:
            self._show_courses([], course_error_text(error))
            self.app.set_status("Could not load courses")
            return
        courses = [Course.from_row(row) for row in rows or []]
        self._show_courses(courses, "" if courses else self.empty_text)

    def _show_courses(self, courses: list[Course], message: str) -> None:
        self.courses = courses
        self.courses_message.configure(text=message)
        if message:
            self.courses_message.pack(anchor="w", before=self.courses_frame, pady=(0, 8))
        else:
            self.courses_message.pack_forget()
        ui.fill_course_grid(self.courses_frame, courses, self._on_open_course)

    def _on_open_course(self, course: Course) -> None:
        self.app.views["CourseView"].set_course(course, back_view=type(self).__name__)
        self.app.show_view("CourseView")
        self.app.set_status(f"Opened {course.title}")


OFFLINE_TEXT = "The testteach login is offline, so no courses load. Use a real account for data."


def course_error_text(error: SupabaseError) -> str:
    """Turn a failed courses request into a message for the user"""
    if error.status == 401:
        return "Your session has expired. Log out and sign in again."
    # 42501 is Postgres refusing the row under row-level security
    if error.code == "42501" or error.status == 403:
        return "Only teacher accounts can create courses."
    # PGRST205 means PostgREST has no courses table to talk to
    if error.code in ("PGRST205", "42P01"):
        return "The courses table is missing. Run supabase/create_courses_table.sql in Supabase."
    return str(error)
