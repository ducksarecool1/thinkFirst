import calendar
from collections.abc import Callable, Iterable
from datetime import date

import customtkinter as ctk

from app import config
from app.widgets.sketch import sketch

WEEKDAY_NAMES = ("Su", "Mo", "Tu", "We", "Th", "Fr", "Sa")


class MonthCalendar(ctk.CTkFrame):

    def __init__(
        self,
        master,
        on_pick: Callable[[date], None] | None = None,
        cell_size: int = 36,
        today: date | None = None,
        title_font: tuple = config.FONT_HEADING,
        on_month: Callable[[int, int], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_pick = on_pick
        self.on_month = on_month
        self.cell_size = cell_size
        self.today = today or date.today()
        self.selected: date | None = None
        self.marks: set[date] = set()
        self.mark_colors: dict[date, str] = {}
        self.year, self.month = self.today.year, self.today.month
        self._calendar = calendar.Calendar(firstweekday=6)  # Sunday first

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 6))
        self.prev_btn = self._nav_button(header, "<", lambda: self.step_month(-1))
        self.prev_btn.pack(side="left")
        self.next_btn = self._nav_button(header, ">", lambda: self.step_month(1))
        self.next_btn.pack(side="right")
        self.month_label = ctk.CTkLabel(
            header, text="", font=title_font, text_color=config.COLOR_TEXT
        )
        self.month_label.pack(side="left", expand=True)

        self.grid_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.grid_frame.pack()
        for col, name in enumerate(WEEKDAY_NAMES):
            ctk.CTkLabel(
                self.grid_frame, text=name, width=cell_size, font=config.FONT_SMALL,
                text_color=config.COLOR_TEXT_MUTED,
            ).grid(row=0, column=col, padx=1)

        self.day_buttons: dict[date, ctk.CTkButton] = {}
        self._render()

    def _nav_button(self, master, text: str, command) -> ctk.CTkButton:
        button = ctk.CTkButton(
            master, text=text, width=34, height=34, command=command,
            font=(config.FONT_SANS_BOLD, 14, "bold"),
            fg_color="transparent", hover_color=config.COLOR_HOVER,
            text_color=config.COLOR_TEXT, border_width=0, border_color=config.COLOR_BORDER,
            corner_radius=10,
        )
        sketch(button, width=1.3, hover=True, hover_color=config.COLOR_ACCENT_SOFT)
        return button

    def show_month(self, year: int, month: int) -> None:
        self.year, self.month = year, month
        self._render()

    def step_month(self, delta: int) -> None:
        index = self.year * 12 + (self.month - 1) + delta
        self.show_month(index // 12, index % 12 + 1)
        if self.on_month:
            self.on_month(self.year, self.month)

    def set_marks(self, days: Iterable[date], colors: dict[date, str] | None = None) -> None:
        self.marks = set(days)
        self.mark_colors = dict(colors or {})
        self._render()

    def select(self, day: date | None, notify: bool = False) -> None:
        self.selected = day
        if day is not None and (day.year, day.month) != (self.year, self.month):
            self.year, self.month = day.year, day.month
        self._render()
        if notify and day is not None and self.on_pick:
            self.on_pick(day)

    def _style(self, day: date) -> tuple:
        marked = day in self.marks
        return (day == self.selected, marked, self.mark_colors.get(day) if marked else None,
                day == self.today)

    def _render(self) -> None:
        # same month: keep the buttons and restyle only the days that changed
        same_month = getattr(self, "_shown_month", None) == (self.year, self.month)
        if not same_month:
            for button in self.day_buttons.values():
                button.destroy()
            self.day_buttons = {}
            self._styles: dict[date, tuple] = {}
            self._shown_month = (self.year, self.month)
            self.month_label.configure(text=f"{calendar.month_name[self.month]} {self.year}")

        weeks = self._calendar.monthdatescalendar(self.year, self.month)
        for row, week in enumerate(weeks, start=1):
            for col, day in enumerate(week):
                if day.month != self.month:
                    continue
                style = self._style(day)
                if same_month and self._styles.get(day) == style:
                    continue
                if day in self.day_buttons:
                    self.day_buttons[day].destroy()
                button = self._day_button(day)
                button.grid(row=row, column=col, padx=1, pady=1)
                self.day_buttons[day] = button
                self._styles[day] = style

    def _day_button(self, day: date) -> ctk.CTkButton:
        picked = day == self.selected
        marked = day in self.marks
        is_today = day == self.today
        if picked:
            fg, text_color = config.COLOR_ACCENT, config.COLOR_ON_ACCENT
        else:
            fg, text_color = "transparent", config.COLOR_TEXT
        strong = is_today or marked
        button = ctk.CTkButton(
            self.grid_frame,
            text=str(day.day),
            width=self.cell_size,
            height=self.cell_size - 6,
            corner_radius=12,
            font=(config.FONT_SANS_BOLD, 13, "bold") if strong else (config.FONT_SANS, 13),
            fg_color=fg,
            hover_color=config.COLOR_ACCENT_SOFT if picked else config.COLOR_HOVER,
            text_color=text_color,
            border_width=0,
            border_color=(
                config.COLOR_ACCENT_DEEP if picked
                else self.mark_colors.get(day, config.COLOR_ACCENT) if marked
                else config.COLOR_TEXT_MUTED
            ),
            command=lambda d=day: self.select(d, notify=True),
        )
        if marked or is_today:
            sketch(button, width=1.8 if marked else 1.2, amplitude=0.9)
        return button
