"""Simple status bar shown at the bottom of the main window."""

import tkinter as tk
from tkinter import ttk


class StatusBar(ttk.Frame):
    def __init__(self, parent) -> None:
        super().__init__(parent, style="Status.TFrame", padding=(10, 4))
        self._text = tk.StringVar()
        ttk.Label(self, textvariable=self._text, style="Status.TLabel").pack(side="left")

    def set(self, text: str) -> None:
        self._text.set(text)
