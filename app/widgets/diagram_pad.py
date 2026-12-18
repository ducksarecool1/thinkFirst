"""The Diagrams tab: write study text with graphs and diagrams in it and watch it draw

The left side is the source, the right side what it looks like. Pick a template to start
from. What's in the editor stays there while the app is open
"""

import customtkinter as ctk

from app import config
from app.diagram_templates import TEMPLATES
from app.widgets import ui
from app.widgets.markdown import Markdown

PREVIEW_MS = 450  # wait this long after the last key before redrawing
START = "Graph with sliders"


class DiagramPad(ctk.CTkFrame):
    def __init__(self, master) -> None:
        super().__init__(master, fg_color="transparent")
        self._preview_after: str | None = None

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 8))
        ui.heading_label(bar, "Diagrams").pack(side="left")
        self.template_var = ctk.StringVar(value=START)
        self.template_menu = ui.option_menu(bar, self.template_var, list(TEMPLATES),
                                            command=self.use_template)
        self.template_menu.pack(side="right")
        ui.body_label(bar, "Start from", muted=True, font=config.FONT_SMALL).pack(side="right",
                                                                                padx=8)

        self.help = ui.body_label(
            self, "Write markdown with maths like x^2 or \\sqrt{x}. A graph or diagram goes in a "
                  "code block marked graph or diagram. docs/diagram_template.md lists every line "
                  "they understand.",
            muted=True, font=config.FONT_SMALL, wraplength=760)
        self.help.pack(anchor="w", pady=(0, 8))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.columnconfigure((0, 1), weight=1, uniform="half")
        body.rowconfigure(1, weight=1)
        ui.body_label(body, "Write", muted=True, font=config.FONT_SMALL).grid(row=0, column=0,
                                                                              sticky="w")
        ui.body_label(body, "Preview", muted=True, font=config.FONT_SMALL).grid(
            row=0, column=1, sticky="w", padx=(config.PADDING, 0))
        self.editor = ui.textbox(body, height=300)
        self.editor.configure(font=("Consolas", 13), wrap="none")
        self.editor.grid(row=1, column=0, sticky="nsew")
        self.editor.bind("<KeyRelease>", lambda _e: self._queue_preview(), add="+")
        self.preview_area = ui.scrollable(body)
        self.preview_area.grid(row=1, column=1, sticky="nsew", padx=(config.PADDING, 0))
        self.preview = Markdown(self.preview_area)
        self.preview.pack(fill="x", padx=(0, 8))

        self.use_template(START)

    @property
    def text(self) -> str:
        return self.editor.get("1.0", "end-1c")

    def set_text(self, text: str) -> None:
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", text)
        self.show_preview()

    def use_template(self, name: str) -> None:
        self.template_var.set(name)
        self.set_text(TEMPLATES.get(name, ""))

    def _queue_preview(self) -> None:
        if self._preview_after is not None:
            self.after_cancel(self._preview_after)
        self._preview_after = self.after(PREVIEW_MS, self.show_preview)

    def show_preview(self) -> None:
        self._preview_after = None
        self.preview.set(self.text)
