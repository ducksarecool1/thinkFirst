import calendar
from collections.abc import Callable, Iterable
from datetime import date

import customtkinter as ctk

from app import config

WEEKDAY_NAMES = ("Su", "Mo", "Tu", "We", "Th", "Fr", "Sa")


class MonthCalendar(ctk.CTkFrame):
    """A month grid of day buttons. Days in `marks` get an accent outline, the picked day fills"""

    def __init__(
        self,
        master,
        on_pick: Callable[[date], None] | None = None,
        cell_size: int = 36,
        today: date | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_pick = on_pick
        self.cell_size = cell_size
        self.today = today or date.today()
        self.selected: date | None = None
        self.marks: set[date] = set()
        self.year, self.month = self.today.year, self.today.month
        # Sunday first, like most school calendars here
        self._calendar = calendar.Calendar(firstweekday=6)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 6))
        self.prev_btn = self._nav_button(header, "<", lambda: self.step_month(-1))
        self.prev_btn.pack(side="left")
        self.next_btn = self._nav_button(header, ">", lambda: self.step_month(1))
        self.next_btn.pack(side="right")
        self.month_label = ctk.CTkLabel(
            header, text="", font=config.FONT_BODY, text_color=config.COLOR_TEXT
        )
        self.month_label.pack(side="left", expand=True)

        self.grid_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.grid_frame.pack()
        for col, name in enumerate(WEEKDAY_NAMES):
            ctk.CTkLabel(
                self.grid_frame, text=name, width=cell_size, font=config.FONT_SMALL,
                text_color=config.COLOR_TEXT_MUTED,
            ).grid(row=0, column=col, padx=1)

        # only this month's days, keyed by date so callers and tests can click one
        self.day_buttons: dict[date, ctk.CTkButton] = {}
        self._render()

    def _nav_button(self, master, text: str, command) -> ctk.CTkButton:
        return ctk.CTkButton(
            master, text=text, width=28, height=28, command=command, font=config.FONT_BODY,
            fg_color=config.COLOR_SURFACE, hover_color=config.COLOR_SURFACE_ALT,
            text_color=config.COLOR_TEXT, border_width=1, border_color=config.COLOR_BORDER,
        )

    def show_month(self, year: int, month: int) -> None:
        self.year, self.month = year, month
        self._render()

    def step_month(self, delta: int) -> None:
        index = self.year * 12 + (self.month - 1) + delta
        self.show_month(index // 12, index % 12 + 1)

    def set_marks(self, days: Iterable[date]) -> None:
        self.marks = set(days)
        self._render()

    def select(self, day: date | None, notify: bool = False) -> None:
        self.selected = day
        if day is not None and (day.year, day.month) != (self.year, self.month):
            self.year, self.month = day.year, day.month
        self._render()
        if notify and day is not None and self.on_pick:
            self.on_pick(day)

    def _render(self) -> None:
        for button in self.day_buttons.values():
            button.destroy()
        self.day_buttons = {}
        self.month_label.configure(text=f"{calendar.month_name[self.month]} {self.year}")

        weeks = self._calendar.monthdatescalendar(self.year, self.month)
        for row, week in enumerate(weeks, start=1):
            for col, day in enumerate(week):
                if day.month != self.month:
                    # keeps the grid from jumping when a month has 5 weeks instead of 6
                    continue
                button = self._day_button(day)
                button.grid(row=row, column=col, padx=1, pady=1)
                self.day_buttons[day] = button

    def _day_button(self, day: date) -> ctk.CTkButton:
        picked = day == self.selected
        marked = day in self.marks
        is_today = day == self.today
        if picked:
            fg, text_color = config.COLOR_ACCENT, config.COLOR_ON_ACCENT
        else:
            fg, text_color = "transparent", config.COLOR_TEXT
        border = config.COLOR_ACCENT if marked else (
            config.COLOR_TEXT_MUTED if is_today else config.COLOR_BG
        )
        weight = "bold" if is_today or marked else "normal"
        return ctk.CTkButton(
            self.grid_frame,
            text=str(day.day),
            width=self.cell_size,
            height=self.cell_size - 6,
            corner_radius=6,
            font=(config.FONT_SERIF, 13, weight),
            fg_color=fg,
            hover_color=config.COLOR_SURFACE_ALT,
            text_color=text_color,
            border_width=2 if (marked or is_today) else 0,
            border_color=border,
            command=lambda d=day: self.select(d, notify=True),
        )
