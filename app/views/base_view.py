import customtkinter as ctk


class BaseView(ctk.CTkFrame):
    _follows = False  # Sized with the window

    def __init__(self, parent, app) -> None:
        super().__init__(parent, fg_color="transparent")
        self.app = app
        self.build()

    def build(self) -> None:
        """Build widgets"""

    def on_show(self) -> None:
        """Run on show"""

    def show_header(self) -> bool:
        return True

    # Element a clicked card grows into
    def morph_target(self):
        return self

    # Tour key for view
    def coach_key(self) -> str:
        return type(self).__name__
