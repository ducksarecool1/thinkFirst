from collections.abc import Callable, Sequence

import customtkinter as ctk

from app import config
from app.widgets import ui
from app.widgets.sketch import background_of, sketch

RAIL_WIDTH = 210


# Vertical tabs, TabBar API
class NavRail(ctk.CTkFrame):

    def __init__(self, master, title: str, tabs: Sequence[tuple[str, str]],
                 command: Callable[[int], None], selected: int = 0) -> None:
        super().__init__(master, fg_color="transparent", width=RAIL_WIDTH)
        self.tabs = [name for name, _icon in tabs]
        self.command = command
        self.selected = selected
        self.rows: list[tuple] = []
        self.counts: list[ctk.CTkLabel] = []

        self.title_label = ui.title_label(self, title)
        self.title_label.pack(anchor="w", padx=(10, 0), pady=(4, 12))
        ctk.CTkLabel(self, text="Menu", font=(config.FONT_SANS_BOLD, 13, "bold"),
                     text_color=config.COLOR_TEXT_MUTED, anchor="w", height=1).pack(
            anchor="w", padx=14, pady=(0, 4))
        for index, (name, icon) in enumerate(tabs):
            self._row(index, name, icon)
        self._paint()

    def _row(self, index: int, name: str, icon: str) -> None:
        row = ctk.CTkFrame(self, fg_color="transparent", corner_radius=14, cursor="hand2",
                           height=44, width=RAIL_WIDTH - 16)
        row.pack(anchor="w", padx=(4, 0), pady=2)
        row.pack_propagate(False)
        sketch(row, width=1.3, hover=True, hover_color=config.COLOR_PURPLE,
               color=lambda i=index, r=row: (config.COLOR_ACCENT if self.selected == i
                                             else background_of(r.master)))
        mark = ui.icon_mark(row, icon, size=20, color=config.COLOR_TEXT_MUTED)
        mark.pack(side="left", padx=(12, 10))
        text = ctk.CTkLabel(row, text=name, font=config.FONT_BODY, anchor="w",
                            text_color=config.COLOR_TEXT_MUTED)
        text.pack(side="left", fill="x", expand=True)
        count = ctk.CTkLabel(row, text="", font=(config.FONT_SANS_BOLD, 13, "bold"),
                             text_color=config.COLOR_ACCENT, width=28)
        count.pack(side="right", padx=(0, 12))
        for widget in (row, mark, text, count):
            widget.bind("<Button-1>", lambda _e, i=index: self.select(i), add="+")
        self.rows.append((row, mark, text))
        self.counts.append(count)

    # Same call shape as TabBar
    def select(self, index: int, notify: bool = True) -> None:
        if index == self.selected:
            return
        self.selected = index
        self._paint()
        self.rows[index][0]._sketch.kick(0.6)
        if notify:
            self.command(index)

    def set_count(self, index: int, count: int | None) -> None:
        self.counts[index].configure(text=str(count) if count else "")

    def _paint(self) -> None:
        for index, (row, mark, text) in enumerate(self.rows):
            on = index == self.selected
            row.configure(fg_color=config.COLOR_BLUE_LIGHT if on else "transparent")
            color = config.COLOR_TEXT if on else config.COLOR_TEXT_MUTED
            text.configure(text_color=color)
            mark.set_color(config.COLOR_ACCENT if on else color, background_of(row))
