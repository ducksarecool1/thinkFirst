from collections.abc import Callable

import customtkinter as ctk

from app import config
from app.widgets import ui
from app.widgets.sketch import background_of, sketch

SIDEBAR_WIDTH = 210
# Section, then key, label, icon
SECTIONS = (
    ("Main", (("Sets", "Home", "home"), ("Materials", "Home", "home"),
              ("Plans", "Plans", "calendar"),
              ("Focus", "Focus", "timer"))),
    ("Library", (("All", "All sets", "cards"), ("Mine", "Made by you", "person"),
                 ("From classes", "From classes", "board"),
                 ("To review", "To review", "review"),
                 ("In courses", "In your courses", "board"),
                 ("Not shared", "Not in a course", "note"),
                 ("Assigned", "Assigned", "clipboard"))),
    ("Tools", (("Notes", "Notes", "note"),)),
)


class StudySidebar(ctk.CTkFrame):

    def __init__(self, master, on_pick: Callable[[str], None], on_back: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent", width=SIDEBAR_WIDTH)
        self.on_pick = on_pick
        self.selected = ""
        self.rows: dict[str, tuple] = {}

        self.title_label = ui.title_label(self, "Study")
        self.title_label.pack(anchor="w", padx=(10, 0), pady=(4, 8))
        self.back_btn = ui.secondary_button(self, "←  Dashboard", on_back, height=38,
                                            width=SIDEBAR_WIDTH - 16)
        self.back_btn.pack(anchor="w", padx=(4, 0), pady=(0, 10))

        self.headings: list[ctk.CTkLabel] = []
        self.hidden: set[str] = set()
        self._tight = False
        for heading, items in SECTIONS:
            label = ctk.CTkLabel(self, text=heading, font=(config.FONT_SANS_BOLD, 13, "bold"),
                                 text_color=config.COLOR_TEXT_MUTED, anchor="w", height=1)
            label.pack(anchor="w", padx=14, pady=(10, 4))
            self.headings.append(label)
            for key, label, icon in items:
                self._row(key, label, icon)
        ui.on_cramped(self, 560, self._squeeze)

    # Drop rows a role can't use
    def hide(self, keys: set[str]) -> None:
        if keys == self.hidden:
            return
        self.hidden = set(keys)
        for heading in self.headings:
            heading.pack_forget()
        for row, _mark, _text in self.rows.values():
            row.pack_forget()
        for heading, (_title, items) in zip(self.headings, SECTIONS):
            heading.pack(anchor="w", padx=14, pady=(3, 0) if self._tight else (10, 4))
            for key, _label, _icon in items:
                if key not in self.hidden:
                    self.rows[key][0].pack(anchor="w", padx=(4, 0), pady=0 if self._tight else 1)

    # Every row fits short windows
    def _squeeze(self, tight: bool) -> None:
        self._tight = tight
        self.back_btn.pack_configure(pady=(0, 2 if tight else 10))
        for label in self.headings:
            label.pack_configure(pady=(3, 0) if tight else (10, 4))
        for key, (row, _mark, _text) in self.rows.items():
            row.configure(height=31 if tight else 38)
            if key not in self.hidden:
                row.pack_configure(pady=0 if tight else 1)

    def _row(self, key: str, label: str, icon: str) -> None:
        # Fixed width for CTk canvas
        row = ctk.CTkFrame(self, fg_color="transparent", corner_radius=14, cursor="hand2",
                           height=38, width=SIDEBAR_WIDTH - 16)
        row.pack(anchor="w", padx=(4, 0), pady=1)
        row.pack_propagate(False)
        # Outline chosen row only
        sketch(row, width=1.3, hover=True, hover_color=config.COLOR_PURPLE,
               color=lambda k=key, r=row: (config.COLOR_ACCENT if self.selected == k
                                           else background_of(r.master)))
        mark = ui.icon_mark(row, icon, size=18, color=config.COLOR_TEXT_MUTED)
        mark.pack(side="left", padx=(10, 8))
        text = ctk.CTkLabel(row, text=label, font=config.FONT_BODY, anchor="w", height=1,
                            text_color=config.COLOR_TEXT_MUTED)
        text.pack(side="left", fill="x", expand=True, padx=(0, 16))
        for widget in (row, mark, text):
            widget.bind("<Button-1>", lambda _e, k=key: self.on_pick(k), add="+")
        self.rows[key] = (row, mark, text)

    def select(self, key: str) -> None:
        self.selected = key
        for name, (row, mark, text) in self.rows.items():
            on = name == key
            fill = config.COLOR_BLUE_LIGHT if on else "transparent"
            row.configure(fg_color=fill)
            color = config.COLOR_TEXT if on else config.COLOR_TEXT_MUTED
            text.configure(text_color=color)
            mark.set_color(config.COLOR_ACCENT if on else color, background_of(row))
