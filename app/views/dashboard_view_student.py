import customtkinter as ctk

from app import config
from app.views.course_list_view import CourseListView
from app.widgets import ui


class DashboardView(CourseListView):
    empty_text = "You are not in any courses yet. Your teacher adds you to their courses."

    def build(self) -> None:
        self.heading_label = ui.title_label(self, "Dashboard")
        self.heading_label.pack(anchor="w")

        self.welcome_label = ui.body_label(self)
        self.welcome_label.pack(anchor="w", pady=(4, config.PADDING))

        courses_bar = ctk.CTkFrame(self, fg_color="transparent")
        courses_bar.pack(fill="x", pady=(4, 8))
        self.courses_label = ui.body_label(courses_bar, "Courses")
        self.courses_label.pack(side="left")
        self.calendar_btn = ui.secondary_button(
            courses_bar, "Calendar",
            lambda: self.app.views["CalendarView"].open_for("DashboardView", False),
        )
        self.calendar_btn.pack(side="right")

        self.build_course_list()

        ui.secondary_button(self, "Log out", self.app.log_out).pack(anchor="w")
