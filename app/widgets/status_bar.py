"""Simple status bar shown at the bottom of the main window."""

import tkinter as tk
from tkinter import ttk


class StatusBar(ttk.Frame):
    def __init__(self, parent) -> None:
        super().__init__(parent, relief="sunken", padding=(6, 2))
        self._text = tk.StringVar()
        ttk.Label(self, textvariable=self._text).pack(side="left")

    def set(self, text: str) -> None:
        self._text.set(text)
