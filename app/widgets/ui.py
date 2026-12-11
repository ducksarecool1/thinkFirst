import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk
from PIL import Image, ImageDraw  # type: ignore[import-not-found]

from app import config
from app.courses import Course

COURSE_GRID_COLUMNS = 3
COURSE_CARD_SIZE = (200, 110)


def title_label(master, text: str = "") -> ctk.CTkLabel:
    return ctk.CTkLabel(master, text=text, font=config.FONT_TITLE, text_color=config.COLOR_TEXT)


def body_label(master, text: str = "", muted: bool = False, **kwargs) -> ctk.CTkLabel:
    color = config.COLOR_TEXT_MUTED if muted else config.COLOR_TEXT
    return ctk.CTkLabel(
        master, text=text, font=config.FONT_BODY, text_color=color, justify="left", **kwargs
    )


def primary_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    return ctk.CTkButton(
        master,
        text=text,
        command=command,
        font=config.FONT_BODY,
        fg_color=config.COLOR_ACCENT,
        hover_color=config.COLOR_ACCENT_HOVER,
        text_color=config.COLOR_ON_ACCENT,
        **kwargs,
    )


def secondary_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    return ctk.CTkButton(
        master,
        text=text,
        command=command,
        font=config.FONT_BODY,
        fg_color=config.COLOR_SURFACE,
        hover_color=config.COLOR_SURFACE_ALT,
        text_color=config.COLOR_TEXT,
        border_width=1,
        border_color=config.COLOR_BORDER,
        **kwargs,
    )


def entry(master, variable, show: str = "") -> ctk.CTkEntry:
    widget = ctk.CTkEntry(
        master,
        textvariable=variable,
        show=show,
        font=config.FONT_BODY,
        height=34,
        fg_color=config.COLOR_SURFACE,
        border_color=config.COLOR_BORDER,
        text_color=config.COLOR_TEXT,
    )
    # Editing a highlighted field means the user is fixing it, so the highlight goes
    variable.trace_add("write", lambda *_: clear_invalid(widget))
    return widget


def mark_invalid(*widgets) -> None:
    """Outline each field the error is about in red and put the cursor in the first one"""
    for widget in widgets:
        widget.configure(border_color=config.COLOR_ERROR)
    if widgets:
        widgets[0].focus_set()


def clear_invalid(*widgets) -> None:
    for widget in widgets:
        widget.configure(border_color=config.COLOR_BORDER)


def is_invalid(widget) -> bool:
    return widget.cget("border_color") == config.COLOR_ERROR


def separator(master) -> tk.Frame:
    # a CTkFrame this thin draws nothing at all. plain Tk frame it is
    return tk.Frame(master, height=1, bg=config.COLOR_BORDER)


def is_disabled(widget) -> bool:
    return widget.cget("state") == "disabled"


def set_enabled(widget, enabled: bool) -> None:
    widget.configure(state="normal" if enabled else "disabled")


def fill_course_grid(frame, courses: list[Course], on_open: Callable[[Course], None]) -> None:
    """Replace the frame's contents with one card button per course"""
    for child in frame.winfo_children():
        child.destroy()

    width, height = COURSE_CARD_SIZE
    for index, course in enumerate(courses):
        row, col = divmod(index, COURSE_GRID_COLUMNS)
        card = secondary_button(
            frame,
            course.title,
            lambda c=course: on_open(c),
            width=width,
            height=height,
            corner_radius=10,
        )
        card.grid(
            row=row, column=col, padx=(0, config.PADDING), pady=(0, config.PADDING), sticky="nw"
        )


def assignment_icon(size: tuple[int, int] = (32, 32)) -> ctk.CTkImage:
    """The assignment icon from assets/, or a drawn page until the real one is added"""
    path = config.ASSETS_DIR / config.ASSIGNMENT_ICON_FILE
    if path.is_file():
        image = Image.open(path)
    else:
        image = _placeholder_assignment_image()
    return ctk.CTkImage(light_image=image, dark_image=image, size=size)


def _placeholder_assignment_image() -> Image.Image:
    # PLACEHOLDER until the real icon arrives: a page with a folded corner and text lines
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    page = [(12, 6), (42, 6), (54, 18), (54, 58), (12, 58)]
    draw.polygon(page, fill=config.COLOR_ACCENT)
    draw.polygon([(42, 6), (42, 18), (54, 18)], fill=config.COLOR_ON_ACCENT)
    for y in (26, 34, 42, 50):
        draw.line([(19, y), (47 if y < 50 else 36, y)], fill=config.COLOR_ON_ACCENT, width=3)
    return image
