# Live view of a plan being written

import math
import time
import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from app import config, settings
from app.widgets import ui
from app.widgets.bounce import hop, hop_height, shake
from app.widgets.level_path import coin_image
from app.widgets.sketch import (
    Animator, SketchBar, background_of, icon_image, mix, scaling, svg_supported,
)

PENDING, ACTIVE, DONE, FAILED = "pending", "active", "done", "failed"
# Step, label, share of the work
STEPS = (
    ("materials", "Reading your course materials", 5),
    ("levels", "Planning sections and levels", 30),
    ("questions", "Writing questions for each level", 60),
    ("saving", "Saving your plan", 5),
)
ICONS = {"materials": "book", "levels": "nodes", "questions": "question", "saving": "star"}
FACES = {PENDING: config.COLOR_BLUE_LIGHT, ACTIVE: config.COLOR_ACCENT,
         DONE: config.COLOR_TROPHY, FAILED: config.COLOR_ERROR}
MARK_R = 17
MARK_ROOM = 8  # Space to hop
FEED_LINES = 9
TICK_MS = 500
CREEP_MAX = 0.35  # Guess before counts arrive
CREEP_SECONDS = 30


# Small coin that hops while its step runs
class StepMark(tk.Canvas):

    def __init__(self, master, icon: str) -> None:
        s = self.scale = scaling(master)
        self.icon = icon
        self.state = PENDING
        super().__init__(master, width=(MARK_R * 2 + 10) * s, highlightthickness=0, bd=0,
                         height=(MARK_R * 2 + 12 + MARK_ROOM) * s, bg=background_of(master))
        self.show(PENDING)

    def show(self, state: str) -> None:
        changed, self.state = state != self.state, state
        self.delete("all")
        s, r = self.scale, MARK_R * self.scale
        x, y = r + 5 * s, r + (MARK_ROOM + 4) * s
        face = FACES[state]
        if svg_supported(self):
            self.create_image(x - r - 4, y - r - 4, anchor="nw", tags="coin", image=coin_image(
                self, r, 5 * s, face, mix(face, config.COLOR_BG, 0.5)))
            unit = r * 1.15 / 20
            name = "check" if state == DONE else self.icon
            self.create_image(x - 12 * unit, y - 12 * unit, anchor="nw", tags="coin",
                              image=icon_image(self, name, mix(face, "#ffffff", 0.6), 24 * unit,
                                               unit, 2 * unit, 1.6))
        else:
            self.create_oval(x - r, y - r, x + r, y + r, fill=face, outline="", tags="coin")
        self.lift = 0
        if changed and state != PENDING:
            self.hop()

    def hop(self) -> None:
        def step(t: float) -> None:
            lift = round(MARK_ROOM * self.scale * hop_height(t))
            self.move("coin", 0, self.lift - lift)
            self.lift = lift

        if settings.current.animations:
            Animator.of(self).tween(620, step, lambda t: t, key=(id(self), "hop"))


class PlanTimeline(ctk.CTkFrame):

    def __init__(self, master, on_cancel: Callable[[], None],
                 on_retry: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.state = {key: PENDING for key, _label, _share in STEPS}
        self.counts: dict[str, float] = {}
        self.began: dict[str, float] = {}
        self.feed: list[tuple[str, str]] = []  # Kind and text
        self.named = False  # Student picked the name
        self.shown = 0.0
        self._started = 0.0
        self._after: str | None = None
        self._level = self._sections = 0
        self._ticks = 0
        self.columnconfigure(0, weight=2, uniform="half")
        self.columnconfigure(1, weight=3, uniform="half")
        self.rowconfigure(2, weight=1)

        self.title = ui.title_label(self, "")
        self.title.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        self.buttons = ctk.CTkFrame(self, fg_color="transparent")
        self.buttons.grid(row=0, column=1, sticky="e")
        self.retry_btn = ui.primary_button(self.buttons, "Try again", on_retry, width=120)
        self.cancel_btn = ui.secondary_button(self.buttons, "Cancel", on_cancel, width=110)
        self.cancel_btn.pack(side="left")

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        self.bar = SketchBar(head, height=12)
        self.bar.pack(fill="x")
        self.progress_label = ui.body_label(head, muted=True, font=config.FONT_SMALL)
        self.progress_label.pack(side="left")
        self.problem = ui.error_label(head, wraplength=760)

        left = ui.panel(self, strokes=2)
        left.grid(row=2, column=0, sticky="nsew", padx=(0, config.PADDING))
        steps = ui.scrollable(left)
        steps.pack(fill="both", expand=True, padx=14, pady=10)
        self.rows: dict[str, tuple[StepMark, ctk.CTkLabel, ctk.CTkLabel]] = {}
        self.links: dict[str, ctk.CTkFrame] = {}
        for index, (key, label, _share) in enumerate(STEPS):
            mark = StepMark(steps, ICONS[key])
            mark.grid(row=index * 2, column=0, rowspan=1)
            words = ctk.CTkFrame(steps, fg_color="transparent")
            words.grid(row=index * 2, column=1, sticky="sw", padx=(10, 0))
            name = ctk.CTkLabel(words, text=label, font=config.FONT_BODY, anchor="w", height=22)
            name.pack(anchor="w")
            detail = ctk.CTkLabel(words, text="", font=config.FONT_SMALL, height=20, anchor="w",
                                  text_color=config.COLOR_ACCENT_SOFT)
            detail.pack(anchor="w")
            self.rows[key] = (mark, name, detail)
            if index < len(STEPS) - 1:
                link = ctk.CTkFrame(steps, width=4, height=10, corner_radius=2)
                link.grid(row=index * 2 + 1, column=0, sticky="ns")
                self.links[key] = link

        right = ui.panel(self)
        right.grid(row=2, column=1, sticky="nsew")
        right.grid_propagate(False)
        right.pack_propagate(False)
        self.pencil = ui.loader(right, "Thinking")
        self.pencil.pack(anchor="w", padx=20, pady=(14, 0))
        # Oldest lines clip at the top
        lines = self.lines_box = ctk.CTkFrame(right, fg_color="transparent")
        lines.pack(fill="both", expand=True, padx=20, pady=(8, 16))
        lines.pack_propagate(False)
        self.lines = [ctk.CTkLabel(lines, text="", anchor="w", justify="left", height=1)
                      for _ in range(FEED_LINES)]
        lines.bind("<Configure>", lambda e: self._wrap(e.width), add="+")
        self.bind("<Destroy>", lambda _e: self._stop(), add="+")

    def _wrap(self, width: int) -> None:
        room = max(200, round(width / ctk.ScalingTracker.get_widget_scaling(self)) - 10)
        for line in self.lines:
            line.configure(wraplength=room)

    def start(self, title: str) -> None:
        self.title.configure(text=f"Writing {title or 'your plan'}")
        self.named = bool(title)
        self.state = {key: PENDING for key in self.state}
        self.counts, self.began, self.feed = {}, {}, []
        self.shown, self._level, self._sections = 0.0, 0, 0
        self._started = time.monotonic()
        self.problem.pack_forget()
        self.retry_btn.pack_forget()
        self.cancel_btn.configure(text="Cancel")
        for key in self.rows:
            self._paint(key)
            self.rows[key][2].configure(text="")
        self.bar.set(0)
        self.pencil.set_text("Thinking")
        self.pencil.show(anchor="w", padx=20, pady=(14, 0), before=self.lines_box)
        self._begin("materials")
        self._show_feed()
        self._stop()
        self._tick()

    def on_event(self, event: dict) -> None:
        if event.get("thought"):
            self._say("thought", str(event["thought"]))
        step = event.get("step")
        if step not in self.state:
            return
        if event.get("named") and not self.named:
            self.title.configure(text=f"Writing {ui.clip(str(event['named']), 48)}")
        if event.get("section"):
            self._section(step, str(event["section"]))
        if event.get("wrote") and step == "levels":
            self._level += 1
            self._say("level", f"Level {self._level}: {event['wrote']}")
        if event.get("total"):
            done, total = int(event.get("done") or 0), int(event["total"])
            self._begin(step)
            self.counts[step] = min(1.0, done / total)
            self._detail(step, f"{done} of {'about ' if step == 'questions' else ''}{total}")
        if event.get("state") == "started":
            self._begin(step)
        elif event.get("state") == "finished":
            if step == "materials":
                self._found(event)
            self._finish_step(step)
        self._show_progress()

    def _section(self, step: str, topic: str) -> None:
        if step == "levels":
            self._sections += 1
            self._say("section", f"Section {self._sections}: {topic}")
        else:
            self._say("section", f"{topic}: questions ready")

    def _found(self, event: dict) -> None:
        work, courses = int(event.get("assignments") or 0), int(event.get("courses") or 0)
        if courses:
            self._detail("materials", f"{courses} course{'' if courses == 1 else 's'}, "
                                      f"{work} assignment{'' if work == 1 else 's'}")
        else:
            self._detail("materials", "Nothing shared yet, going by your topic")

    def _begin(self, step: str) -> None:
        if self.state[step] == PENDING:
            self.state[step] = ACTIVE
            self.began[step] = time.monotonic()
            self._paint(step)

    def _finish_step(self, step: str) -> None:
        if self.state[step] != DONE:
            self.state[step] = DONE
            self._paint(step)

    def saving(self) -> None:
        for step, _label, _share in STEPS[:-1]:
            self._finish_step(step)
        self._begin("saving")
        self.pencil.set_text("Almost there")
        self._show_progress()

    def fail(self, message: str) -> None:
        self._stop()
        for step, state in self.state.items():
            if state == ACTIVE:
                self.rows[step][0].show(FAILED)
        self.pencil.hide()
        self.problem.configure(text=message)
        self.problem.pack(side="right")
        self.retry_btn.pack(side="left", padx=(0, 8), before=self.cancel_btn)
        shake(self.lines_box)
        self.cancel_btn.configure(text="Back to form")
        self.retry_btn.focus_set()

    def stop(self) -> None:
        self._stop()

    @property
    def failed(self) -> bool:
        return bool(self.problem.winfo_manager())

    def _paint(self, step: str) -> None:
        mark, name, _detail = self.rows[step]
        state = self.state[step]
        mark.show(state)
        name.configure(text_color=config.COLOR_TEXT if state == ACTIVE
                       else config.COLOR_TEXT_MUTED)
        if step in self.links:
            self.links[step].configure(
                fg_color=config.COLOR_ACCENT_DEEP if state == DONE else config.COLOR_BLUE_HOVER)

    def _detail(self, step: str, text: str) -> None:
        self.rows[step][2].configure(text=text)

    def _say(self, kind: str, text: str) -> None:
        self.feed = [*self.feed, (kind, text)][-FEED_LINES:]
        self._show_feed()
        hop(self.lines[0], 8)

    # Newest line at the bottom
    def _show_feed(self) -> None:
        for line in self.lines:
            line.pack_forget()
        newest_first = self.feed[::-1]
        for index, (kind, text) in enumerate(newest_first):
            fresh = index == 0
            color = (config.COLOR_ACCENT if kind == "section" else
                     config.COLOR_ACCENT_SOFT if kind == "level" else
                     config.COLOR_TEXT if fresh else config.COLOR_TEXT_MUTED)
            line = self.lines[index]
            line.configure(text=text, text_color=color,
                           font=(config.FONT_SANS_ITALIC, 15) if kind == "thought"
                           else config.FONT_BODY)
            line.pack(side="bottom", anchor="w", fill="x", pady=(8, 0))

    # Real counts, or a slow guess
    def fraction(self) -> float:
        now, total = time.monotonic(), 0.0
        for step, _label, share in STEPS:
            if self.state[step] == DONE:
                total += share
            elif self.state[step] == ACTIVE:
                waited = now - self.began.get(step, now)
                guess = CREEP_MAX * (1 - math.exp(-waited / CREEP_SECONDS))
                total += share * max(self.counts.get(step, 0.0), guess)
        return min(0.99, total / 100)

    def _show_progress(self) -> None:
        self.shown = max(self.shown, self.fraction())
        self.bar.set(self.shown)
        spent = int(time.monotonic() - self._started)
        self.progress_label.configure(
            text=f"About {round(self.shown * 100)}% done{ui.SEPARATOR}{spent // 60}:{spent % 60:02d}")

    def _tick(self) -> None:
        self._show_progress()
        self._ticks += 1
        # Working steps take turns hopping
        active = [step for step, state in self.state.items() if state == ACTIVE]
        if active and self._ticks % 2 == 0:
            self.rows[active[self._ticks // 2 % len(active)]][0].hop()
        self._after = self.after(TICK_MS, self._tick)

    def _stop(self) -> None:
        if self._after is not None:
            self.after_cancel(self._after)
            self._after = None
