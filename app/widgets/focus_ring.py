"""The study timer's dial: a hand-drawn ring that the cyan line eats around as time runs out"""

import math
import tkinter as tk

from app import config
from app.widgets.sketch import (
    Jitter, Stroke, _CanvasDrawable, background_of, font_for, resample, scaling, stroke_points,
)


class FocusRing(tk.Canvas):
    def __init__(self, master, size: float = 200) -> None:
        scale = self.scale = scaling(master)
        self.size = size
        self.fraction = 1.0  # how much of the time is left
        super().__init__(master, width=size * scale, height=size * scale,
                         bg=background_of(master), highlightthickness=0, bd=0)
        self._track = Stroke(self)
        self._progress = Stroke(self)
        self._progress_jitter = Jitter()
        middle = size * scale / 2
        radius = middle - 12 * scale
        # starts at twelve o'clock and goes clockwise, like a kitchen timer
        ring = [
            (middle + radius * math.sin(2 * math.pi * i / 72),
             middle - radius * math.cos(2 * math.pi * i / 72))
            for i in range(73)
        ]
        self._samples = resample(ring, 4 * scale)
        self._time = self.create_text(middle, middle - 6 * scale, text="",
                                      font=font_for(self, (config.FONT_HANDWRITTEN, 46)),
                                      fill=config.COLOR_TEXT)
        self._caption = self.create_text(middle, middle + 34 * scale, text="",
                                         font=font_for(self, config.FONT_SMALL),
                                         fill=config.COLOR_TEXT_MUTED)
        self.drawable = _CanvasDrawable(self, self._redraw, amplitude=0.8)
        self.drawable.safe_redraw()

    def set(self, fraction: float, time_text: str, caption: str) -> None:
        self.fraction = max(0.0, min(1.0, fraction))
        self.itemconfigure(self._time, text=time_text)
        self.itemconfigure(self._caption, text=caption)
        self.drawable.safe_redraw()

    def cget(self, key):
        if key == "text":
            return self.itemcget(self._time, "text")
        return super().cget(key)

    def draw_on(self, delay_ms: float = 0) -> None:
        self.drawable.draw_on(delay_ms)

    def _redraw(self) -> None:
        drawable = self.drawable
        amplitude = drawable.amplitude(0.8 * self.scale)
        frame = drawable.frame()
        still = drawable.settled()
        track = stroke_points(self._samples, drawable.jitter, amplitude, frame, drawable.reveal)
        self._track.draw(track, config.COLOR_BORDER, 2 * self.scale, still)
        shown = self.fraction * drawable.reveal
        progress = []
        if shown > 0.005:
            progress = stroke_points(self._samples, self._progress_jitter, amplitude, frame, shown)
        self._progress.draw(progress, config.COLOR_ACCENT, 6 * self.scale, still)
