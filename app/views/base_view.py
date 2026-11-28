"""Base class for all screens/views in the app."""

from tkinter import ttk

from app import config


class BaseView(ttk.Frame):
    """Subclass this for each screen. Build widgets in `build()`."""

    def __init__(self, parent, app) -> None:
        super().__init__(parent, padding=config.PADDING)
        self.app = app
        self.build()

    def build(self) -> None:
        """Create the view's widgets. Override in subclasses."""

    def on_show(self) -> None:
        """Called each time the view is raised. Override as needed."""
