from tkinter import ttk

from app import config
from app.views.base_view import BaseView


class TeacherDashboardView(BaseView):
    def build(self) -> None:
        self.heading_label = ttk.Label(
            self, text="Teacher Dashboard", style="Title.TLabel"
        )
        self.heading_label.pack(anchor="w")

        self.welcome_label = ttk.Label(self, text="", font=config.FONT_BODY)
        self.welcome_label.pack(anchor="w", pady=(4, config.PADDING))

        ttk.Button(self, text="Log out", command=self.app.log_out).pack(anchor="w")

    def on_show(self) -> None:
        user = self.app.current_user or "Guest"
        self.welcome_label.config(text=f"Signed in as {user}")
        self.app.set_status(f"Signed in as {user}")
