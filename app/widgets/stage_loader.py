# Stage loader and skeleton

import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from app import config, settings
from app.widgets import ui
from app.widgets.sketch import Animator, background_of, mix, rounded_outline

PENDING, ACTIVE, DONE = "pending", "active", "done"


# Staged loading screen
class StageLoader(ctk.CTkFrame):

    def __init__(self, master, stages: list[tuple[str, str]], on_retry: Callable[[], None],
                 on_back: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.stages = stages
        self.state: dict[str, str] = {}
        self.pencil = ui.loader(self, stages[0][1])
        self.pencil.pack(pady=(30, 4))
        self.title = ui.body_label(self, "", muted=True)
        self.title.pack(pady=(0, 14))

        self.list = ctk.CTkFrame(self, fg_color="transparent")
        self.list.pack()
        self.rows: dict[str, tuple[ctk.CTkLabel, ctk.CTkLabel, ctk.CTkLabel]] = {}
        for key, label in stages:
            row = ctk.CTkFrame(self.list, fg_color="transparent")
            row.pack(anchor="w", pady=3)
            mark = ctk.CTkLabel(row, text="○", width=26, font=(config.FONT_SANS_BOLD, 16, "bold"),
                                text_color=config.COLOR_BORDER)
            mark.pack(side="left")
            name = ctk.CTkLabel(row, text=label, font=config.FONT_BODY,
                                text_color=config.COLOR_TEXT_MUTED, anchor="w")
            name.pack(side="left")
            detail = ctk.CTkLabel(row, text="", font=config.FONT_SMALL,
                                  text_color=config.COLOR_ACCENT_SOFT, anchor="w")
            detail.pack(side="left", padx=(10, 0))
            self.rows[key] = (mark, name, detail)

        self.bar = ctk.CTkProgressBar(self, width=360, height=8, corner_radius=4,
                                      fg_color=config.COLOR_SURFACE_ALT,
                                      progress_color=config.COLOR_ACCENT)
        self.bar.pack(pady=(16, 0))
        # Read by screen readers, tests
        self.status_text = ""

        self.problem = ui.error_label(self, wraplength=480)
        self.problem.configure(justify="center")
        self.buttons = ctk.CTkFrame(self, fg_color="transparent")
        self.retry_btn = ui.primary_button(self.buttons, "Try again", on_retry, width=120)
        self.retry_btn.pack(side="left", padx=6)
        self.back_btn = ui.secondary_button(self.buttons, "Back", on_back, width=100)
        self.back_btn.pack(side="left", padx=6)
        self.reset()

    def reset(self, title: str = "") -> None:
        self.state = {key: PENDING for key, _ in self.stages}
        self.title.configure(text=title)
        self.problem.pack_forget()
        self.buttons.pack_forget()
        self.bar.pack(pady=(16, 0))
        self.bar.set(0)
        self.pencil.pack(pady=(30, 4), before=self.title)
        self.set_stage(self.stages[0][0])

    @property
    def failed(self) -> bool:
        return bool(self.problem.winfo_manager())

    def set_stage(self, key: str, detail: str = "", fraction: float | None = None) -> None:
        if key not in self.state:
            return
        reached = False
        for stage_key, _label in self.stages:
            if stage_key == key:
                self.state[stage_key] = ACTIVE
                reached = True
            elif not reached:
                self.state[stage_key] = DONE
            else:
                self.state[stage_key] = PENDING
        for stage_key, label in self.stages:
            mark, name, detail_label = self.rows[stage_key]
            state = self.state[stage_key]
            mark.configure(
                text={PENDING: "○", ACTIVE: "●", DONE: "✓"}[state],
                text_color={PENDING: config.COLOR_BORDER, ACTIVE: config.COLOR_ACCENT,
                            DONE: config.COLOR_ACCENT_SOFT}[state],
            )
            name.configure(text_color=config.COLOR_TEXT if state == ACTIVE
                           else config.COLOR_TEXT_MUTED)
            detail_label.configure(text=detail if stage_key == key else "")
            if state == ACTIVE:
                self.pencil.set_text(label)
                self.status_text = f"{label}. {detail}".strip(". ") if detail else label
        index = [k for k, _ in self.stages].index(key)
        share = (index + (fraction if fraction is not None else 0.3)) / len(self.stages)
        self._slide_bar(min(1.0, share))

    def _slide_bar(self, target: float) -> None:
        start = self.bar.get()
        if target <= start:
            self.bar.set(target)
            return

        def step(t: float) -> None:
            self.bar.set(start + (target - start) * t)

        Animator.of(self).tween(420, step, key=(id(self), "bar"))

    def finish(self) -> None:
        for stage_key in self.state:
            self.state[stage_key] = DONE
        for mark, name, detail in self.rows.values():
            mark.configure(text="✓", text_color=config.COLOR_ACCENT_SOFT)
            name.configure(text_color=config.COLOR_TEXT_MUTED)
            detail.configure(text="")
        self.bar.set(1)

    def fail(self, message: str, can_retry: bool = True) -> None:
        self.pencil.pack_forget()
        self.bar.pack_forget()
        for stage_key, (mark, name, detail) in self.rows.items():
            if self.state[stage_key] == ACTIVE:
                mark.configure(text="✕", text_color=config.COLOR_ERROR)
                detail.configure(text="")
        self.problem.configure(text=message)
        self.problem.pack(pady=(18, 10))
        self.retry_btn.configure(state="normal" if can_retry else "disabled")
        self.buttons.pack()
        self.status_text = message
        self.retry_btn.focus_set()


# Placeholder skeleton blocks
class Skeleton(tk.Canvas):

    PULSE_MS = 1400

    def __init__(self, master, kind: str = "cards", count: int = 6, height: int = 300) -> None:
        self.base = background_of(master)
        super().__init__(master, height=height, bg=self.base, highlightthickness=0, bd=0)
        self.kind = kind
        self.count = count
        self.items: list[int] = []
        self._running = False
        self.bind("<Configure>", lambda _e: self._draw(), add="+")

    def show(self, **pack_options) -> None:
        self.pack(fill="both", expand=True, **pack_options)
        self._running = True
        self._draw()
        self._pulse()

    def hide(self) -> None:
        self._running = False
        self.pack_forget()

    def _blocks(self, width: float) -> list[tuple[float, float, float, float, float]]:
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        gap = 16 * scale
        blocks = []
        if self.kind == "cards":
            card_w, card_h = 214 * scale, 136 * scale
            columns = max(1, int((width + gap) // (card_w + gap)))
            for n in range(self.count):
                row, col = divmod(n, columns)
                x, y = col * (card_w + gap), row * (card_h + gap)
                blocks.append((x, y, x + card_w, y + card_h, 22 * scale))
                blocks.append((x + 18 * scale, y + 18 * scale, x + 90 * scale, y + 30 * scale, 5 * scale))
                blocks.append((x + 18 * scale, y + 40 * scale, x + card_w - 30 * scale,
                               y + 60 * scale, 6 * scale))
        elif self.kind == "rows":
            for n in range(self.count):
                y = n * 58 * scale
                blocks.append((0, y, 40 * scale, y + 40 * scale, 12 * scale))
                blocks.append((54 * scale, y + 4 * scale, width * 0.55, y + 18 * scale, 6 * scale))
                blocks.append((54 * scale, y + 26 * scale, width * 0.35, y + 36 * scale, 5 * scale))
        else:
            blocks.append((0, 0, width, 220 * scale, 22 * scale))
            for n in range(self.count):
                y = 240 * scale + n * 26 * scale
                blocks.append((0, y, width * (0.9 - 0.12 * (n % 3)), y + 14 * scale, 6 * scale))
        return blocks

    def _draw(self) -> None:
        self.delete("all")
        width = max(self.winfo_width(), 200)
        self.items = []
        for x0, y0, x1, y1, radius in self._blocks(width):
            points = rounded_outline(x0, y0, x1, y1, min(radius, (y1 - y0) / 2))
            self.items.append(self.create_polygon(
                *[v for point in points for v in point], fill=config.COLOR_SURFACE_ALT,
                outline="", smooth=False,
            ))

    def _pulse(self) -> None:
        if not self._running or not self.winfo_exists():
            return
        if not settings.current.animations:
            return  # Static, no pulse

        def step(t: float) -> None:
            # Pulse 0 to 1 to 0
            amount = 1 - abs(1 - 2 * t)
            color = mix(config.COLOR_SURFACE_ALT, config.COLOR_HOVER, amount * 0.9)
            for item in self.items:
                self.itemconfigure(item, fill=color)

        Animator.of(self).tween(self.PULSE_MS, step, lambda t: t, key=(id(self), "pulse"),
                                done=self._pulse)
