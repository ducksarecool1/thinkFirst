import customtkinter as ctk

from app import config
from app.courses import COURSES, Course
from app.views.base_view import BaseView
from app.widgets import ui

COLUMNS = 3
CARD_SIZE = (200, 110)


class DashboardView(BaseView):
    def build(self) -> None:
        self.heading_label = ui.title_label(self, "Dashboard")
        self.heading_label.pack(anchor="w")

        self.welcome_label = ui.body_label(self)
        self.welcome_label.pack(anchor="w", pady=(4, config.PADDING))

        self.courses_label = ui.body_label(self, "Courses")
        self.courses_label.pack(anchor="w", pady=(4, 8))

        self.courses_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.courses_frame.pack(fill="both", expand=True, pady=(0, config.PADDING))

        ui.secondary_button(self, "Log out", self.app.log_out).pack(anchor="w")

        # Courses come from app/courses.py until the Supabase courses table exists
        self._render_courses(COURSES)

    def _render_courses(self, courses: list[Course]) -> None:
        for child in self.courses_frame.winfo_children():
            child.destroy()

        width, height = CARD_SIZE
        for index, course in enumerate(courses):
            row, col = divmod(index, COLUMNS)
            card = ui.secondary_button(
                self.courses_frame,
                course.title,
                lambda c=course: self._on_open_course(c),
                width=width,
                height=height,
                corner_radius=10,
            )
            card.grid(
                row=row,
                column=col,
                padx=(0, config.PADDING),
                pady=(0, config.PADDING),
                sticky="nw",
            )

    def on_show(self) -> None:
        user = self.app.current_user or "Guest"
        self.welcome_label.configure(text=f"Signed in as {user}")
        self.app.set_status(f"Signed in as {user}")

    def _on_open_course(self, course: Course) -> None:
        self.app.views["CourseView"].set_course(course)
        self.app.show_view("CourseView")
        self.app.set_status(f"Opened {course.title}")
