"""Post-login dashboard screen."""

import tkinter as tk
from tkinter import ttk

from app import config
from app.views.base_view import BaseView
from app.courses import COURSES, Course
COLUMNS = 3
CARD_IMAGE_SIZE = (180, 100)


class DashboardView(BaseView):
    def build(self) -> None:
        self.heading_label = ttk.Label(self, text="Dashboard", style="Title.TLabel")
        self.heading_label.pack(anchor="w")

        self.welcome_label = ttk.Label(self, text="", font=config.FONT_BODY)
        self.welcome_label.pack(anchor="w", pady=(4, config.PADDING))

        self.courses_label = ttk.Label(self, text="Courses", font=config.FONT_BODY)
        self.courses_label.pack(anchor="w", pady=(4, 8))

        self.courses_frame = ttk.Frame(self)
        self.courses_frame.pack(fill="both", expand=True, pady=(0, config.PADDING))

        # Keep a reference so Tk does not garbage collect the image.
        w, h = CARD_IMAGE_SIZE
        self._placeholder_image = tk.PhotoImage(width=w, height=h)
        self._placeholder_image.put("#d9dce0", to=(0, 0, w, h))

        # Placeholder courses until enrollment is implemented.
        self._render_courses(["Course 1", "Course 2", "Course 3"])

        ttk.Button(self, text="Log out", command=self._on_logout).pack(anchor="w")

    def _render_courses(self, courses: list[str]) -> None:
        for child in self.courses_frame.winfo_children():
            child.destroy()

        for index, course in enumerate(courses):
            row, col = divmod(index, COLUMNS)
            btn = ttk.Button(
                self.courses_frame,
                text=course,
                image=self._placeholder_image,
                compound="top",
                style="Card.TButton",
                command=lambda name=course: self._on_open_course(name),
            )
            btn.grid(row=row, column=col, padx=(0, config.PADDING), pady=(0, config.PADDING), sticky="nw")

    def on_show(self) -> None:
        user = self.app.current_user or "Guest"
        self.welcome_label.config(text=f"Signed in as {user}")
        self.app.set_status(f"Signed in as {user}")

    def _on_open_course(self, course: str) -> None:
        for item in COURSES:
            if item.title == course:
                view = self.app.views["CourseView"]
                view.set_course(item)
                self.app.show_view("CourseView")
                self.app.set_status(f"Opened {course}")
                return
    def _on_logout(self) -> None:
        self.app.current_user = None
        self.app.show_view("HomeView")
