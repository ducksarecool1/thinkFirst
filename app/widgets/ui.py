import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk
from PIL import Image, ImageDraw

from app import config
from app.courses import Course
from app.widgets.sketch import PencilLoader, SketchHeading, Squiggle, sketch

COURSE_GRID_COLUMNS = 3
COURSE_CARD_SIZE = (210, 118)
# Warning, Entry covers sketched inset
FIELD_INSET = 8


def title_label(
    master, text: str = "", font: tuple = config.FONT_TITLE, underline: str = config.COLOR_ACCENT,
    align: str = "w",
) -> SketchHeading:
    return SketchHeading(master, text=text, font=font, underline=underline, align=align)


# Handwritten heading
def heading_label(master, text: str = "", **kwargs) -> ctk.CTkLabel:
    return ctk.CTkLabel(
        master, text=text, font=config.FONT_HEADING, text_color=config.COLOR_TEXT,
        justify="left", **kwargs,
    )


def body_label(master, text: str = "", muted: bool = False, **kwargs) -> ctk.CTkLabel:
    color = config.COLOR_TEXT_MUTED if muted else config.COLOR_TEXT
    kwargs.setdefault("font", config.FONT_BODY)
    return ctk.CTkLabel(master, text=text, text_color=color, justify="left", **kwargs)


SEPARATOR = "  |  "
SEPARATOR_COLOR = config.COLOR_TEXT


# Text parts with white bars
class SplitLabel(ctk.CTkFrame):

    def __init__(self, master, text: str = "", **label_options) -> None:
        super().__init__(master, fg_color="transparent")
        label_options.pop("wraplength", None)
        label_options.pop("justify", None)
        self.anchor = label_options.pop("anchor", "w")
        label_options.setdefault("font", config.FONT_BODY)
        label_options.setdefault("text_color", config.COLOR_TEXT_MUTED)
        self.options = label_options
        self.text = ""
        self.parts: list[ctk.CTkLabel] = []
        self.bars: list[ctk.CTkLabel] = []
        self._bindings: list[tuple] = []  # Replayed on new parts
        self.configure(text=text)

    def configure(self, require_redraw=False, **kwargs):
        text = kwargs.pop("text", None)
        for key in ("text_color", "font", "height", "cursor"):
            if key in kwargs:
                self.options[key] = kwargs.pop(key)
        for key in ("wraplength", "justify", "anchor"):
            kwargs.pop(key, None)
        if kwargs or require_redraw:
            super().configure(require_redraw=require_redraw, **kwargs)
        if text is not None:
            self.text = text
        self._layout()

    config = configure

    def cget(self, attribute_name: str):
        if attribute_name == "text":
            return self.text
        if attribute_name in self.options:
            return self.options[attribute_name]
        return super().cget(attribute_name)

    def bind(self, sequence=None, command=None, add=True):
        super().bind(sequence, command, add=add)
        self._bindings.append((sequence, command))
        for label in self.parts + self.bars:
            label.bind(sequence, command, add=True)

    def _layout(self) -> None:
        pieces = [p.strip() for p in self.text.split("|")] if self.text else []
        bar_options = {k: v for k, v in self.options.items() if k != "text_color"}
        while len(self.parts) < len(pieces):
            new = [ctk.CTkLabel(self, text=""),
                   ctk.CTkLabel(self, text="|", text_color=SEPARATOR_COLOR)]
            for label in new:
                for sequence, command in self._bindings:
                    label.bind(sequence, command, add=True)
            self.parts.append(new[0])
            self.bars.append(new[1])
        for label in self.parts + self.bars:
            label.pack_forget()
        for index, piece in enumerate(pieces):
            if index:
                bar = self.bars[index]
                bar.configure(**bar_options)
                bar.pack(side="left", padx=8)
            part = self.parts[index]
            part.configure(text=piece, **self.options)
            part.pack(side="left")


def split_label(master, text: str = "", muted: bool = True, **kwargs) -> SplitLabel:
    kwargs.setdefault("text_color", config.COLOR_TEXT_MUTED if muted else config.COLOR_TEXT)
    return SplitLabel(master, text=text, **kwargs)


def note_label(master, text: str = "", **kwargs) -> ctk.CTkLabel:
    return ctk.CTkLabel(
        master, text=text, font=config.FONT_NOTE, text_color=config.COLOR_TEXT, justify="left",
        **kwargs,
    )


def error_label(master, **kwargs) -> ctk.CTkLabel:
    kwargs.setdefault("font", config.FONT_BODY)
    return ctk.CTkLabel(
        master, text="", text_color=config.COLOR_ERROR, justify="left", **kwargs,
    )


def _button(master, text: str, command, color: str, hover: str, **kwargs) -> ctk.CTkButton:
    kwargs.setdefault("height", 38)
    kwargs.setdefault("corner_radius", config.RADIUS_BUTTON)
    kwargs.setdefault("font", config.FONT_BODY)
    button = ctk.CTkButton(
        master,
        text=text,
        command=command,
        fg_color="transparent",
        hover_color=hover,
        text_color=color if color != config.COLOR_BORDER else config.COLOR_TEXT,
        text_color_disabled=config.COLOR_TEXT_MUTED,
        # Sketch draws the border
        border_width=0,
        border_color=color,
        **kwargs,
    )
    sketch(button, width=1.8 if color == config.COLOR_ACCENT else 1.4, hover=True,
           hover_color=config.COLOR_ACCENT_SOFT)
    return button


def primary_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    return _button(master, text, command, config.COLOR_ACCENT, config.COLOR_ACCENT_HOVER, **kwargs)


def secondary_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    return _button(master, text, command, config.COLOR_BORDER, config.COLOR_HOVER, **kwargs)


# Quiet text button
def link_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    kwargs.setdefault("font", config.FONT_BODY)
    return ctk.CTkButton(
        master, text=text, command=command, fg_color="transparent",
        hover_color=config.COLOR_HOVER, text_color=config.COLOR_ACCENT_SOFT,
        text_color_disabled=config.COLOR_TEXT_MUTED, height=30, width=10,
        corner_radius=config.RADIUS_BUTTON, **kwargs,
    )


def entry(master, variable, show: str = "", **kwargs) -> ctk.CTkEntry:
    kwargs.setdefault("height", 40)
    kwargs.setdefault("corner_radius", config.RADIUS_FIELD)
    kwargs.setdefault("font", config.FONT_BODY)
    widget = ctk.CTkEntry(
        master,
        textvariable=variable,
        show=show,
        fg_color=config.COLOR_SURFACE,
        border_color=config.COLOR_BORDER,
        border_width=FIELD_INSET,
        text_color=config.COLOR_TEXT,
        **kwargs,
    )
    sketch(widget, width=1.4, focus_color=config.COLOR_ACCENT, focus_widget=widget._entry)
    variable.trace_add("write", lambda *_: clear_invalid(widget))
    return widget


def textbox(master, height: int) -> ctk.CTkTextbox:
    widget = ctk.CTkTextbox(
        master,
        height=height,
        font=config.FONT_BODY,
        fg_color=config.COLOR_SURFACE,
        border_color=config.COLOR_BORDER,
        border_width=FIELD_INSET,
        corner_radius=config.RADIUS_FIELD,
        text_color=config.COLOR_TEXT,
        wrap="word",
    )
    sketch(widget, width=1.4, focus_color=config.COLOR_ACCENT, focus_widget=widget._textbox)
    return widget


def option_menu(master, variable, values: list[str], command=None) -> ctk.CTkOptionMenu:
    return ctk.CTkOptionMenu(
        master,
        variable=variable,
        values=values,
        command=command,
        font=config.FONT_BODY,
        dropdown_font=config.FONT_BODY,
        fg_color=config.COLOR_SURFACE_ALT,
        button_color=config.COLOR_SURFACE_ALT,
        button_hover_color=config.COLOR_HOVER,
        dropdown_fg_color=config.COLOR_SURFACE_ALT,
        dropdown_hover_color=config.COLOR_HOVER,
        dropdown_text_color=config.COLOR_TEXT,
        text_color=config.COLOR_TEXT,
        corner_radius=config.RADIUS_BUTTON,
        height=36,
    )


def checkbox(master, text: str, variable) -> ctk.CTkCheckBox:
    return ctk.CTkCheckBox(
        master, text=text, variable=variable, font=config.FONT_BODY,
        text_color=config.COLOR_TEXT, fg_color=config.COLOR_ACCENT,
        hover_color=config.COLOR_ACCENT_SOFT, border_color=config.COLOR_BORDER,
        checkmark_color=config.COLOR_ON_ACCENT, corner_radius=6, border_width=2,
    )


def radio(master, text: str, value: str, variable) -> ctk.CTkRadioButton:
    return ctk.CTkRadioButton(
        master, text=text, value=value, variable=variable, font=config.FONT_BODY,
        text_color=config.COLOR_TEXT, fg_color=config.COLOR_ACCENT,
        hover_color=config.COLOR_ACCENT_SOFT, border_color=config.COLOR_BORDER,
    )


# Sketched panel
def panel(master, strokes: int = 1, radius: int = config.RADIUS_CARD, **kwargs) -> ctk.CTkFrame:
    frame = ctk.CTkFrame(
        master, fg_color=kwargs.pop("fg_color", config.COLOR_PANEL), border_width=0,
        border_color=config.COLOR_BORDER, corner_radius=radius, **kwargs,
    )
    sketch(frame, width=1.3, strokes=strokes)
    return frame


def scrollable(master, **kwargs) -> ctk.CTkScrollableFrame:
    frame = ctk.CTkScrollableFrame(
        master,
        fg_color="transparent",
        scrollbar_button_color=config.COLOR_SCROLLBAR,
        scrollbar_button_hover_color=config.COLOR_ACCENT,
        **kwargs,
    )
    _hide_idle_scrollbar(frame)
    return frame


def _hide_idle_scrollbar(frame: ctk.CTkScrollableFrame) -> None:
    # Hide scrollbar until needed
    canvas, bar = frame._parent_canvas, frame._scrollbar
    pending = False

    def sync() -> None:
        nonlocal pending
        pending = False
        if not bar.winfo_exists():
            return
        first, last = canvas.yview()
        needed = first > 0.0 or last < 1.0
        if needed and not bar.winfo_manager():
            frame._create_grid()  # Restore bar placement
        elif not needed and bar.winfo_manager():
            bar.grid_remove()

    def later(_event=None) -> None:
        nonlocal pending
        if not pending:
            pending = True
            frame.after_idle(sync)  # Sync after scrollregion

    frame.bind("<Configure>", later, add="+")
    canvas.bind("<Configure>", later, add="+")


EMPTY_PICTURES = {
    config.GRAD_CAP_FILE: (112, 92),
    config.CLASSROOM_FILE: (110, 111),
    config.ASSIGNMENT_ICON_FILE: (70, 80),
}


# Empty-list state
class EmptyState(ctk.CTkFrame):

    def __init__(self, master, picture: str, action_text: str = "", action=None) -> None:
        super().__init__(master, fg_color="transparent")
        self.picture = ctk.CTkLabel(self, text="", image=image(picture, EMPTY_PICTURES[picture]))
        self.picture.pack(pady=(0, 10))
        self.title = ctk.CTkLabel(self, text="", font=config.FONT_HEADING,
                                  text_color=config.COLOR_TEXT, wraplength=480)
        self.title.pack()
        self.detail = ctk.CTkLabel(self, text="", font=config.FONT_BODY, justify="center",
                                   text_color=config.COLOR_TEXT_MUTED, wraplength=420)
        self.button = primary_button(self, action_text, action) if action else None

    def set_text(self, text: str) -> None:
        first, _, rest = text.partition(". ")
        self.title.configure(text=first.rstrip("."))
        self.detail.configure(text=rest)
        self.detail.pack_forget()
        if self.button is not None:
            self.button.pack_forget()
        if rest:
            self.detail.pack(pady=(4, 0))
        if self.button is not None:
            self.button.pack(pady=(16, 0))

    def cget(self, key):
        if key == "text":
            return " ".join(t for t in (self.title.cget("text"), self.detail.cget("text")) if t)
        return super().cget(key)


# Loading pencil
def loader(master, text: str = "Loading", small: bool = False) -> PencilLoader:
    if small:
        return PencilLoader(master, text, font=(config.FONT_HANDWRITTEN, 18), line_width=2.6)
    return PencilLoader(master, text)


# Body, status or empty
def show_body(
    content, empty: EmptyState, text: str, label=None, label_pad: int = 8,
    pencil: PencilLoader | None = None, loading: bool = False,
) -> None:
    for widget in (label, content, empty):
        if widget is not None:
            widget.pack_forget()
    if pencil is not None:
        if loading:
            pencil.show(expand=True, pady=(0, 48))
            return
        pencil.hide()
    if text:
        empty.set_text(text)
        # Lift off center
        empty.pack(expand=True, pady=(0, 48))
        return
    if label is not None and label.cget("text"):
        label.pack(anchor="w", pady=(0, label_pad))
    content.pack(fill="both", expand=True)


# Flag invalid fields
def mark_invalid(*widgets) -> None:
    for widget in widgets:
        widget.configure(border_color=config.COLOR_ERROR)
        border = getattr(widget, "_sketch", None)
        if border is not None:
            border.kick(1.0)
    if widgets:
        widgets[0].focus_set()


def clear_invalid(*widgets) -> None:
    for widget in widgets:
        if widget.cget("border_color") != config.COLOR_BORDER:
            widget.configure(border_color=config.COLOR_BORDER)


def is_invalid(widget) -> bool:
    return widget.cget("border_color") == config.COLOR_ERROR


# Sketched hairline
def separator(master) -> Squiggle:
    return Squiggle(master, width=None, color=config.COLOR_BORDER, thickness=1.4, wave=1.2,
                    hook=False, height=8)


def is_disabled(widget) -> bool:
    return widget.cget("state") == "disabled"


def set_enabled(widget, enabled: bool) -> None:
    widget.configure(state="normal" if enabled else "disabled")


# Fill course grid
def fill_course_grid(frame, courses: list[Course], on_open: Callable[[Course], None]) -> None:
    for child in frame.winfo_children():
        child.destroy()

    for index, course in enumerate(courses):
        row, col = divmod(index, COURSE_GRID_COLUMNS)
        card = course_card(frame, course.title, lambda c=course: on_open(c))
        card.grid(
            row=row, column=col, padx=(0, config.PADDING), pady=(0, config.PADDING), sticky="nw"
        )


# Course card
def course_card(master, title: str, command=None) -> ctk.CTkButton:
    width, height = COURSE_CARD_SIZE
    card = ctk.CTkButton(
        master,
        text=title,
        command=command,
        width=width,
        height=height,
        corner_radius=config.RADIUS_CARD,
        font=config.FONT_CARD_TITLE,
        fg_color=config.COLOR_SURFACE_ALT,
        hover_color=config.COLOR_HOVER,
        text_color=config.COLOR_TEXT,
        border_width=0,
        border_color=config.COLOR_BORDER,
    )
    sketch(card, width=1.4, hover=True, hover_color=config.COLOR_ACCENT)
    return card


def _load(path) -> Image.Image:
    with Image.open(path) as opened:
        return opened.copy()


def image(file_name: str, size: tuple[int, int]) -> ctk.CTkImage:
    picture = _load(config.ASSETS_DIR / file_name)
    return ctk.CTkImage(light_image=picture, dark_image=picture, size=size)


# Assignment paper icon
def assignment_icon(size: tuple[int, int] = (32, 32), overdue: bool = False) -> ctk.CTkImage:
    name = config.ASSIGNMENT_OVERDUE_ICON_FILE if overdue else config.ASSIGNMENT_ICON_FILE
    path = config.ASSETS_DIR / name
    if path.is_file():
        picture = _load(path)
    else:
        picture = _placeholder_assignment_image()
    return ctk.CTkImage(light_image=picture, dark_image=picture, size=size)


def _placeholder_assignment_image() -> Image.Image:
    picture = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(picture)
    page = [(12, 6), (42, 6), (54, 18), (54, 58), (12, 58)]
    draw.polygon(page, fill=config.COLOR_ACCENT)
    draw.polygon([(42, 6), (42, 18), (54, 18)], fill=config.COLOR_ON_ACCENT)
    for y in (26, 34, 42, 50):
        draw.line([(19, y), (47 if y < 50 else 36, y)], fill=config.COLOR_ON_ACCENT, width=3)
    return picture


def hairline(master) -> tk.Frame:
    return tk.Frame(master, height=1, bg=config.COLOR_BORDER)
