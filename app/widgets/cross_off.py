import tkinter as tk
from collections.abc import Callable

from app import config
from app.widgets.sketch import (
    Animator, Jitter, Stroke, background_of, ease_in_out, font_for, mix, resample, scaling,
    stroke_points,
)

CROSS_MS = 480
FADE = 0.45  # Finished text towards the background


# Text a pencil line can cross out
class CrossOff(tk.Canvas):

    def __init__(self, master, text: str, width: int, font: tuple = config.FONT_BODY,
                 done: bool = False) -> None:
        self.back = background_of(master)
        super().__init__(master, bg=self.back, highlightthickness=0, bd=0)
        self.text = text
        scale = self.scale_by = scaling(master)
        face = font_for(self, font)
        self.lines = _wrap(text, face, width * scale)
        self.widths = [face.measure(line) for line in self.lines]
        self.line_height = face.metrics("linespace")
        self.words = [
            self.create_text(0, row * self.line_height, text=line, font=face, anchor="nw",
                             fill=config.COLOR_TEXT)
            for row, line in enumerate(self.lines)
        ]
        self.configure(width=max(self.widths) + round(4 * scale),
                       height=self.line_height * len(self.lines))
        self.strokes = [Stroke(self) for _ in self.lines]
        self.jitters = [Jitter() for _ in self.lines]
        self.share = 0.0
        if done:
            self.draw(1.0)

    # Lines fill one after another
    def draw(self, share: float) -> None:
        self.share = share
        left = sum(self.widths) * share
        scale = self.scale_by
        color = mix(config.COLOR_TEXT, self.back, FADE * share)
        for row, (item, stroke, jitter, wide) in enumerate(
                zip(self.words, self.strokes, self.jitters, self.widths)):
            self.itemconfigure(item, fill=color)
            reach = min(wide, left)
            left -= reach
            if reach < 4:
                continue
            y = (row + 0.56) * self.line_height
            samples = resample([(1, y), (reach, y)], 4 * scale)
            stroke.draw(stroke_points(samples, jitter, 1.1 * scale, 0, 1.0), config.COLOR_PURPLE,
                        2.4 * scale, share >= 1)
            stroke.raise_()

    def cross(self, done: Callable[[], None]) -> None:
        def step(share: float) -> None:
            if self.winfo_exists():
                self.draw(share)

        Animator.of(self).tween(CROSS_MS, step, ease_in_out, done=done, key=(id(self), "cross"))


def _wrap(text: str, face, width: float) -> list[str]:
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if lines[-1] and face.measure(longer) > width:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines
