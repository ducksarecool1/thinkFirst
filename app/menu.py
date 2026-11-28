"""Top-level menu bar."""

import tkinter as tk


class MenuBar(tk.Menu):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.app = app

        file_menu = tk.Menu(self, tearoff=False)
        file_menu.add_command(label="Exit", command=app.on_close)
        self.add_cascade(label="File", menu=file_menu)

        help_menu = tk.Menu(self, tearoff=False)
        help_menu.add_command(label="About", command=app.show_about)
        self.add_cascade(label="Help", menu=help_menu)
