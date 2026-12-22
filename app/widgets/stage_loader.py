from collections.abc import Callable

import customtkinter as ctk

from app import config
from app.widgets import ui
from app.widgets.sketch import Animator, SketchBar

PENDING, ACTIVE, DONE = "pending", "active", "done"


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

        self.bar = SketchBar(self, width=360, height=8,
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
