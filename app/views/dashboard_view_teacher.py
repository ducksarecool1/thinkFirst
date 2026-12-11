import customtkinter as ctk

from app import config
from app.views.course_list_view import CourseListView
from app.widgets import ui


class TeacherDashboardView(CourseListView):
    empty_text = "No courses yet. Select New course to make your first one."

    def build(self) -> None:
        self.heading_label = ui.title_label(self, "Teacher Dashboard")
        self.heading_label.pack(anchor="w")

        self.welcome_label = ui.body_label(self)
        self.welcome_label.pack(anchor="w", pady=(4, config.PADDING))

        courses_bar = ctk.CTkFrame(self, fg_color="transparent")
        courses_bar.pack(fill="x", pady=(4, 8))
        ui.body_label(courses_bar, "Your courses").pack(side="left")
        self.new_course_btn = ui.primary_button(
            courses_bar, "New course", lambda: self.app.show_view("CreateCourseView")
        )
        self.new_course_btn.pack(side="right")
        self.calendar_btn = ui.secondary_button(
            courses_bar, "Calendar",
            lambda: self.app.views["CalendarView"].open_for("TeacherDashboardView", True),
        )
        self.calendar_btn.pack(side="right", padx=(0, 8))

        self.build_course_list()

        ui.secondary_button(self, "Log out", self.app.log_out).pack(anchor="w")
