import customtkinter as ctk


class BaseView(ctk.CTkFrame):
    def __init__(self, parent, app) -> None:
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self.build()

    def build(self) -> None:
        """Override in subclasses to create the view's widgets"""

    def on_show(self) -> None:
        """Called each time the view is raised, override as needed"""

    def show_header(self) -> bool:
        """Whether the app's logo bar sits above this view"""
        return True

    def coach_key(self) -> str:
        """Which walkthrough tip belongs to this view as it is now"""
        return type(self).__name__
