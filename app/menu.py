import tkinter as tk

from app import config, settings
from app.widgets.sketch import font_for, scaling


# In-window strip, native menus stay white
class MenuBar(tk.Frame):
    def __init__(self, app) -> None:
        super().__init__(app, bg=config.COLOR_SURFACE)
        self.app = app
        self.font = font_for(app, config.FONT_SMALL)

        file_menu = self._menu("File")
        file_menu.add_command(label="Exit", command=app.on_close)

        self.choices = {
            name: tk.BooleanVar(master=app, value=getattr(settings.current, name))
            for name in ("animations", "squiggles", "walkthrough")
        }
        view_menu = self._menu("View")
        for name, label in (
            ("animations", "Animations"),
            ("squiggles", "Squiggly lines"),
            ("walkthrough", "Guided walkthrough"),
        ):
            view_menu.add_checkbutton(
                label=label, variable=self.choices[name],
                command=lambda n=name: app.set_setting(n, self.choices[n].get()),
            )

        help_menu = self._menu("Help")
        help_menu.add_command(label="About", command=app.show_about)

    def _menu(self, label: str) -> tk.Menu:
        scale = scaling(self.app)
        colors = {"bg": config.COLOR_SURFACE, "fg": config.COLOR_TEXT_MUTED,
                  "activebackground": config.COLOR_HOVER, "activeforeground": config.COLOR_TEXT}
        # Underline gives Alt shortcuts
        button = tk.Menubutton(self, text=label, underline=0, font=self.font, bd=0,
                               relief="flat", highlightthickness=0, padx=round(10 * scale),
                               pady=round(4 * scale), cursor="hand2", **colors)
        button.pack(side="left", padx=(round(6 * scale) if label == "File" else 0, 0))
        menu = tk.Menu(button, tearoff=False, font=self.font, bd=0, relief="flat",
                       activeborderwidth=round(4 * scale), selectcolor=config.COLOR_ACCENT,
                       **{**colors, "bg": config.COLOR_SURFACE_ALT, "fg": config.COLOR_TEXT})
        button.configure(menu=menu)
        return menu

    def sync(self) -> None:
        for name, variable in self.choices.items():
            variable.set(getattr(settings.current, name))
