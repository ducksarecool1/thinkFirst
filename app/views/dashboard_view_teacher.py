from app import config
from app.views.course_list_view import CourseListView
from app.widgets import ui


class TeacherDashboardView(CourseListView):
    is_teacher = True
    empty_text = "No courses yet. Select New course to make your first one."
    no_updates_text = "No hand-ins yet. They show up here as students submit work."
    empty_picture = config.CLASSROOM_FILE

    def stat_cards(self) -> tuple:
        return (("courses", "courses", "board"), ("upcoming", "due soon", "calendar"),
                ("to_score", "to score", "clipboard"), ("updates", "new updates", "note"))

    def build_course_actions(self, bar) -> None:
        self.new_course_btn = ui.primary_button(
            bar, "New course", lambda: self.app.show_view("CreateCourseView")
        )
        self.new_course_btn.pack(side="right")

    def empty_action(self) -> tuple:
        return "New course", lambda: self.app.show_view("CreateCourseView")
