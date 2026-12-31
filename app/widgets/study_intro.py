import math
import tkinter as tk
from collections.abc import Callable

from app import config, settings
from app.widgets.sketch import (
    Animator, ease_out_expo, font_for, mix, resample, rounded_outline, scaling, spring, wave_points,
)

DURATION_MS = 2500
CARD_W, CARD_H = 120, 78
TAGLINE = "Make flashcards and practice tests from your notes."


class StudyIntro(tk.Canvas):
    def __init__(self, master, on_done: Callable[[], None], word: str = "Study",
                 tagline: str = TAGLINE) -> None:
        self.bg = config.COLOR_BG
        super().__init__(master, bg=self.bg, highlightthickness=0, bd=0, takefocus=1)
        self.on_done = on_done
        self.word, self.tagline = word, tagline
        self.progress = 0.0
        self._ended = False
        self.scale = scaling(master)
        self.bind("<Button-1>", lambda _e: self.skip())
        self.bind("<Key>", lambda _e: self.skip())
        self.bind("<Configure>", lambda _e: self._draw())

    def play(self) -> None:
        self.place(relx=0, rely=0, relwidth=1, relheight=1)
        tk.Misc.lift(self)  # Canvas.lift only moves items
        self.focus_set()
        if not settings.current.animations:
            self.skip()
            return

        def step(t: float) -> None:
            self.progress = t
            self._draw()

        Animator.of(self).tween(DURATION_MS, step, lambda t: t, key=(id(self), "intro"),
                                done=self.skip)

    def skip(self) -> None:
        if self._ended:
            return
        self._ended = True
        Animator.of(self).tweens = [
            t for t in Animator.of(self).tweens if t["key"] != (id(self), "intro")
        ]
        try:
            self.place_forget()
            self.destroy()
        except tk.TclError:
            pass
        self.on_done()

    @staticmethod
    def _phase(t: float, start: float, end: float) -> float:
        return max(0.0, min(1.0, (t - start) / (end - start)))

    def _draw(self) -> None:
        if self._ended:
            return
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 50 or height < 50:
            return
        s = self.scale
        t = self.progress
        # Lift and fade out
        leave = ease_out_expo(self._phase(t, 0.8, 1.0))
        lift = -40 * s * leave
        cx, cy = width / 2, height / 2 - 30 * s + lift

        def fade(color: str, amount: float) -> str:
            return mix(self.bg, color, max(0.0, min(1.0, amount)) * (1 - leave))

        for n, angle in enumerate((-14, 0, 14)):
            appear = spring(self._phase(t, 0.02 + n * 0.06, 0.38 + n * 0.06))
            turn = self._phase(t, 0.18 + n * 0.08, 0.36 + n * 0.08)
            squash = abs(math.cos(turn * math.pi))  # Edge-on at zero
            face = config.COLOR_ACCENT if turn > 0.5 else config.COLOR_SURFACE_ALT
            spread = (n - 1) * 92 * s * appear
            x = cx + spread
            y = cy - 70 * s + abs(n - 1) * 12 * s
            w = CARD_W * s * max(0.04, squash) * min(1.0, max(0.0, appear))
            h = CARD_H * s * min(1.0, max(0.0, appear))
            if w < 1 or h < 1:
                continue
            rad = math.radians(angle * appear)
            points = rounded_outline(-w / 2, -h / 2, w / 2, h / 2, min(14 * s, h / 2))
            rotated = [
                (x + px * math.cos(rad) - py * math.sin(rad),
                 y + px * math.sin(rad) + py * math.cos(rad))
                for px, py in points
            ]
            self.create_polygon(*[v for p in rotated for v in p], fill=fade(face, appear),
                                outline=fade(config.COLOR_BORDER, appear), width=1.4 * s)

        word = font_for(self, (config.FONT_HANDWRITTEN, 64))
        write = ease_out_expo(self._phase(t, 0.3, 0.62))
        text_y = cy + 40 * s
        text_w = word.measure(self.word)
        self.create_text(cx, text_y, text=self.word, font=word,
                         fill=fade(config.COLOR_TEXT, 1.0))
        left = cx - text_w / 2
        cover_x = left + text_w * write
        self.create_rectangle(cover_x, text_y - 60 * s, left + text_w + 10 * s, text_y + 60 * s,
                              fill=self.bg, outline="")

        line = ease_out_expo(self._phase(t, 0.52, 0.74))
        if line > 0:
            points = wave_points(text_w + 30 * s, 12 * s, 2.6, 7, True, s)
            samples = resample([(left - 15 * s + px, text_y + 44 * s + py) for px, py in points],
                               5 * s)
            shown = samples[: max(2, int(len(samples) * line))]
            self.create_line(*[v for p in shown for v in p], fill=fade(config.COLOR_ACCENT, 1.0),
                             width=5 * s, capstyle="round", smooth=True)

        tagline = self._phase(t, 0.6, 0.78)
        self.create_text(cx, text_y + 84 * s, text=self.tagline,
                         font=font_for(self, (config.FONT_SANS, 16)),
                         fill=fade(config.COLOR_TEXT_MUTED, tagline))
        self.create_text(width - 24 * s, height - 20 * s, anchor="e",
                         text="Skip  (any key)", font=font_for(self, config.FONT_SMALL),
                         fill=fade(config.COLOR_TEXT_MUTED, 0.8))
