import time
from datetime import date

import customtkinter as ctk

from app import config
from app.views.study_tabs.today_panel import open_work
from app.widgets import ui
from app.widgets.focus_ring import FocusRing

MODES = {"Focus": 25 * 60, "Break": 5 * 60}


def format_clock(seconds: float) -> str:
    seconds = max(0, round(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class FocusTab:

    def _build_focus(self, tab) -> None:
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(0, weight=1)
        timer = self.timer_panel = ctk.CTkFrame(tab, fg_color="transparent")
        timer.grid(row=0, column=0, sticky="n", padx=(0, config.PADDING))
        ui.body_label(timer, "Work on one thing, then take a short break.", muted=True,
                      font=config.FONT_SMALL).pack(anchor="w")
        self.ring = FocusRing(timer, size=200)
        self.ring.pack(pady=(8, 6))
        modes = ctk.CTkFrame(timer, fg_color="transparent")
        modes.pack(pady=(0, 6))
        self.mode_buttons = {}
        for name, seconds in MODES.items():
            button = ui.link_button(modes, f"{name} {seconds // 60}",
                                    lambda n=name: self.set_mode(n))
            button.pack(side="left", padx=4)
            self.mode_buttons[name] = button
        controls = ctk.CTkFrame(timer, fg_color="transparent")
        controls.pack(pady=(0, 6))
        self.start_btn = ui.primary_button(controls, "Start", self.toggle_timer, width=100)
        self.start_btn.pack(side="left", padx=(0, 8))
        self.reset_btn = ui.secondary_button(controls, "Reset", self.reset_timer, width=90)
        self.reset_btn.pack(side="left")
        self.sessions_label = ui.body_label(timer, muted=True, font=config.FONT_SMALL)
        self.sessions_label.pack(pady=(4, 0))

        work = self.up_next_panel = ui.panel(tab)
        work.grid(row=0, column=1, sticky="nsew")
        ui.heading_label(work, "Up next").pack(anchor="w", padx=18, pady=(10, 0))
        self.up_next_message = ui.body_label(work, muted=True, wraplength=380)
        self.up_next_message.pack(anchor="w", padx=18)
        self.up_next_list = ui.scrollable(work)
        self.up_next_list._parent_frame.pack(fill="both", expand=True, padx=(8, 4), pady=(4, 10))
        self.up_next_fill = ui.fill_under(
            self.up_next_list, "timer", "Pick something to work on",
            [("Review due cards", self.review_due),
             ("Open your plans", lambda: self.show_tab("Plans"))])
        self.up_next_buttons: dict[str, ctk.CTkFrame] = {}
        self.assigned_icon = ui.assignment_icon((24, 28))
        self.overdue_icon = ui.assignment_icon((24, 28), overdue=True)
        self._show_timer()

    def set_mode(self, mode: str) -> None:
        self._pause()
        self.mode = mode
        self.remaining = float(MODES[mode])
        self._show_timer()

    def toggle_timer(self) -> None:
        if self._deadline is None:
            self._deadline = time.monotonic() + self.remaining
            self._tick()
        else:
            self._pause()
        self._show_timer()

    def reset_timer(self) -> None:
        self.set_mode(self.mode)

    def _pause(self) -> None:
        if self._deadline is not None:
            self.remaining = max(0.0, self._deadline - time.monotonic())
            self._deadline = None
        if self._timer_after is not None:
            self.after_cancel(self._timer_after)
            self._timer_after = None

    def _tick(self) -> None:
        self._timer_after = None
        if self._deadline is None:
            return
        self.remaining = max(0.0, self._deadline - time.monotonic())
        if self.remaining <= 0:
            self._finish()
            return
        self._show_timer()
        # Wake after whole second
        self._timer_after = self.after(int((self.remaining % 1) * 1000) + 20, self._tick)

    def _finish(self) -> None:
        self._deadline = None
        if self.mode == "Focus":
            today = date.today()
            self.sessions[today] = self.sessions.get(today, 0) + 1
            self.app.set_status("Focus session done. Take a break.")
            next_mode = "Break"
        else:
            self.app.set_status("Break's over. Ready for another one?")
            next_mode = "Focus"
        self.bell()
        self.set_mode(next_mode)
        self._show_stats(open_work(self.assignments, self.submissions, self.is_teacher))

    def _show_timer(self) -> None:
        running = self._deadline is not None
        if running:
            caption = "focusing" if self.mode == "Focus" else "on a break"
        else:
            caption = "paused" if self.remaining < MODES[self.mode] else "ready"
        self.ring.set(self.remaining / MODES[self.mode], format_clock(self.remaining), caption)
        self.start_btn.configure(text="Pause" if running else "Start")
        for name, button in self.mode_buttons.items():
            button.configure(text_color=config.COLOR_ACCENT if name == self.mode
                             else config.COLOR_TEXT_MUTED)
        done = self.sessions.get(date.today(), 0)
        self.sessions_label.configure(
            text=f"{done} focus session{'' if done == 1 else 's'} today"
        )
