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

        self.courses_label = ui.body_label(self, "Courses")
        self.courses_label.pack(anchor="w", pady=(4, 8))

        self.build_course_list()

        ui.secondary_button(self, "Log out", self.app.log_out).pack(anchor="w")
