"""Study text drawn with its markdown, maths symbols, graphs and diagrams

Markdown(master, text) is a drop-in for a wrapped CTkLabel: set(text) changes what it says.
Runs of text go into read-only tk.Text widgets (which wrap and style mixed runs well), each
kept exactly as tall as its wrapped text; ```graph and ```diagram blocks become GraphView and
DiagramView between them
"""

import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from app import config
from app.mathtext import Block, parse
from app.widgets.graph_view import DiagramView, GraphView
from app.widgets.sketch import background_of, font_for

# Cambria ships with Windows and has the symbols mathtext makes. Not Cambria Math: its line
# height is several times the text, so every line with a formula in it gaps open
MATH_FAMILY = "Cambria"
CODE_FAMILY = "Consolas"
TEXT_KINDS = ("paragraph", "heading", "bullet", "number", "quote", "math")
HEADING_SCALE = {1: 1.35, 2: 1.2, 3: 1.08}


class _TextRun(tk.Text):
    """Read-only text that is always exactly as tall as its wrapped lines"""

    def __init__(self, holder: tk.Frame, background: str, code: bool = False) -> None:
        super().__init__(holder, wrap="word", bd=0, highlightthickness=0, height=1, padx=0,
                         pady=0, bg=background, cursor="arrow", relief="flat",
                         selectbackground=config.COLOR_ACCENT_HOVER,
                         inactiveselectbackground=config.COLOR_ACCENT_HOVER,
                         selectforeground=config.COLOR_TEXT, insertwidth=0, takefocus=0)
        self.holder = holder
        self._width = -1
        self._fit_pending = False
        self.bind("<Configure>", self._configured, add="+")
        # no typing into it, but selecting and copying still work
        self.bind("<Key>", lambda e: None if (e.state & 0x4) else "break", add="+")

    def _configured(self, event) -> None:
        if event.width != self._width:
            self._width = event.width
            self.fit()

    def fit(self) -> None:
        if not self._fit_pending:
            self._fit_pending = True
            self.after_idle(self._fit)

    def _fit(self) -> None:
        self._fit_pending = False
        if not self.winfo_exists():
            return
        try:
            pixels = int(self.tk.call(self._w, "count", "-update", "-ypixels", "1.0", "end"))
        except (tk.TclError, ValueError):
            return
        pixels = max(4, pixels)
        if abs(self.holder.winfo_reqheight() - pixels) > 1:
            self.holder.configure(height=pixels)


class Markdown(ctk.CTkFrame):
    def __init__(
        self, master, text: str = "", font: tuple = config.FONT_BODY,
        color: str = config.COLOR_TEXT, justify: str = "left", pictures: bool = True,
        picture_height: int | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.font_spec = font
        self.color = color
        self.justify = justify
        self.pictures = pictures  # False: graphs and diagrams show as a one-line mention
        self.picture_height = picture_height  # None: their usual size
        self.text = ""
        self._click: Callable[[], None] | None = None
        self.text_widgets: list[_TextRun] = []
        self.pictures_shown: list[GraphView | DiagramView] = []
        self.set(text)

    def cget(self, key):
        if key == "text":
            return self.text
        return super().cget(key)

    def configure(self, require_redraw=False, **kwargs):
        # lets it stand in for a label: .configure(text=..., text_color=...)
        text = kwargs.pop("text", None)
        color = kwargs.pop("text_color", None)
        if kwargs:
            super().configure(require_redraw=require_redraw, **kwargs)
        if text is not None or color is not None:
            self.set(self.text if text is None else text, color)

    def set(self, text: str, color: str | None = None) -> None:
        if color is not None:
            self.color = color
        self.text = text or ""
        for child in self.winfo_children():
            child.destroy()
        self.text_widgets = []
        self.pictures_shown = []
        group: list[Block] = []
        for block in parse(self.text):
            if block.kind in TEXT_KINDS or (not self.pictures and block.kind in ("graph",
                                                                                   "diagram")):
                group.append(block)
                continue
            self._text_group(group)
            group = []
            self._special(block)
        self._text_group(group)
        if self._click is not None:
            self.bind_click(self._click)

    def has_pictures(self) -> bool:
        return any(block.kind in ("graph", "diagram") for block in parse(self.text))

    def bind_click(self, callback: Callable[[], None]) -> None:
        """Clicking the text (not a graph) calls callback: a flashcard flips"""
        self._click = callback
        for widget in [self, *self.text_widgets]:
            widget.bind("<Button-1>", lambda _e: callback(), add="+")

    # ------------------------------------------------------------------------ text
    def _fonts(self, widget) -> dict:
        family, size = self.font_spec[0], self.font_spec[1]
        handwritten = family == config.FONT_HANDWRITTEN
        bold_family = family if handwritten else config.FONT_SANS_BOLD
        italic_family = family if handwritten else config.FONT_SANS_ITALIC
        fonts = {
            "base": font_for(widget, (family, size)),
            "bold": font_for(widget, (bold_family, size, "bold")),
            "italic": font_for(widget, (italic_family, size, "italic") if handwritten
                               else (italic_family, size)),
            "bolditalic": font_for(widget, (bold_family, size, "bold", "italic")),
            "code": font_for(widget, (CODE_FAMILY, max(10, size - 1))),
            "math": font_for(widget, (MATH_FAMILY, size + 1)),
            "mathblock": font_for(widget, (MATH_FAMILY, size + 3)),
        }
        for level, scale in HEADING_SCALE.items():
            fonts[f"h{level}"] = font_for(widget, (bold_family, round(size * scale), "bold"))
        return fonts

    def _text_group(self, blocks: list[Block]) -> None:
        if not blocks:
            return
        background = background_of(self)
        holder = tk.Frame(self, bg=background, height=20)
        holder.pack(fill="x")
        holder.pack_propagate(False)
        widget = _TextRun(holder, background)
        widget.pack(fill="both", expand=True)
        self.text_widgets.append(widget)
        fonts = self._fonts(widget)
        bullet_width = fonts["base"].measure("•  ")
        widget.configure(font=fonts["base"], fg=self.color, spacing1=0, spacing3=2)
        widget.tag_configure("all", justify=self.justify)
        widget.tag_configure("bold", font=fonts["bold"])
        widget.tag_configure("italic", font=fonts["italic"])
        widget.tag_configure("bolditalic", font=fonts["bolditalic"])
        widget.tag_configure("code", font=fonts["code"], background=config.COLOR_SURFACE_ALT,
                             foreground=config.COLOR_ACCENT_SOFT)
        widget.tag_configure("math", font=fonts["math"])
        widget.tag_configure("strike", overstrike=True)
        widget.tag_configure("mathblock", font=fonts["mathblock"], justify="center",
                             spacing1=6, spacing3=6)
        widget.tag_configure("quote", foreground=config.COLOR_TEXT_MUTED, lmargin1=14,
                             lmargin2=14)
        widget.tag_configure("muted", foreground=config.COLOR_TEXT_MUTED)
        for level in HEADING_SCALE:
            widget.tag_configure(f"h{level}", font=fonts[f"h{level}"], spacing1=6, spacing3=4)
        for depth in range(4):
            indent = 6 + depth * 20
            widget.tag_configure(f"list{depth}", lmargin1=indent, lmargin2=indent + bullet_width,
                                 spacing3=3)

        for number, block in enumerate(blocks):
            if number:
                widget.insert("end", "\n", ("all",))
                if block.kind in ("paragraph", "heading") or blocks[number - 1].kind in (
                        "paragraph", "heading", "math"):
                    widget.insert("end", "\n", ("all", "gap"))
            base = ["all"]
            if block.kind == "heading":
                base.append(f"h{min(3, block.level)}")
            elif block.kind in ("bullet", "number"):
                base.append(f"list{min(3, block.level)}")
                marker = "•" if block.kind == "bullet" else block.marker
                widget.insert("end", f"{marker}  ", (*base, "muted"))
            elif block.kind == "quote":
                base.append("quote")
            elif block.kind == "math":
                base.append("mathblock")
            elif block.kind in ("graph", "diagram"):  # pictures turned off
                widget.insert("end", f"({block.kind})", (*base, "muted"))
                continue
            for run in block.runs:
                tags = list(base)
                styles = run.styles
                if "bold" in styles and "italic" in styles:
                    tags.append("bolditalic")
                elif "bold" in styles:
                    tags.append("bold")
                elif "italic" in styles:
                    tags.append("italic")
                for style in ("code", "math", "strike"):
                    if style in styles and block.kind != "math":
                        tags.append(style)
                widget.insert("end", run.text, tuple(tags))
        widget.tag_configure("gap", font=font_for(widget, (self.font_spec[0], 5)))
        widget.configure(state="normal")
        widget.fit()

    # -------------------------------------------------------------- pictures, code
    def _height(self) -> dict:
        return {} if self.picture_height is None else {"height": self.picture_height}

    def _special(self, block: Block) -> None:
        if block.kind == "graph":
            view = GraphView(self, block.source, **self._height())
            view.pack(fill="x", pady=6)
            self.pictures_shown.append(view)
        elif block.kind == "diagram":
            view = DiagramView(self, block.source, **self._height())
            view.pack(fill="x", pady=6)
            self.pictures_shown.append(view)
        elif block.kind == "rule":
            tk.Frame(self, height=1, bg=config.COLOR_BORDER).pack(fill="x", pady=8)
        else:  # code
            box = ctk.CTkFrame(self, fg_color=config.COLOR_SURFACE_ALT, corner_radius=10)
            box.pack(fill="x", pady=4)
            holder = tk.Frame(box, bg=config.COLOR_SURFACE_ALT, height=20)
            holder.pack(fill="x", padx=10, pady=8)
            holder.pack_propagate(False)
            widget = _TextRun(holder, config.COLOR_SURFACE_ALT)
            widget.configure(font=font_for(widget, (CODE_FAMILY, 12)),
                             fg=config.COLOR_ACCENT_SOFT, wrap="none")
            widget.pack(fill="both", expand=True)
            widget.insert("end", block.source)
            self.text_widgets.append(widget)
            widget.fit()
