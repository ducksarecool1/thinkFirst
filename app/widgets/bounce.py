# Playful motion for any packed widget

import math
import tkinter as tk

from app import settings
from app.widgets.sketch import Animator, scaling

HOP_MS = 620
SHAKE_MS = 420


# Falls, then settles in smaller bounces
def bounce_out(t: float) -> float:
    for limit, shift, base in ((1 / 2.75, 0.0, 0.0), (2 / 2.75, 1.5, 0.75),
                               (2.5 / 2.75, 2.25, 0.9375)):
        if t < limit:
            return 7.5625 * (t - shift / 2.75) ** 2 + base
    return 1.0 if t >= 1 else 7.5625 * (t - 2.625 / 2.75) ** 2 + 0.984375


# Two hops off the ground, 0 to 1 high
def hop_height(t: float) -> float:
    if t >= 1:
        return 0.0
    return math.sin(math.pi * t / 0.6) if t < 0.6 else 0.35 * math.sin(math.pi * (t - 0.6) / 0.4)


def _pads(widget, side: str) -> tuple[int, int]:
    # One number or a pair
    found = tk.Pack.pack_info(widget)[side]
    pads = [int(p) for p in (found if isinstance(found, tuple) else (found,))]
    return pads[0], pads[-1]


# Move inside its own padding, nothing resizes
def _slide(widget, side: str, reach: float, curve, duration: int) -> None:
    if not settings.current.animations or widget.winfo_manager() != "pack":
        return
    bases = widget.__dict__.setdefault("_slide_bases", {})
    before, after = bases.setdefault(side, _pads(widget, side))
    reach = min(reach * scaling(widget), before)

    def step(t: float) -> None:
        shift = round(reach * curve(t))
        if widget.winfo_manager() == "pack":
            widget.tk.call("pack", "configure", widget._w, f"-{side}",
                           (before + shift, max(0, after - shift)))

    Animator.of(widget).tween(duration, step, lambda t: t, key=(id(widget), "slide", side),
                              done=lambda: bases.pop(side, None))


def hop(widget, height: float = 9) -> None:
    _slide(widget, "pady", height, lambda t: -hop_height(t), HOP_MS)


def shake(widget, width: float = 11) -> None:
    _slide(widget, "padx", width,
           lambda t: 0.0 if t >= 1 else math.sin(6 * math.pi * t) * (1 - t), SHAKE_MS)
