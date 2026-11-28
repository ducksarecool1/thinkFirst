"""Main application window: owns the menu, view container and status bar."""

import tkinter as tk
from tkinter import ttk, messagebox

from app import __version__, config
from app.menu import MenuBar
from app.views import HomeView
from app.views.base_view import BaseView
from app.widgets import StatusBar


class Application(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(config.APP_NAME)
        self.geometry(config.WINDOW_SIZE)
        self.minsize(*config.MIN_SIZE)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self._setup_style()

        # Layout: menu (top), content container (center), status bar (bottom)
        self.config(menu=MenuBar(self))

        self.container = ttk.Frame(self)
        self.container.pack(fill="both", expand=True)
        self.container.rowconfigure(0, weight=1)
        self.container.columnconfigure(0, weight=1)

        self.status_bar = StatusBar(self)
        self.status_bar.pack(fill="x", side="bottom")

        # Register views here; each is created once and raised on demand.
        self.views: dict[str, BaseView] = {}
        self._register_views(HomeView)

        self.show_view("HomeView")
        self.set_status("Ready")

    # ----- setup -----------------------------------------------------------
    def _setup_style(self) -> None:
        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=config.FONT_TITLE)

    def _register_views(self, *view_classes: type[BaseView]) -> None:
        for view_cls in view_classes:
            view = view_cls(self.container, self)
            view.grid(row=0, column=0, sticky="nsew")
            self.views[view_cls.__name__] = view

    # ----- public API used by views / menu --------------------------------
    def show_view(self, name: str) -> None:
        view = self.views[name]
        view.on_show()
        view.tkraise()

    def set_status(self, text: str) -> None:
        self.status_bar.set(text)

    def show_about(self) -> None:
        messagebox.showinfo(
            "About", f"{config.APP_NAME}\nVersion {__version__}", parent=self
        )

    def on_close(self) -> None:
        self.destroy()
