"""Teacher screen."""

from tkinter import ttk

from app import config
from app.courses import COURSES
from app.views.base_view import BaseView


class TeacherDashboardView(BaseView):
    def build(self) -> None:
        self.heading_label = ttk.Label(
            self, text="Teacher Dashboard", style="Title.TLabel"
        )
        self.heading_label.pack(anchor="w")

        self.welcome_label = ttk.Label(self, text="", font=config.FONT_BODY)
        self.welcome_label.pack(anchor="w", pady=(4, config.PADDING))

        for course in COURSES:
            ttk.Button(
                self,
                text=course.title,
                command=lambda c=course: self._open_course(c),
            ).pack(anchor="w", pady=2)

        ttk.Button(self, text="Log out", command=self._on_logout).pack(anchor="w")

    def on_show(self) -> None:
        user = self.app.current_user or "Guest"
        self.welcome_label.config(text=f"Signed in as {user}")
        self.app.set_status(f"Signed in as {user}")

    def _on_logout(self) -> None:
        self.app.current_user = None
        self.app.show_view("HomeView")

    def _open_course(self, course) -> None:
        view = self.app.views["CourseView"]
        view.set_course(course, can_edit=True, back_view="TeacherDashboardView")
        self.app.show_view("CourseView")