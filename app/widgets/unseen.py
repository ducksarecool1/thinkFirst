# Fewer shapes and windows behind plain CTk widgets

import tkinter

from customtkinter import CTkButton, CTkFrame, CTkLabel
from customtkinter.windows.widgets.core_rendering import DrawEngine


# Covered by a face, or see-through
def _unseen(widget) -> bool:
    if widget.__dict__.get("_background_corner_colors") is not None:
        return False
    face = widget.__dict__.get("_face")
    if face is not None and face.colors() is not None:
        return True
    # Plain buttons fill on hover
    return (not isinstance(widget, CTkButton) and widget._fg_color == "transparent"
            and not widget._border_width)


# Unmapped canvases never become Windows windows
def _drop_canvas(widget) -> None:
    color = widget._apply_appearance_mode(widget._bg_color)
    look = (color, widget._apply_widget_scaling(widget._desired_width),
            widget._apply_widget_scaling(widget._desired_height))
    # Warning, regridding on every resize never settles
    if widget.__dict__.get("_bare") == look:
        return
    widget._bare = look
    tkinter.Frame.configure(widget, bg=color)
    if isinstance(widget, CTkFrame):
        widget._canvas.place_forget()
        return
    # Label fills the space, so clicks still land
    widget._canvas.grid_forget()
    widget.grid_columnconfigure(0, minsize=round(look[1]))
    widget.grid_rowconfigure(0, minsize=round(look[2]))
    widget._create_grid()


# Outlines, faces and bindings live on the canvas
def keep_canvas(widget) -> None:
    widget._keep_canvas = True
    _show_canvas(widget)


def _show_canvas(widget) -> None:
    if widget.__dict__.get("_bare") is None:
        return
    widget._bare = None
    if isinstance(widget, CTkFrame):
        widget._canvas.place(x=0, y=0, relwidth=1, relheight=1)
    elif isinstance(widget, CTkLabel):
        widget._canvas.grid(row=0, column=0, sticky="nswe")
        widget.grid_rowconfigure(0, minsize=0)
        widget.grid_columnconfigure(0, minsize=0)
        widget._create_grid()


# Skip CTk shapes nobody sees
def install() -> None:
    # Warning, keep first versions across reloads
    if not hasattr(DrawEngine, "_plain_rect"):
        DrawEngine._plain_rect = DrawEngine.draw_rounded_rect_with_border
        CTkFrame._plain_bind = CTkFrame.bind
        CTkLabel._plain_grid = CTkLabel._create_grid
    plain_rect, plain_bind = DrawEngine._plain_rect, CTkFrame._plain_bind
    plain_grid = CTkLabel._plain_grid

    def draw(self, *args, **kwargs) -> bool:
        widget = self._canvas.master
        if not isinstance(widget, (CTkFrame, CTkLabel, CTkButton)):
            return plain_rect(self, *args, **kwargs)
        if _unseen(widget):
            self._canvas.delete("inner_parts", "border_parts")
            if (not isinstance(widget, CTkButton)
                    and not widget.__dict__.get("_keep_canvas", False)):
                _drop_canvas(widget)
            return False
        _show_canvas(widget)
        return plain_rect(self, *args, **kwargs)

    def bind(self, sequence=None, command=None, add=True):
        plain_bind(self, sequence, command, add)
        keep_canvas(self)

    def grid(self) -> None:
        plain_grid(self)
        if self.__dict__.get("_bare") is not None:
            self._label.grid_configure(sticky="nswe")

    DrawEngine.draw_rounded_rect_with_border = draw
    CTkLabel._create_grid = grid
    CTkFrame.bind = bind
