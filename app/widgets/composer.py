import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from app import config
from app.widgets import ui
from app.widgets.sketch import card_face, sketch


# One line until clicked
class Composer(ctk.CTkFrame):

    def __init__(self, master, prompt: str, on_post: Callable[[], None],
                 course_var: tk.StringVar | None = None) -> None:
        super().__init__(master, fg_color=config.COLOR_BLUE_DEEP, corner_radius=18,
                         border_width=0, border_color=config.COLOR_BORDER)
        card_face(self)
        sketch(self, width=1.4, hover=True, hover_color=config.COLOR_PURPLE)
        self.is_open = False
        self.reason = ""

        self.line = ctk.CTkFrame(self, fg_color="transparent", cursor="hand2")
        self.avatar = ui.Avatar(self.line, size=32)
        self.avatar.pack(side="left", padx=(0, 12))
        self.prompt = ui.body_label(self.line, prompt, muted=True, anchor="w")
        self.prompt.pack(side="left", fill="x", expand=True)
        for widget in (self, self.line, self.avatar, self.avatar.label, self.prompt):
            widget.bind("<Button-1>", lambda _e: self.open(), add="+")

        self.form = ctk.CTkFrame(self, fg_color="transparent")
        self.course_menu = None
        if course_var is not None:
            top = ctk.CTkFrame(self.form, fg_color="transparent")
            top.pack(fill="x", pady=(0, 10))
            ui.body_label(top, "Post to").pack(side="left", padx=(0, 10))
            self.course_menu = ui.option_menu(top, course_var, [course_var.get()])
            self.course_menu.pack(side="left")
        self.box = ui.textbox(self.form, 74)
        self.box.pack(fill="x")
        buttons = ctk.CTkFrame(self.form, fg_color="transparent")
        buttons.pack(fill="x", pady=(10, 0))
        self.post_btn = ui.primary_button(buttons, "Post", on_post, width=90)
        self.post_btn.pack(side="right")
        self.cancel_btn = ui.secondary_button(buttons, "Cancel", self.cancel, width=90)
        self.cancel_btn.pack(side="right", padx=(0, 10))

        self.error = ui.error_label(self, font=config.FONT_SMALL, wraplength=420, anchor="w")
        ui.wrap_to(self.error, self, 50)
        self.close()

    def open(self) -> None:
        if self.is_open or self.reason:
            return
        self.is_open = True
        self.line.pack_forget()
        self.form.pack(fill="x", padx=18, pady=(14, 18))
        self.box.focus_set()

    def close(self) -> None:
        self.is_open = False
        self.form.pack_forget()
        self.line.pack(fill="x", padx=16, pady=(10, 14))

    def cancel(self) -> None:
        self.box.delete("1.0", "end")
        self.say("")
        self.close()

    def text(self) -> str:
        return self.box.get("1.0", "end").strip()

    def say(self, text: str) -> None:
        self.error.configure(text=text)
        if text:
            self.error.pack(side="bottom", anchor="w", padx=20, pady=(0, 14))
        else:
            self.error.pack_forget()

    def refuse(self, problem: str) -> None:
        self.say(problem)
        self._sketch.kick(1.0)
        self.box.focus_set()

    # Turn posting off with reason
    def lock(self, reason: str) -> None:
        self.reason = reason
        self.say(reason)
        ui.set_enabled(self.post_btn, not reason)
        if reason:
            self.close()
