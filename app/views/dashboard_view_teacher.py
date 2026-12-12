from app.views.course_list_view import CourseListView
from app.widgets import ui


class TeacherDashboardView(CourseListView):
    is_teacher = True
    empty_text = "No courses yet. Select New course to make your first one."
    no_updates_text = "No hand-ins yet. They show up here as students submit work."
    courses_heading = "Your courses"

    def build_course_actions(self, bar) -> None:
        self.new_course_btn = ui.primary_button(
            bar, "New course", lambda: self.app.show_view("CreateCourseView")
        )
        self.new_course_btn.pack(side="right")
