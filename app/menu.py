import tkinter as tk

from app import settings


class MenuBar(tk.Menu):
    def __init__(self, app) -> None:
        super().__init__(app)
        self.app = app

        file_menu = tk.Menu(self, tearoff=False)
        file_menu.add_command(label="Exit", command=app.on_close)
        self.add_cascade(label="File", menu=file_menu)

        self.choices = {
            name: tk.BooleanVar(master=app, value=getattr(settings.current, name))
            for name in ("animations", "page_wipe", "squiggles", "walkthrough")
        }
        view_menu = tk.Menu(self, tearoff=False)
        for name, label in (
            ("animations", "Animations"),
            ("page_wipe", "Page wipe"),
            ("squiggles", "Squiggly lines"),
            ("walkthrough", "Guided walkthrough"),
        ):
            view_menu.add_checkbutton(
                label=label, variable=self.choices[name],
                command=lambda n=name: app.set_setting(n, self.choices[n].get()),
            )
        self.add_cascade(label="View", menu=view_menu)

        help_menu = tk.Menu(self, tearoff=False)
        help_menu.add_command(label="About", command=app.show_about)
        self.add_cascade(label="Help", menu=help_menu)

    def sync(self) -> None:
        for name, variable in self.choices.items():
            variable.set(getattr(settings.current, name))
