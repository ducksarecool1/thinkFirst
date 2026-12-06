import tkinter as tk
from tkinter import ttk

from app import config
from app.services import SupabaseError, fetch_courses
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

        self.courses_status_label = ttk.Label(
            self, text="", font=config.FONT_BODY, foreground=config.COLOR_TEXT_MUTED
        )
        self.courses_status_label.pack(anchor="w", pady=(0, 8))

        self.courses_frame = ttk.Frame(self)
        self.courses_frame.pack(fill="both", expand=True, pady=(0, config.PADDING))

        # Keep a reference so Tk does not garbage collect the image
        w, h = CARD_IMAGE_SIZE
        self._placeholder_image = tk.PhotoImage(width=w, height=h)
        self._placeholder_image.put("#d9dce0", to=(0, 0, w, h))

        ttk.Button(self, text="Log out", command=self.app.log_out).pack(anchor="w")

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
        self._load_courses()

    def _load_courses(self) -> None:
        self._render_courses([])
        session = self.app.session
        if session is None:
            self.courses_status_label.config(text="Sign in to see your courses.")
            return

        self.courses_status_label.config(text="Loading courses...")
        self.app.run_in_background(
            lambda: fetch_courses(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, session["access_token"]
            ),
            lambda courses, error: self._on_courses_loaded(session, courses, error),
        )

    def _on_courses_loaded(
        self, session: dict, courses: list[dict] | None, error: SupabaseError | None
    ) -> None:
        # The user may have logged out or switched accounts while the request was running
        if self.app.session is not session:
            return
        if error is not None:
            self.courses_status_label.config(text=f"Could not load courses. {error}")
            return
        if not courses:
            self.courses_status_label.config(text="You are not enrolled in any courses yet.")
            return

        self.courses_status_label.config(text="")
        self._render_courses([course["title"] for course in courses])

    def _on_open_course(self, course: str) -> None:
        self.app.set_status(f"Opened {course}")
