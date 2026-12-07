import customtkinter as ctk

from app import config


class StatusBar(ctk.CTkFrame):
    def __init__(self, parent) -> None:
        super().__init__(parent, corner_radius=0, fg_color=config.COLOR_SURFACE_ALT)
        self._label = ctk.CTkLabel(
            self, text="", font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED, height=24
        )
        self._label.pack(side="left", padx=10, pady=2)

    def set(self, text: str) -> None:
        self._label.configure(text=text)
