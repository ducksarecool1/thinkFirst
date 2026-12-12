from app.views.course_list_view import CourseListView


class DashboardView(CourseListView):
    empty_text = "You are not in any courses yet. Your teacher adds you to their courses."
    no_updates_text = "Nothing new yet. New assignments and grades show up here."
    courses_heading = "Your courses"
