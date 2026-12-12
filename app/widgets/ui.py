import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk
from PIL import Image, ImageDraw

from app import config
from app.courses import Course
from app.widgets.sketch import SketchHeading, Squiggle, sketch

COURSE_GRID_COLUMNS = 3
COURSE_CARD_SIZE = (210, 118)
# fields pass this as border_width. CTk never draws that border (sketch() hides it), but the real
# Entry/Text widget sits that far in, on top of the canvas, and anything under it is covered.
# The sketched outline reaches about 7px in at rest and 9 at a full kick, so 5 lost bits of it
FIELD_INSET = 8


def title_label(
    master, text: str = "", font: tuple = config.FONT_TITLE, underline: str = config.COLOR_ACCENT,
    align: str = "w",
) -> SketchHeading:
    return SketchHeading(master, text=text, font=font, underline=underline, align=align)


def heading_label(master, text: str = "", **kwargs) -> ctk.CTkLabel:
    """A handwritten section heading without an underline"""
    return ctk.CTkLabel(
        master, text=text, font=config.FONT_HEADING, text_color=config.COLOR_TEXT,
        justify="left", **kwargs,
    )


def body_label(master, text: str = "", muted: bool = False, **kwargs) -> ctk.CTkLabel:
    color = config.COLOR_TEXT_MUTED if muted else config.COLOR_TEXT
    kwargs.setdefault("font", config.FONT_BODY)
    return ctk.CTkLabel(master, text=text, text_color=color, justify="left", **kwargs)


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
        # no CTk border. sketch() draws the outline and takes its colour from border_color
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


def link_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    """Quiet text button, no outline: 'Back', 'Send a new code'"""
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


def panel(master, strokes: int = 1, radius: int = config.RADIUS_CARD, **kwargs) -> ctk.CTkFrame:
    """A region with a hand-drawn outline. Same fill as the page, as in the mockup"""
    frame = ctk.CTkFrame(
        master, fg_color="transparent", border_width=0, border_color=config.COLOR_BORDER,
        corner_radius=radius, **kwargs,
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
    # CTk shows the scrollbar even when everything fits, a big pale bar down half-empty panels.
    # Hide it until the content outgrows the canvas. Both sides can change that: the content
    # (inner frame) and the canvas itself (window resize)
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
            frame._create_grid()  # CTk's own layout call puts the bar back where it belongs
        elif not needed and bar.winfo_manager():
            bar.grid_remove()

    def later(_event=None) -> None:
        nonlocal pending
        if not pending:
            pending = True
            frame.after_idle(sync)  # yview is only right once the scrollregion caught up

    frame.bind("<Configure>", later, add="+")
    canvas.bind("<Configure>", later, add="+")


def mark_invalid(*widgets) -> None:
    """Outline each field the error is about in pink, shake it and focus the first one"""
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


def separator(master) -> Squiggle:
    """A full-width hand-drawn hairline"""
    return Squiggle(master, width=None, color=config.COLOR_BORDER, thickness=1.4, wave=1.2,
                    hook=False, height=8)


def is_disabled(widget) -> bool:
    return widget.cget("state") == "disabled"


def set_enabled(widget, enabled: bool) -> None:
    widget.configure(state="normal" if enabled else "disabled")


def fill_course_grid(frame, courses: list[Course], on_open: Callable[[Course], None]) -> None:
    """Replace the frame's contents with one hand-drawn card per course"""
    for child in frame.winfo_children():
        child.destroy()

    width, height = COURSE_CARD_SIZE
    for index, course in enumerate(courses):
        row, col = divmod(index, COURSE_GRID_COLUMNS)
        card = ctk.CTkButton(
            frame,
            text=course.title,
            command=lambda c=course: on_open(c),
            width=width,
            height=height,
            corner_radius=config.RADIUS_CARD,
            font=config.FONT_CARD_TITLE,
            fg_color="transparent",
            hover_color=config.COLOR_HOVER,
            text_color=config.COLOR_TEXT,
            border_width=0,
            border_color=config.COLOR_BORDER,
        )
        sketch(card, width=1.4, hover=True, hover_color=config.COLOR_ACCENT)
        card.grid(
            row=row, column=col, padx=(0, config.PADDING), pady=(0, config.PADDING), sticky="nw"
        )


def _load(path) -> Image.Image:
    with Image.open(path) as opened:
        return opened.copy()


def image(file_name: str, size: tuple[int, int]) -> ctk.CTkImage:
    picture = _load(config.ASSETS_DIR / file_name)
    return ctk.CTkImage(light_image=picture, dark_image=picture, size=size)


def assignment_icon(size: tuple[int, int] = (32, 32), overdue: bool = False) -> ctk.CTkImage:
    """The paper stack from the mockup, or a drawn page if the asset is missing"""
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
