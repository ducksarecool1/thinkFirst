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
