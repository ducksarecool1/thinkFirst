import ctypes
import os
import time
import tkinter as tk
from collections.abc import Callable

from app import config, settings
from app.widgets.sketch import Animator, ease_out_cubic, rounded_outline, scaling

SWEEP_MS = 460
GROW_MS = 240
SETTLE_MS = 320  # Longest wait for new page
SETTLE_POLL_MS = 12
CLICK_FRESH_S = 1.0
MIN_CARD = (150, 60)  # Smaller clicks don't grow


# Never copy another app's window
def _on_top(app) -> bool:
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = user.GetAncestor.restype = ctypes.c_void_p
    return user.GetForegroundWindow() == user.GetAncestor(ctypes.c_void_p(app.winfo_id()), 2)


# Grab window area from screen
def snapshot(app, box: tuple[int, int, int, int]):
    if os.name != "nt" or not _on_top(app):
        return None
    from PIL import ImageGrab, ImageTk

    x, y = app.winfo_rootx() + box[0], app.winfo_rooty() + box[1]
    try:
        picture = ImageGrab.grab((x, y, x + box[2], y + box[3]), all_screens=True)
    except OSError:
        return None
    return ImageTk.PhotoImage(picture, master=app)


# Remember which card was clicked
def track_clicks(app) -> None:
    def pressed(event) -> None:
        widget = event.widget
        while widget is not None and not isinstance(widget, str):
            if getattr(widget, "_sketch", None) is not None:
                app._clicked_card = (time.monotonic(), widget.winfo_rootx(), widget.winfo_rooty(),
                                     widget.winfo_width(), widget.winfo_height())
                return
            widget = getattr(widget, "master", None)

    app.bind("<ButtonPress-1>", pressed, add="+")


# Old picture over new page
class Curtain(tk.Canvas):

    def __init__(self, app, box: tuple[int, int, int, int], photo, back: bool) -> None:
        self.box = box
        self.back = back
        self.photo = photo
        super().__init__(app, bg=config.COLOR_BG, highlightthickness=0, bd=0)
        x, y, w, h = box
        self.picture = self.create_image(0, 0, anchor="nw", image=photo) if photo else None
        tk.Place.place_configure(self, x=x, y=y, width=w, height=h)
        self.tk.call("raise", self._w)
        self.scale_by = scaling(app)
        self.line_width = max(2, round(3 * self.scale_by))
        self.edge = self.create_line(0, 0, 0, h, fill=config.COLOR_ACCENT,
                                     width=self.line_width, state="hidden")

    def grow(self, card: tuple[float, float, float, float], done: Callable[[], None]) -> None:
        _x, _y, w, h = self.box
        shape = self.create_polygon(0, 0, 0, 0, 0, 0, fill=config.COLOR_BLUE,
                                    outline=config.COLOR_ACCENT, width=2 * self.scale_by)

        def step(t: float) -> None:
            x0, y0 = card[0] * (1 - t), card[1] * (1 - t)
            x1 = card[0] + card[2] + (w - card[0] - card[2]) * t
            y1 = card[1] + card[3] + (h - card[1] - card[3]) * t
            radius = 18 * self.scale_by * (1 - t) + 1
            self.coords(shape, *[v for p in rounded_outline(x0, y0, x1, y1, radius) for v in p])

        Animator.of(self).tween(GROW_MS, step, ease_out_cubic, key="curtain", done=done)

    # Straight line reveals new page
    def sweep(self, done: Callable[[], None]) -> None:
        x, y, w, h = self.box
        half = self.line_width / 2
        self.itemconfigure(self.edge, state="normal")
        self.tag_raise(self.edge)
        shift = 0

        def step(t: float) -> None:
            nonlocal shift
            gone = min(w - 1, round(t * w))
            left = 0 if self.back else gone
            tk.Place.place_configure(self, x=x + left, y=y, width=w - gone, height=h)
            line_x = w - gone - half if self.back else half
            self.coords(self.edge, line_x, 0, line_x, h)
            # Hold the picture still
            for item in self.find_all():
                if item != self.edge:
                    self.move(item, shift - left, 0)
            shift = left

        Animator.of(self).tween(SWEEP_MS, step, lambda t: t, key="curtain", done=done)


def _box_of(app, widget) -> tuple[int, int, int, int]:
    return (widget.winfo_rootx() - app.winfo_rootx(), widget.winfo_rooty() - app.winfo_rooty(),
            widget.winfo_width(), widget.winfo_height())


def redraw_area(area, change: Callable[[], None], entrance=None, back: bool = False,
                grow: bool = False) -> None:
    app = area.winfo_toplevel()
    entrance = entrance or area

    def enter() -> None:
        try:
            if entrance.winfo_exists():
                Animator.of(app).play_entrance(entrance)
        except tk.TclError:
            pass

    old = getattr(app, "_curtain", None)
    if not (settings.current.animations and settings.current.page_wipe) \
            or not app.winfo_viewable() or not area.winfo_viewable() or area.winfo_width() < 120:
        change()
        enter()
        return
    box = _box_of(app, area)
    photo = snapshot(app, box)
    if photo is None:
        change()
        enter()
        return
    curtain = Curtain(app, box, photo, back)
    app._curtain = curtain
    app._curtain_since = time.monotonic()
    if old is not None:
        _drop(app, old)
    try:
        change()
    except BaseException:
        _drop(app, curtain)
        raise
    app.update_idletasks()
    animator = Animator.of(app)
    card = _card_in(app, box) if grow and not back else None
    started = time.monotonic()

    def finish() -> None:
        _drop(app, curtain)

    def sweep() -> None:
        if curtain.winfo_exists():
            enter()
            curtain.sweep(finish)

    # Wait until outlines are drawn
    def settle() -> None:
        if not curtain.winfo_exists():
            return
        waited = (time.monotonic() - started) * 1000
        if waited < SETTLE_MS and (animator.rendering or waited < SETTLE_POLL_MS * 2):
            app.after(SETTLE_POLL_MS, settle)
            return
        app._curtain_since = time.monotonic()
        if card is not None:
            curtain.grow(card, sweep)
        else:
            sweep()

    app.after(SETTLE_POLL_MS, settle)


def _card_in(app, box) -> tuple | None:
    when, x, y, w, h = getattr(app, "_clicked_card", (0, 0, 0, 0, 0))
    app._clicked_card = (0, 0, 0, 0, 0)
    if time.monotonic() - when > CLICK_FRESH_S or w < MIN_CARD[0] or h < MIN_CARD[1]:
        return None
    if w > box[2] * 0.7 and h > box[3] * 0.7:
        return None
    return x - app.winfo_rootx() - box[0], y - app.winfo_rooty() - box[1], w, h


def _drop(app, curtain) -> None:
    if getattr(app, "_curtain", None) is curtain:
        app._curtain = None
    try:
        curtain.destroy()
    except tk.TclError:
        pass


def changing(app) -> bool:
    return getattr(app, "_curtain", None) is not None and \
        time.monotonic() - getattr(app, "_curtain_since", 0) < 1.2
