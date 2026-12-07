from app import config
from app.views.base_view import BaseView
from app.widgets import ui


class TeacherDashboardView(BaseView):
    def build(self) -> None:
        self.heading_label = ui.title_label(self, "Teacher Dashboard")
        self.heading_label.pack(anchor="w")

        self.welcome_label = ui.body_label(self)
        self.welcome_label.pack(anchor="w", pady=(4, config.PADDING))

        ui.secondary_button(self, "Log out", self.app.log_out).pack(anchor="w")

    def on_show(self) -> None:
        user = self.app.current_user or "Guest"
        self.welcome_label.configure(text=f"Signed in as {user}")
        self.app.set_status(f"Signed in as {user}")
