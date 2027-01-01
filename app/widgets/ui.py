import ctypes
import sys
import tkinter as tk
from collections.abc import Callable, Sequence

import customtkinter as ctk
from customtkinter.windows.widgets.core_widget_classes import DropdownMenu
from PIL import Image, ImageDraw

from app import config
from app.courses import Course
from app.widgets.sketch import (
    PencilLoader, SketchHeading, Squiggle, background_of, card_face, count_up, font_for,
    mix, install_sketch_scrollbars, press_face, scaling, sketch, SketchIcon, sketch_chevron,
    sketch_toggle,
)

install_sketch_scrollbars()

COURSE_GRID_COLUMNS = 3
COURSE_CARD_SIZE = (235, 156)
# Warning, Entry covers sketched inset
FIELD_INSET = 8
RDW_ALLCHILDREN, RDW_UPDATENOW = 0x80, 0x100
TCL_DONT_WAIT, TCL_WINDOW_EVENTS = 2, 4


def title_label(
    master, text: str = "", font: tuple = config.FONT_TITLE, underline: str = config.COLOR_ACCENT,
    align: str = "w",
) -> SketchHeading:
    return SketchHeading(master, text=text, font=font, underline=underline, align=align)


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
        # Empty frames ask for 200 px otherwise
        super().__init__(master, fg_color="transparent", width=1, height=1)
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
            new = [ctk.CTkLabel(self, text="", anchor="w"),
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


def field_label(master, text: str) -> ctk.CTkLabel:
    return body_label(master, text, muted=True, font=config.FONT_SMALL, height=20)


def error_label(master, **kwargs) -> ctk.CTkLabel:
    kwargs.setdefault("font", config.FONT_BODY)
    return ctk.CTkLabel(
        master, text="", text_color=config.COLOR_ERROR, justify="left", **kwargs,
    )


def _button(master, text: str, command, face: str, text_color: str, outline: str,
            hover_face: str, **kwargs) -> ctk.CTkButton:
    kwargs.setdefault("height", 42)
    kwargs.setdefault("corner_radius", config.RADIUS_BUTTON)
    kwargs.setdefault("font", config.FONT_BUTTON)
    button = ctk.CTkButton(
        master,
        text=text,
        command=command,
        fg_color=face,
        hover_color=face,
        text_color=text_color,
        text_color_disabled=config.COLOR_TEXT_MUTED,
        # Sketch draws the border
        border_width=0,
        border_color=outline,
        **kwargs,
    )
    press_face(button, face, hover_face)
    sketch(button, width=1.6)
    return button


# One per view
def primary_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    return _button(master, text, command, config.COLOR_ACCENT, config.COLOR_ON_ACCENT,
                   config.COLOR_ACCENT_DEEP,
                   mix(config.COLOR_ACCENT, config.COLOR_PURPLE, 0.45), **kwargs)


def secondary_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    return _button(master, text, command, config.COLOR_BLUE_MID, config.COLOR_TEXT,
                   config.COLOR_PURPLE_EDGE, config.COLOR_PURPLE_HOVER, **kwargs)


# Right or wrong answer face
def mark_choice(button, right: bool) -> None:
    face = config.COLOR_ACCENT if right else config.COLOR_ERROR
    button.configure(text_color=config.COLOR_ON_ACCENT, text_color_disabled=config.COLOR_ON_ACCENT,
                     border_color=mix(face, config.COLOR_BG, 0.4))
    found = getattr(button, "_press_face", None)
    if found is not None:
        found.keep = True
        found.set_face(face)
        found.pop()


def link_button(master, text: str, command, **kwargs) -> ctk.CTkButton:
    kwargs.setdefault("font", config.FONT_BODY)
    return ctk.CTkButton(
        master, text=text, command=command, fg_color="transparent",
        hover_color=config.COLOR_HOVER, text_color=config.COLOR_ACCENT_SOFT,
        text_color_disabled=config.COLOR_TEXT_MUTED, height=30, width=10,
        corner_radius=6, **kwargs,
    )


# Dark popup, one open at a time
def popup_menu(widget) -> tk.Menu:
    window = widget.winfo_toplevel()
    old = getattr(window, "_popup", None)
    if old is not None:
        old.destroy()
    menu = window._popup = tk.Menu(
        window, tearoff=False, font=font_for(widget, config.FONT_BODY), bd=0, relief="flat",
        bg=config.COLOR_SURFACE_ALT, fg=config.COLOR_TEXT, activebackground=config.COLOR_HOVER,
        activeforeground=config.COLOR_TEXT, selectcolor=config.COLOR_ACCENT)
    return menu


def pop_under(menu: tk.Menu, widget) -> None:
    menu.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())


# Second click runs it
def ask_twice(button, run: Callable[[], None], ms: int = 4000) -> None:
    text, armed = button.cget("text"), False

    def disarm() -> None:
        nonlocal armed
        armed = False
        if button.winfo_exists():
            button.configure(text=text, text_color=config.COLOR_ACCENT_SOFT)

    def click() -> None:
        nonlocal armed
        if armed:
            run()
            return
        armed = True
        button.configure(text="Click again to delete", text_color=config.COLOR_ERROR)
        button.after(ms, disarm)

    button.configure(command=click)


# Round initial badge
class Avatar(ctk.CTkFrame):

    def __init__(self, master, name: str = "", size: int = 28,
                 color: str = config.COLOR_ACCENT) -> None:
        super().__init__(master, width=size, height=size, corner_radius=size // 2,
                         fg_color=color)
        self.label = ctk.CTkLabel(self, text="", height=1, width=1,
                                  text_color=config.COLOR_ON_ACCENT,
                                  font=(config.FONT_SANS_BOLD, round(size * 0.5), "bold"))
        self.label.place(relx=0.5, rely=0.5, anchor="center")
        self.show(name)

    def show(self, name: str) -> None:
        self.label.configure(text=name[:1].upper())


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
    back = background_of(master)
    menu = ctk.CTkOptionMenu(
        master,
        variable=variable,
        values=values,
        command=command,
        font=config.FONT_BODY,
        dropdown_font=config.FONT_BODY,
        # Sketch draws outline and arrow
        fg_color=back,
        button_color=back,
        button_hover_color=back,
        dropdown_fg_color=config.COLOR_SURFACE_ALT,
        dropdown_hover_color=config.COLOR_HOVER,
        dropdown_text_color=config.COLOR_TEXT,
        text_color=config.COLOR_TEXT,
        corner_radius=config.RADIUS_BUTTON,
        height=36,
    )
    sketch(menu, width=1.4, hover=True, hover_color=config.COLOR_PURPLE,
           color=config.COLOR_BORDER)
    sketch_chevron(menu)
    return menu


# Sketched segmented picker
def segmented(master, values: list[str], variable, command=None, height: int = 32,
              font: tuple = config.FONT_SMALL) -> ctk.CTkSegmentedButton:
    back = background_of(master)
    switch = ctk.CTkSegmentedButton(
        master, values=values, variable=variable, command=command, font=font, height=height,
        fg_color=back, selected_color=config.COLOR_BLUE_LIGHT,
        selected_hover_color=config.COLOR_PURPLE_HOVER, unselected_color=back,
        unselected_hover_color=config.COLOR_HOVER, text_color=config.COLOR_TEXT,
        border_width=0, corner_radius=config.RADIUS_BUTTON,
    )
    # CTk makes new buttons when the values change, so sketch those too
    rebuild, regrid = switch._create_buttons_from_values, switch._create_button_grid

    def sketch_buttons() -> None:
        for value in switch._value_list:
            button = switch._buttons_dict[value]
            button.configure(background_corner_colors=None)
            sketch(button, width=1.4, hover=True, hover_color=config.COLOR_PURPLE,
                   color=lambda v=value: (config.COLOR_ACCENT if switch.get() == v
                                          else config.COLOR_BORDER))

    def grid_buttons() -> None:
        regrid()
        # Gap between sketched pills
        for index, value in enumerate(switch._value_list):
            switch._buttons_dict[value].grid_configure(padx=(0 if index == 0 else 6, 0))

    # Old and new pills re-ink
    choose = switch._select_button_by_value

    def select(value) -> None:
        choose(value)
        for button in switch._buttons_dict.values():
            button._sketch.safe_redraw()

    switch._select_button_by_value = select
    switch._create_buttons_from_values = lambda: (rebuild(), sketch_buttons())
    switch._create_button_grid = grid_buttons
    sketch_buttons()
    grid_buttons()
    return switch


def checkbox(master, text: str, variable) -> ctk.CTkCheckBox:
    box = ctk.CTkCheckBox(
        master, text=text, variable=variable, font=config.FONT_BODY,
        text_color=config.COLOR_TEXT, fg_color=config.COLOR_ACCENT,
        hover_color=config.COLOR_ACCENT_SOFT, border_color=config.COLOR_BORDER,
        checkmark_color=config.COLOR_ON_ACCENT, corner_radius=6, border_width=2,
    )
    sketch_toggle(box, "check")
    return box


def radio(master, text: str, value: str, variable) -> ctk.CTkRadioButton:
    button = ctk.CTkRadioButton(
        master, text=text, value=value, variable=variable, font=config.FONT_BODY,
        text_color=config.COLOR_TEXT, fg_color=config.COLOR_ACCENT,
        hover_color=config.COLOR_ACCENT_SOFT, border_color=config.COLOR_BORDER,
    )
    sketch_toggle(button, "radio")
    return button


class ChoiceTile(ctk.CTkFrame):

    def __init__(self, master, icon: str, title: str, hint: str = "", command=None,
                 height: int | None = None) -> None:
        super().__init__(master, fg_color=config.COLOR_BLUE_DEEP, corner_radius=16,
                         border_width=0, cursor="hand2", **({"height": height} if height else {}))
        self.command = command
        self.selected = False
        card_face(self)
        sketch(self, width=1.3, hover=True, hover_color=config.COLOR_PURPLE,
               color=lambda: config.COLOR_ACCENT if self.selected else config.COLOR_BORDER)
        self.icon = SketchIcon(self, icon, size=20, color=config.COLOR_TEXT_MUTED, width=1.8)
        self.icon.pack(side="left", padx=(12, 8), pady=10)
        words = ctk.CTkFrame(self, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True, padx=(0, 12), pady=8)
        self.title_label = ctk.CTkLabel(words, text=title, font=(config.FONT_SANS_BOLD, 16, "bold"),
                                        text_color=config.COLOR_TEXT, anchor="w", height=20)
        self.title_label.pack(anchor="w")
        parts = [self, self.icon, words, self.title_label]
        if hint:
            self.hint_label = ctk.CTkLabel(words, text=hint, font=config.FONT_SMALL, anchor="w",
                                           justify="left", text_color=config.COLOR_TEXT_MUTED,
                                           height=16)
            self.hint_label.pack(anchor="w")
            parts.append(self.hint_label)
        for part in parts:
            part.bind("<Button-1>", lambda _e: self.invoke(), add="+")

    def invoke(self) -> None:
        if self.command is not None:
            self.command()

    def select(self, on: bool) -> None:
        if on == self.selected:
            return
        self.selected = on
        fill = config.COLOR_BLUE_LIGHT if on else config.COLOR_BLUE_DEEP
        self.configure(fg_color=fill)
        self.icon.set_color(config.COLOR_ACCENT if on else config.COLOR_TEXT_MUTED, fill)
        if on:
            self._sketch.kick(0.7)


# Choice tile that opens a menu
class MenuTile(ChoiceTile):
    HINT_LENGTH = 22

    def __init__(self, master, icon: str, title: str, variable, values: list[str]) -> None:
        super().__init__(master, icon, title, " ", command=self._open_menu)
        self.variable = variable
        arrow = SketchIcon(self, "down", size=14, color=config.COLOR_TEXT_MUTED, width=1.8)
        arrow.pack(side="right", padx=(0, 12), before=self.icon)
        arrow.bind("<Button-1>", lambda _e: self.invoke(), add="+")
        self.menu = DropdownMenu(
            self, values=values, command=variable.set, font=config.FONT_BODY,
            fg_color=config.COLOR_SURFACE_ALT, hover_color=config.COLOR_HOVER,
            text_color=config.COLOR_TEXT,
        )
        variable.trace_add("write", lambda *_: self._show_value())
        self._show_value()

    def set_values(self, values: list[str]) -> None:
        self.menu.configure(values=values)

    def _show_value(self) -> None:
        self.hint_label.configure(text=clip(self.variable.get(), self.HINT_LENGTH))

    def _open_menu(self) -> None:
        self.menu.open(self.winfo_rootx(), self.winfo_rooty() + self.winfo_height())


def stat_chip(master, note: str, fg_color: str = config.COLOR_BLUE_MID):
    chip = ctk.CTkFrame(master, fg_color=fg_color, corner_radius=16, border_width=0,
                        border_color=config.COLOR_BORDER)
    card_face(chip)
    sketch(chip, width=1.2)
    value = ctk.CTkLabel(chip, text="–", font=config.FONT_STAT,
                         text_color=config.COLOR_ACCENT, anchor="w")
    value.pack(anchor="w", padx=16, pady=(10, 0))
    chip.note = ctk.CTkLabel(chip, text=note, font=config.FONT_SMALL,
                             text_color=config.COLOR_TEXT_MUTED, anchor="w", height=18)
    chip.note.pack(anchor="w", padx=16, pady=(0, 14))
    return chip, value


TILE_COLORS = (mix(config.COLOR_TROPHY, config.COLOR_BLUE_LIGHT, 0.2), config.COLOR_PURPLE,
               config.COLOR_ACCENT, config.COLOR_FLASHCARDS)


# Outline that stays mostly blue
def quiet_edge(color: str) -> str:
    return mix(color, config.COLOR_BLUE_HOVER, 0.65)


def stat_tile(master, icon: str, note: str, fg_color: str = config.COLOR_BLUE_MID,
              icon_color: str = config.COLOR_ACCENT, hover: bool = False,
              command: Callable[[], None] | None = None):
    hover = hover or command is not None
    tile = ctk.CTkFrame(master, fg_color=fg_color, corner_radius=16, border_width=0,
                        border_color=quiet_edge(icon_color))
    card_face(tile)
    sketch(tile, width=1.2, hover=hover, hover_color=config.COLOR_PURPLE)
    tile.icon = icon_mark(tile, icon, size=24, color=icon_color, width=2.2)
    tile.columnconfigure(1, weight=1)
    tile.icon.grid(row=0, column=0, rowspan=2, padx=(14, 10), pady=(10, 14))
    value = ctk.CTkLabel(tile, text="–", font=config.FONT_STAT, text_color=config.COLOR_TEXT,
                         anchor="w")
    value.grid(row=0, column=1, sticky="sw", pady=(8, 0))
    label = ctk.CTkLabel(tile, text=note, font=config.FONT_SMALL, anchor="w", justify="left",
                         text_color=config.COLOR_TEXT_MUTED, wraplength=130, height=18)
    label.grid(row=1, column=1, sticky="nw", padx=(0, 10), pady=(0, 12))
    wrap_to(label, tile, 62)
    if command is not None:
        tile.configure(cursor="hand2")
        for widget in (tile, tile.icon, value, label):
            widget.bind("<Button-1>", lambda _e: command(), add="+")
    return tile, value, label


# Wrap text to its card
def wrap_to(label, host, pad: float) -> None:
    def fit(event) -> None:
        width = max(80, int(event.width / scaling(host) - pad))
        if label.winfo_exists() and label.cget("wraplength") != width:
            label.configure(wraplength=width)

    tk.Misc.bind(host, "<Configure>", fit, add="+")


# Call change when size crosses least
def on_cramped(frame, least: float, change: Callable[[bool], None], side: str = "height") -> None:
    cramped = False

    def fit(event) -> None:
        nonlocal cramped
        size = getattr(event, side)
        if size > 1 and (size / scaling(frame) < least) != cramped:
            cramped = not cramped
            change(cramped)

    tk.Misc.bind(frame, "<Configure>", fit, add="+")


# Fewer columns when narrow
def flow(frame, least: float, choices: Sequence[int] = (4, 2, 1), gap: int = 10) -> Callable[[], None]:
    placed: tuple = ()

    def fit(_event=None) -> None:
        nonlocal placed
        children = frame.winfo_children()
        width = frame.winfo_width() / scaling(frame)
        columns = next((c for c in choices if width / c >= least), choices[-1])
        if (columns, children) == placed:
            return
        placed = (columns, children)
        for column in range(max(choices)):
            used = column < columns
            frame.columnconfigure(column, weight=int(used), uniform="flow" if used else "")
        for index, child in enumerate(children):
            row, column = divmod(index, columns)
            child.grid(row=row, column=column, sticky="nsew", padx=(0, gap), pady=(0, gap))

    tk.Misc.bind(frame, "<Configure>", fit, add="+")
    return fit


# Number ticks up when shown
def show_stat(label, text: str, **kwargs) -> None:
    old = label.cget("text")
    label.configure(text=text, **kwargs)
    digits = text.rstrip("%")
    if text == old or not digits.isdigit() or int(digits) == 0:
        return
    try:
        if not label.winfo_viewable():
            return
    except tk.TclError:
        return
    suffix = text[len(digits):]
    count_up(label, int(digits), lambda v: f"{round(v)}{suffix}", duration_ms=600)


def panel(master, strokes: int = 1, radius: int = config.RADIUS_CARD, **kwargs) -> ctk.CTkFrame:
    frame = ctk.CTkFrame(
        master, fg_color=kwargs.pop("fg_color", config.COLOR_PANEL), border_width=0,
        border_color=config.COLOR_BORDER, corner_radius=radius, **kwargs,
    )
    card_face(frame)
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
    if sys.platform == "win32":
        _paint_while_scrolling(frame)
    return frame


# Repaint uncovered rows at once
def _paint_while_scrolling(frame: ctk.CTkScrollableFrame) -> None:
    canvas = frame._parent_canvas
    move = canvas.yview
    painted = False

    def mark(_event) -> None:
        nonlocal painted
        painted = True

    def paint() -> None:
        nonlocal painted
        canvas.update_idletasks()
        ctypes.windll.user32.RedrawWindow(
            ctypes.c_void_p(canvas.winfo_id()), None, None, RDW_UPDATENOW | RDW_ALLCHILDREN)
        # Marker queues behind exposes
        painted = False
        canvas.event_generate("<<Painted>>", when="tail")
        while not painted and canvas.tk.dooneevent(TCL_WINDOW_EVENTS | TCL_DONT_WAIT):
            if not canvas.winfo_exists():
                return
        canvas.update_idletasks()

    def yview(*args):
        if not args:
            return move()
        before = move()
        move(*args)
        if move() != before and canvas.winfo_viewable():
            paint()

    canvas.bind("<<Painted>>", mark)
    canvas.yview = yview
    frame._scrollbar.configure(command=yview)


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
            frame.after_idle(sync)

    frame.bind("<Configure>", later, add="+")
    canvas.bind("<Configure>", later, add="+")


EMPTY_PICTURES = {
    config.GRAD_CAP_FILE: (112, 92),
    config.CLASSROOM_FILE: (110, 111),
    config.ASSIGNMENT_ICON_FILE: (70, 80),
}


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


def clip(text: str, length: int) -> str:
    return text if len(text) <= length else text[:length - 1].rstrip() + "…"


# Fill leftover room
class SpaceFill(ctk.CTkFrame):
    GAP = 26  # Least room above and below

    def __init__(self, host, used: Callable[[], int], watch: Sequence, icon: str,
                 title: str = "", actions: Sequence[tuple[str, Callable[[], None]]] = (),
                 size: int = 92, wrap: int = 420) -> None:
        super().__init__(host, fg_color="transparent")
        self.used = used
        self.size, self.wrap = size, wrap
        self.shown = False
        self.title_text = ""
        self.buttons: list[ctk.CTkButton] = []
        self._pending = False
        self.set(icon, title, actions)
        for widget in (host, *watch):
            tk.Misc.bind(widget, "<Configure>", lambda _e: self.fit(), add="+")

    def set(self, icon: str, title: str,
            actions: Sequence[tuple[str, Callable[[], None]]] = ()) -> None:
        for child in self.winfo_children():
            child.destroy()
        self.title_text = title
        self.buttons = []
        back = background_of(self)
        SketchIcon(self, icon, size=self.size, color=mix(config.COLOR_ACCENT, back, 0.45),
                   width=2.6).pack()
        if title:
            ctk.CTkLabel(self, text=title, font=config.FONT_CARD_TITLE, justify="center",
                         text_color=config.COLOR_TEXT, wraplength=self.wrap).pack(pady=(4, 0))
        if actions:
            row = ctk.CTkFrame(self, fg_color="transparent")
            row.pack(pady=(12, 4))
            for text, command in actions:
                button = secondary_button(row, text, command, width=20, height=38)
                button.pack(side="left", padx=5)
                self.buttons.append(button)
        self.fit()

    def fit(self) -> None:
        if not self._pending:
            self._pending = True
            self.after_idle(self._fit)

    def _fit(self) -> None:
        self._pending = False
        if not self.winfo_exists():
            return
        gap = self._apply_widget_scaling(self.GAP)
        top, height = self.used(), self.master.winfo_height()
        need = self.winfo_reqheight()
        wide = self.winfo_reqwidth() <= self.master.winfo_width()
        self.shown = bool(self.title_text) and wide and height - top >= need + 2 * gap
        if self.shown:
            tk.Place.place_configure(self, relx=0.5, y=top + (height - top) // 2, anchor="center")
            tk.Misc.tkraise(self)
        else:
            tk.Place.place_forget(self)


def fill_under(scroller: ctk.CTkScrollableFrame, icon: str, title: str = "", actions=(),
               **kwargs) -> SpaceFill:
    host, canvas = scroller._parent_frame, scroller._parent_canvas
    return SpaceFill(host, lambda: canvas.winfo_y() + scroller.winfo_reqheight(),
                     (scroller, canvas), icon, title, actions, **kwargs)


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
        if pencil.winfo_manager():
            # Finish the word first
            pencil.after_lap(lambda: (
                pencil.hide(), show_body(content, empty, text, label, label_pad)))
            return
    if text:
        empty.set_text(text)
        # Lift off center
        empty.pack(expand=True, pady=(0, 48))
        return
    if label is not None and label.cget("text"):
        label.pack(anchor="w", pady=(0, label_pad))
    content.pack(fill="both", expand=True)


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


def separator(master) -> Squiggle:
    return Squiggle(master, width=None, color=config.COLOR_BORDER, thickness=1.4, wave=1.2,
                    hook=False, height=8)


def is_disabled(widget) -> bool:
    return widget.cget("state") == "disabled"


def set_enabled(widget, enabled: bool) -> None:
    widget.configure(state="normal" if enabled else "disabled")


def fill_course_grid(frame, courses: list[Course], on_open: Callable[[Course], None],
                     meta: Callable[[Course], str] | None = None,
                     due: Callable[[Course], str] | None = None) -> None:
    for child in frame.winfo_children():
        child.destroy()

    for course in courses:
        course_card(frame, course.title, lambda c=course: on_open(c),
                    meta(course) if meta else "", course.image_path, course.description,
                    due(course) if due else "")
    if not hasattr(frame, "_fit_cards"):
        frame._fit_cards = flow(frame, COURSE_CARD_SIZE[0] + 5,
                                range(COURSE_GRID_COLUMNS, 0, -1), gap=config.PADDING)
    frame._fit_cards()


THUMB_COLORS = (config.COLOR_LEARN, config.COLOR_FLASHCARDS, config.COLOR_TEST)


# Same title, same tint
def course_tint(title: str) -> str:
    return mix(THUMB_COLORS[sum(map(ord, title)) % len(THUMB_COLORS)], config.COLOR_BG, 0.62)


# Title band over next deadline
class CourseCard(ctk.CTkFrame):

    def __init__(self, master, title: str, command=None, meta: str = "", image_path: str = "",
                 description: str = "", due: str = "") -> None:
        width, height = COURSE_CARD_SIZE
        super().__init__(master, fg_color=config.COLOR_BLUE_MID, corner_radius=config.RADIUS_CARD,
                         border_width=0, border_color=config.COLOR_BORDER, width=width,
                         height=height, cursor="hand2")
        self.pack_propagate(False)
        self.command = command
        card_face(self)
        sketch(self, width=1.4, hover=True, hover_color=config.COLOR_PURPLE)
        self.band = ctk.CTkFrame(self, corner_radius=14, height=76, border_width=0)
        self.band.pack(fill="x", padx=12, pady=(12, 0))
        self.band.pack_propagate(False)
        # Course picture, else classroom icon
        if image_path:
            art = _cover(_load(image_path), (56, 56))
            self.mark = ctk.CTkLabel(self.band, text="", image=ctk.CTkImage(
                light_image=art, dark_image=art, size=art.size))
        else:
            self.mark = ImageIcon(self.band, config.CLASSROOM_FILE, 52)
        self.mark.pack(side="right", padx=(6, 12))
        words = ctk.CTkFrame(self.band, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True, padx=(14, 0))
        self.title_label = ctk.CTkLabel(words, text="", font=(config.FONT_SANS_BOLD, 18, "bold"),
                                        text_color=config.COLOR_TEXT, anchor="w", height=24,
                                        width=1)
        self.title_label.pack(fill="x")
        self.description_label = ctk.CTkLabel(words, text="", font=config.FONT_SMALL, anchor="w",
                                              text_color=config.COLOR_TEXT, height=18, width=1,
                                              justify="left", wraplength=130)
        wrap_to(self.description_label, words, 2)
        self.due_label = ctk.CTkLabel(self, text=_clip(due, 30), font=config.FONT_BODY, anchor="w",
                                      text_color=config.COLOR_TEXT, height=22, width=1)
        self.due_label.pack(fill="x", padx=18, pady=(8, 0))
        self.meta_label = SplitLabel(self, text=meta, font=config.FONT_SMALL, height=18)
        self.meta_label.pack(anchor="w", padx=18)
        self.text = ""
        self.configure(text=title, description=description)
        for part in (self, self.band, self.mark, words, self.title_label, self.description_label,
                     self.due_label, self.meta_label):
            part.bind("<Button-1>", lambda _e: self.invoke(), add="+")

    def configure(self, require_redraw=False, **kwargs):
        text = kwargs.pop("text", None)
        color = kwargs.pop("text_color", None)
        description = kwargs.pop("description", None)
        if kwargs or require_redraw:
            super().configure(require_redraw=require_redraw, **kwargs)
        if color is not None:
            self.title_label.configure(text_color=color)
        if text is not None:
            self.text = text
            self.title_label.configure(text=_clip(text, 20))
            self.band.configure(fg_color=course_tint(text))
        if description is not None:
            line = " ".join(description.split())
            self.description_label.configure(text=_clip(line, 46))
            self.description_label.pack_forget()
            if line:
                self.description_label.pack(fill="x")

    config = configure

    def cget(self, attribute_name: str):
        if attribute_name == "text":
            return self.text
        if attribute_name == "text_color":
            return self.title_label.cget("text_color")
        return super().cget(attribute_name)

    def invoke(self) -> None:
        if self.command is not None:
            self.command()


# Crop picture to fill box
def _cover(picture: Image.Image, box: tuple[int, int]) -> Image.Image:
    ratio = max(box[0] / picture.width, box[1] / picture.height)
    resized = picture.resize((round(picture.width * ratio), round(picture.height * ratio)))
    left = (resized.width - box[0]) // 2
    top = (resized.height - box[1]) // 2
    return resized.crop((left, top, left + box[0], top + box[1]))


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def course_card(master, title: str, command=None, meta: str = "", image_path: str = "",
                description: str = "", due: str = "") -> CourseCard:
    return CourseCard(master, title, command, meta, image_path, description, due)


def _load(path) -> Image.Image:
    with Image.open(path) as opened:
        return opened.copy()


def image(file_name: str, size: tuple[int, int]) -> ctk.CTkImage:
    picture = _load(config.ASSETS_DIR / file_name)
    return ctk.CTkImage(light_image=picture, dark_image=picture, size=size)


# Picture icon like SketchIcon
class ImageIcon(ctk.CTkLabel):

    def __init__(self, master, file_name: str, size: float = 20) -> None:
        picture = _load(config.ASSETS_DIR / file_name)
        # Make pictures slightly larger
        scale = (size + 4) / max(picture.size)
        shape = (round(picture.width * scale), round(picture.height * scale))
        self.picture = ctk.CTkImage(light_image=picture, dark_image=picture, size=shape)
        super().__init__(master, text="", image=self.picture, width=size + 4, height=size + 4)

    def set_color(self, color: str, background: str | None = None) -> None:
        """Pictures keep their colours"""


# Drawn or png icon
def icon_mark(master, icon: str, size: float = 20, color: str = config.COLOR_ACCENT,
              width: float = 1.6):
    if icon.endswith(".png"):
        return ImageIcon(master, icon, size)
    return SketchIcon(master, icon, size=size, color=color, width=width)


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
