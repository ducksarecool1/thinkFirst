"""Hand-drawn lines for the whole interface

Every border, underline and divider here is a canvas polyline pushed slightly off its ideal path.
Three jittered versions of each line are cycled a few times a second ("line boil", the way
hand-drawn animation wobbles), new lines draw themselves on when a screen opens, and clicks and
hovers give a line a short damped wobble. settings.current turns the motion and the squiggles off
independently: without squiggles the same code draws clean rounded rectangles.
"""

import bisect
import math
import random
import re
import time
import tkinter as tk
import tkinter.font as tkfont
import weakref
from collections.abc import Callable, Sequence

import customtkinter as ctk
from PIL import Image, ImageTk

from app import config, settings

BOIL_MS = 200
FRAME_MS = 16
BOIL_FRAMES = 3
DRAW_ON_MS = 420
STAGGER_MS = 35
STAGGER_CAP_MS = 300
KICK_MS = 560

LOGO_CROP = (40, 12, 562, 196)
LOGO_UNDERLINE = [
    (43, 187.5), (49, 182.0), (55, 175.0), (61, 172.5), (73, 169.0), (85, 166.5), (97, 163.0),
    (109, 160.0), (121, 158.0), (139, 158.0), (151, 158.0), (163, 160.5), (175, 165.5),
    (187, 173.5), (199, 180.0), (211, 181.5), (235, 182.0), (247, 181.0), (259, 179.0),
    (271, 176.0), (289, 174.0), (307, 172.5), (325, 172.0), (337, 174.5), (349, 177.5),
    (367, 178.0), (391, 177.0), (409, 178.0), (421, 180.0), (439, 181.0), (451, 177.5),
    (463, 172.5), (475, 166.5), (487, 162.5), (499, 162.5), (517, 161.5), (529, 158.5),
    (541, 155.0), (553, 151.5),
]
LOGO_LINE_WIDTH = 7


def ease_out_expo(t: float) -> float:
    return 1.0 if t >= 1 else 1 - 2 ** (-10 * t)


def spring(t: float, damping: float = 6.5, frequency: float = 1.9) -> float:
    """0 to 1 with one soft overshoot, settled by t = 1"""
    if t >= 1:
        return 1.0
    return 1 - math.exp(-damping * t) * math.cos(2 * math.pi * frequency * t)


def wobble(t: float, damping: float = 5.5, frequency: float = 3.0) -> float:
    """Starts and ends at 0, swings in between: a plucked string"""
    if t >= 1:
        return 0.0
    return math.exp(-damping * t) * math.sin(2 * math.pi * frequency * t)


def scaling(widget) -> float:
    try:
        return ctk.ScalingTracker.get_widget_scaling(widget)
    except (AttributeError, KeyError, tk.TclError):
        return 1.0


def resolve_color(widget, color) -> str:
    if isinstance(color, (tuple, list)):
        if hasattr(widget, "_apply_appearance_mode"):
            return widget._apply_appearance_mode(color)
        return color[-1]
    return color


def background_of(widget) -> str:
    """The colour actually painted behind a widget, for plain tk canvases placed on CTk frames"""
    current = widget
    while current is not None:
        if isinstance(current, (ctk.CTkBaseClass, ctk.CTk, ctk.CTkToplevel, ctk.CTkScrollableFrame)):
            fg = current.cget("fg_color")
            if fg not in (None, "transparent"):
                return resolve_color(current, fg)
            if isinstance(current, ctk.CTkScrollableFrame):
                current = current._parent_frame
                continue
        elif current is not widget:
            try:
                return current.cget("bg")
            except tk.TclError:
                pass
        current = current.master
    return config.COLOR_BG


def mix(color_a: str, color_b: str, amount: float) -> str:
    """Blend from a to b, amount 0..1"""
    amount = max(0.0, min(1.0, amount))
    a = [int(color_a[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(color_b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b))


def font_for(widget, spec: tuple, pixels: float | None = None) -> tkfont.Font:
    """A tk font sized like CustomTkinter sizes its own: pixels times the widget scaling"""
    family = spec[0]
    size = pixels if pixels is not None else spec[1] * scaling(widget)
    slant = "italic" if "italic" in spec[2:] else "roman"
    weight = "bold" if "bold" in spec[2:] else "normal"
    root = widget._root()
    cache = root.__dict__.setdefault("_sketch_fonts", {})
    key = (family, round(size), slant, weight)
    found = cache.get(key)
    if found is None:
        found = tkfont.Font(root=root, family=family, size=-max(1, round(size)),
                            slant=slant, weight=weight)
        cache[key] = found
    return found


class Jitter:
    """A seeded wobble along a line: the same seed gives the same hand every time"""

    def __init__(self, seed: int | None = None) -> None:
        rng = random.Random(seed if seed is not None else random.random())
        wavelengths = (rng.uniform(80, 140), rng.uniform(30, 46), rng.uniform(13, 19))
        weights = (0.55, 0.3, 0.15)
        bases = [rng.uniform(0, 2 * math.pi) for _ in wavelengths]
        self.frames = []
        for _ in range(BOIL_FRAMES):
            self.frames.append([
                (weight, wavelength, base + rng.uniform(-1.1, 1.1))
                for weight, wavelength, base in zip(weights, wavelengths, bases)
            ])

    def offset(self, distance: float, frame: int) -> float:
        return sum(
            weight * math.sin(2 * math.pi * distance / wavelength + phase)
            for weight, wavelength, phase in self.frames[frame % BOIL_FRAMES]
        )


def rounded_outline(
    x0: float, y0: float, x1: float, y1: float, radius: float, tail: float = 0,
    tail_right: bool = False,
) -> list[tuple[float, float]]:
    """Clockwise outline of a rounded rectangle, with a speech-bubble tail at the bottom left
    (or bottom right, for things the signed-in user said themselves)"""
    radius = max(0.0, min(radius, (x1 - x0) / 2, (y1 - y0) / 2))
    points: list[tuple[float, float]] = []

    def arc(cx: float, cy: float, start: float, end: float) -> None:
        steps = max(2, int(abs(end - start) / 12))
        for i in range(steps + 1):
            angle = math.radians(start + (end - start) * i / steps)
            points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))

    points.append((x0 + radius, y0))
    points.append((x1 - radius, y0))
    arc(x1 - radius, y0 + radius, -90, 0)
    points.append((x1, y1 - radius))
    arc(x1 - radius, y1 - radius, 0, 90)
    if tail and tail_right:
        tail_x = x1 - radius - tail * 0.55
        points.append((tail_x, y1))
        points.append((tail_x, y1 + tail))
        points.append((tail_x - tail * 1.1, y1))
    elif tail:
        tail_left = x0 + radius + tail * 0.55
        points.append((tail_left + tail * 1.1, y1))
        points.append((tail_left, y1 + tail))
        points.append((tail_left, y1))
    points.append((x0 + radius, y1))
    arc(x0 + radius, y1 - radius, 90, 180)
    points.append((x0, y0 + radius))
    arc(x0 + radius, y0 + radius, 180, 270)
    return points


def resample(
    points: Sequence[tuple[float, float]], spacing: float, extra: float = 0
) -> list[tuple[float, float, float, float, float]]:
    """Evenly spaced (x, y, normal x, normal y, distance) along a polyline

    `extra` keeps walking past the end for that many pixels, starting over at the first point,
    so a closed shape overlaps itself where the pen lifts, like a quick hand-drawn box
    """
    segments = []
    starts = []
    total = 0.0
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        length = math.hypot(bx - ax, by - ay)
        if length > 0:
            segments.append((ax, ay, bx, by, length))
            starts.append(total)
            total += length
    if not segments:
        return []
    count = max(2, int((total + extra) / spacing) + 1)
    result = []
    for i in range(count):
        distance = min(i * spacing, total + extra)
        local = distance - total if distance > total else distance
        index = max(0, bisect.bisect_right(starts, local) - 1)
        ax, ay, bx, by, length = segments[index]
        t = min(1.0, (local - starts[index]) / length)
        tx, ty = (bx - ax) / length, (by - ay) / length
        result.append((ax + (bx - ax) * t, ay + (by - ay) * t, ty, -tx, distance))
    return result


class Animator:
    """One timer per window drives every tween and the boil of every visible line"""

    def __init__(self, root) -> None:
        self.root = root
        self.items: list[weakref.ref] = []
        self.tweens: list[dict] = []
        self.frame = 0
        self.visible: Callable[[object], bool] = lambda widget: True
        self._after: str | None = None
        self._last_boil = 0.0
        self._burst_start = 0.0
        self._burst_count = 0

    @staticmethod
    def of(widget) -> "Animator":
        root = widget.winfo_toplevel()
        found = getattr(root, "_sketch_animator", None)
        if found is None:
            found = Animator(root)
            root._sketch_animator = found
        return found

    def register(self, item: "Drawable") -> None:
        self.items.append(weakref.ref(item))
        self._wake()

    def tween(
        self,
        duration_ms: float,
        step: Callable[[float], None],
        easing: Callable[[float], float] = ease_out_expo,
        delay_ms: float = 0,
        done: Callable[[], None] | None = None,
        key: object = None,
    ) -> None:
        """Call step(eased progress) every frame. A new tween with the same key replaces the old"""
        if key is not None:
            self.tweens = [t for t in self.tweens if t["key"] != key]
        if not settings.current.animations:
            step(easing(1.0))
            if done:
                done()
            return
        start = time.monotonic() + delay_ms / 1000
        self.tweens.append(
            {"start": start, "duration": duration_ms / 1000, "step": step,
             "easing": easing, "done": done, "key": key}
        )
        self._wake(soon=True)

    def stagger(self) -> float:
        """Delay for the next of several lines created together, so they draw on one by one"""
        now = time.monotonic()
        if now - self._burst_start > 0.25:
            self._burst_start = now
            self._burst_count = 0
        delay = min(self._burst_count * STAGGER_MS, STAGGER_CAP_MS)
        self._burst_count += 1
        return delay

    def play_entrance(self, container) -> None:
        """Draw on every line inside `container`, top to bottom in creation order"""
        prefix = str(container) + "."
        index = 0
        for item in self.live_items():
            if str(item.widget).startswith(prefix):
                item.draw_on(min(index * STAGGER_MS, STAGGER_CAP_MS))
                index += 1

    def refresh_all(self) -> None:
        """Redraw everything after a settings change"""
        if not settings.current.animations:
            for tween in self.tweens:
                tween["step"](tween["easing"](1.0))
            self.tweens = []
            self.frame = 0
        for item in self.live_items():
            if not settings.current.animations:
                item.reveal = 1.0
                item.kick_amount = 0.0
            item.redraw()
        self._wake()

    def live_items(self) -> list["Drawable"]:
        alive = []
        kept = []
        for ref in self.items:
            item = ref()
            if item is not None and item.alive():
                alive.append(item)
                kept.append(ref)
        self.items = kept
        return alive

    def _boiling(self) -> bool:
        return settings.current.animations and settings.current.squiggles and bool(self.items)

    def _wake(self, soon: bool = False) -> None:
        if self._after is not None and not soon:
            return
        if self._after is not None:
            try:
                self.root.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        if self.tweens:
            delay = FRAME_MS
        elif self._boiling():
            delay = BOIL_MS
        else:
            return
        try:
            self._after = self.root.after(delay, self._tick)
        except (tk.TclError, RuntimeError):
            self._after = None

    def _tick(self) -> None:
        self._after = None
        now = time.monotonic()
        for tween in list(self.tweens):
            if now < tween["start"]:
                continue
            progress = min(1.0, (now - tween["start"]) / max(tween["duration"], 1e-6))
            try:
                tween["step"](tween["easing"](progress))
            except tk.TclError:
                progress = 1.0
            if progress >= 1.0:
                if tween in self.tweens:
                    self.tweens.remove(tween)
                if tween["done"]:
                    try:
                        tween["done"]()
                    except tk.TclError:
                        pass
        if self._boiling() and now - self._last_boil >= BOIL_MS / 1000:
            self._last_boil = now
            self.frame = (self.frame + 1) % BOIL_FRAMES
            for item in self.live_items():
                if not item.boils:
                    continue
                try:
                    if item.widget.winfo_ismapped() and self.visible(item.widget):
                        item.redraw()
                except tk.TclError:
                    pass
        self._wake()


class Drawable:
    """Shared state of anything that draws sketchy lines: reveal, wobble and boil"""

    boils = True

    def __init__(self, widget) -> None:
        self.widget = widget
        self.reveal = 1.0
        self.kick_amount = 0.0
        self._last_kick = 0.0
        self.animator = Animator.of(widget)
        self.animator.register(self)
        if settings.current.animations and self.animator.visible(widget):
            self.draw_on(self.animator.stagger())

    def alive(self) -> bool:
        try:
            return bool(self.widget.winfo_exists())
        except tk.TclError:
            return False

    def redraw(self) -> None:
        raise NotImplementedError

    def safe_redraw(self) -> None:
        try:
            self.redraw()
        except tk.TclError:
            pass

    def draw_on(self, delay_ms: float = 0) -> None:
        if not settings.current.animations:
            self.reveal = 1.0
            self.safe_redraw()
            return
        self.reveal = 0.0
        self.safe_redraw()

        def step(progress: float) -> None:
            self.reveal = progress
            self.safe_redraw()

        self.animator.tween(DRAW_ON_MS, step, ease_out_expo, delay_ms, key=(id(self), "reveal"))

    def kick(self, strength: float = 1.0) -> None:
        """A short wobble, for hovers, presses and mistakes"""
        now = time.monotonic()
        if not settings.current.animations or now - self._last_kick < 0.25:
            return
        self._last_kick = now

        def step(progress: float) -> None:
            self.kick_amount = strength * wobble(progress)
            self.safe_redraw()

        self.animator.tween(KICK_MS, step, lambda t: t, key=(id(self), "kick"))

    def amplitude(self, base: float) -> float:
        if not settings.current.squiggles:
            return 0.0
        return base * (1 + 2.2 * self.kick_amount)

    def frame(self) -> int:
        return self.animator.frame if settings.current.animations else 0


def stroke_points(
    samples, jitter: Jitter, amplitude: float, frame: int, reveal: float
) -> list[float]:
    shown = samples[: max(2, math.ceil(len(samples) * reveal))] if reveal < 1 else samples
    coords: list[float] = []
    for x, y, nx, ny, distance in shown:
        push = amplitude * jitter.offset(distance, frame)
        coords.extend((x + nx * push, y + ny * push))
    return coords


class SketchBorder(Drawable):
    """A wobbly outline drawn on a CustomTkinter widget's own canvas, in place of its border

    The colour follows the widget's border_color, so mark_invalid and friends keep working.
    """

    def __init__(
        self,
        widget,
        width: float = 1.5,
        amplitude: float = 1.3,
        radius: float | None = None,
        strokes: int = 1,
        tail: float = 0,
        tail_right: bool = False,
        color: str | Callable[[], str] | None = None,
        hover_color: str | None = None,
        focus_color: str | None = None,
        focus_widget=None,
        hover: bool = False,
    ) -> None:
        self.canvas = widget._canvas
        self.line_width = width
        self.base_amplitude = amplitude
        self.radius = radius
        self.tail = tail
        self.tail_right = tail_right
        self.color = color
        self.hover_color = hover_color
        self.focus_color = focus_color
        self.hovered = False
        self.focused = False
        self.jitters = [Jitter() for _ in range(strokes)]
        self.lines: list[int] = []
        self._size = (0, 0)
        self._samples: list = []
        super().__init__(widget)
        widget._sketch = self

        self.canvas.bind("<Configure>", lambda _e: self._resized(), add="+")
        if hover:
            widget.bind("<Enter>", lambda _e: self._set_hover(True), add=True)
            widget.bind("<Leave>", lambda _e: self._set_hover(False), add=True)
            widget.bind("<Button-1>", lambda _e: self.kick(1.0), add=True)
        if focus_widget is not None:
            focus_widget.bind("<FocusIn>", lambda _e: self._set_focus(True), add="+")
            focus_widget.bind("<FocusOut>", lambda _e: self._set_focus(False), add="+")

        original_configure = widget.configure

        def configure(require_redraw=False, **kwargs):
            original_configure(require_redraw=require_redraw, **kwargs)
            if {"border_color", "state", "fg_color", "corner_radius"} & kwargs.keys():
                self._samples = []
                self.safe_redraw()

        widget.configure = configure
        self.safe_redraw()

    def _resized(self) -> None:
        self._samples = []
        self.safe_redraw()

    def _set_hover(self, hovered: bool) -> None:
        if hovered and not self.hovered:
            self.kick(0.55)
        self.hovered = hovered
        self.safe_redraw()

    def _set_focus(self, focused: bool) -> None:
        if focused and not self.focused:
            self.kick(0.5)
        self.focused = focused
        self.safe_redraw()

    def current_color(self) -> str:
        widget = self.widget
        if callable(self.color):
            color = self.color()
        elif self.color is not None:
            color = self.color
        else:
            color = resolve_color(widget, widget.cget("border_color"))
        is_error = color == config.COLOR_ERROR
        if self.focused and self.focus_color and not is_error:
            color = self.focus_color
        elif self.hovered and self.hover_color and not is_error:
            color = self.hover_color
        if getattr(widget, "_state", "normal") == tk.DISABLED:
            color = mix(color, background_of(widget), 0.55)
        return color

    def _outline(self, width: int, height: int, scale: float):
        amplitude = self.base_amplitude * scale
        inset = self.line_width * scale / 2 + amplitude * 1.6 + 1
        radius = self.radius if self.radius is not None else getattr(self.widget, "_corner_radius", 8)
        radius *= scale
        tail = self.tail * scale
        outline = rounded_outline(
            inset, inset, width - inset, height - inset - tail, max(0.0, radius - inset / 2), tail,
            self.tail_right,
        )
        return resample(outline, 7 * scale, extra=9 * scale)

    def redraw(self) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 4 or height < 4:
            return
        scale = scaling(self.widget)
        if not self._samples or self._size != (width, height):
            self._size = (width, height)
            self._samples = self._outline(width, height, scale)
        self.canvas.itemconfigure("border_parts", state="hidden")
        color = self.current_color()
        amplitude = self.amplitude(self.base_amplitude * scale)
        while len(self.lines) < len(self.jitters):
            self.lines.append(self.canvas.create_line(
                0, 0, 1, 1, smooth=True, splinesteps=4, capstyle="round", joinstyle="round"
            ))
        for index, (line, jitter) in enumerate(zip(self.lines, self.jitters)):
            frame = (self.frame() + index) % BOIL_FRAMES
            shift = amplitude * 1.4 * index
            coords = stroke_points(self._samples, jitter, amplitude + shift, frame, self.reveal)
            self.canvas.coords(line, *coords)
            self.canvas.itemconfigure(
                line, fill=color, width=self.line_width * scale * (1 if index == 0 else 0.8)
            )
            self.canvas.tag_raise(line)


def sketch(widget, **options) -> SketchBorder:
    return SketchBorder(widget, **options)


def wave_points(
    width: float, height: float, wave: float, seed: int, hook: bool, scale: float
) -> list[tuple[float, float]]:
    """A loose hand-drawn underline: long uneven swells with a small upturned flick at the start"""
    rng = random.Random(seed)
    swells = [(rng.uniform(90, 150), rng.uniform(0, 6.3)), (rng.uniform(40, 60), rng.uniform(0, 6.3))]
    middle = height / 2
    pad = 4 * scale
    points = []
    step = 6 * scale
    x = pad
    while x <= width - pad:
        y = middle + wave * scale * (
            0.7 * math.sin(2 * math.pi * x / (swells[0][0] * scale) + swells[0][1])
            + 0.3 * math.sin(2 * math.pi * x / (swells[1][0] * scale) + swells[1][1])
        )
        points.append((x, y))
        x += step
    if hook and len(points) > 2:
        first_x, first_y = points[0]
        points.insert(0, (first_x - 2 * scale, first_y + wave * scale * 1.6))
    return points


class Squiggle(tk.Canvas):
    """A wavy stroke: underlines under headings, or a full-width hairline when width is None"""

    def __init__(
        self,
        master,
        width: float | None = None,
        color: str = config.COLOR_ACCENT,
        thickness: float = 4,
        wave: float = 3.0,
        hook: bool = True,
        seed: int | None = None,
        height: float | None = None,
    ) -> None:
        scale = scaling(master)
        self.scale = scale
        self.stretch = width is None
        self.logical_width = width or 100
        self.thickness = thickness
        self.wave = wave
        self.hook = hook
        self.seed = seed if seed is not None else random.randrange(1 << 30)
        self.color = color
        logical_height = height or (wave * 2 + thickness + 8)
        super().__init__(
            master, width=self.logical_width * scale, height=logical_height * scale,
            bg=background_of(master), highlightthickness=0, bd=0,
        )
        self._line = self.create_line(0, 0, 1, 1, smooth=True, capstyle="round", joinstyle="round")
        self._samples: list = []
        self.drawable = _CanvasDrawable(self, self._redraw, amplitude=0.9)
        self.bind("<Configure>", lambda _e: self._resize(), add="+")

    def set_width(self, width: float) -> None:
        self.logical_width = width
        self.configure(width=width * self.scale)
        self._samples = []
        self.drawable.safe_redraw()

    def set_color(self, color: str) -> None:
        self.color = color
        self.drawable.safe_redraw()

    def draw_on(self, delay_ms: float = 0) -> None:
        self.drawable.draw_on(delay_ms)

    def _resize(self) -> None:
        self._samples = []
        self.drawable.safe_redraw()

    def _redraw(self) -> None:
        width = self.winfo_width() if self.stretch else self.logical_width * self.scale
        height = self.winfo_height()
        if width < 6 or height < 2:
            return
        if not self._samples:
            wave = self.wave if settings.current.squiggles else 0
            points = wave_points(width, height, wave, self.seed, self.hook, self.scale)
            self._samples = resample(points, 5 * self.scale)
        amplitude = self.drawable.amplitude(0.9 * self.scale)
        coords = stroke_points(
            self._samples, self.drawable.jitter, amplitude, self.drawable.frame(), self.drawable.reveal
        )
        self.coords(self._line, *coords)
        self.itemconfigure(self._line, fill=self.color, width=self.thickness * self.scale)


class _CanvasDrawable(Drawable):
    def __init__(self, canvas, draw: Callable[[], None], amplitude: float = 1.0) -> None:
        self.jitter = Jitter()
        self._draw = draw
        self.base_amplitude = amplitude
        canvas.drawable = self
        super().__init__(canvas)

    def redraw(self) -> None:
        self._draw()


class WavyDivider(tk.Canvas):
    """The white hand-drawn vertical rule between the two role cards"""

    def __init__(self, master, color: str = config.COLOR_LINE, thickness: float = 2.2) -> None:
        scale = scaling(master)
        self.scale = scale
        self.color = color
        self.thickness = thickness
        self.seed = random.randrange(1 << 30)
        super().__init__(master, width=16 * scale, height=200, bg=background_of(master),
                         highlightthickness=0, bd=0)
        self._line = self.create_line(0, 0, 1, 1, smooth=True, capstyle="round")
        self._samples: list = []
        self.drawable = _CanvasDrawable(self, self._redraw)
        self.bind("<Configure>", lambda _e: self._resize(), add="+")

    def _resize(self) -> None:
        self._samples = []
        self.drawable.safe_redraw()

    def _redraw(self) -> None:
        width, height = self.winfo_width(), self.winfo_height()
        if height < 10:
            return
        if not self._samples:
            rng = random.Random(self.seed)
            middle = width / 2
            wave = 2.2 * self.scale if settings.current.squiggles else 0
            phase = rng.uniform(0, 6.3)
            points = []
            y = 2 * self.scale
            while y < height - 2 * self.scale:
                points.append((middle + wave * math.sin(y / (70 * self.scale) + phase), y))
                y += 6 * self.scale
            self._samples = resample(points, 6 * self.scale)
        amplitude = self.drawable.amplitude(1.0 * self.scale)
        coords = stroke_points(
            self._samples, self.drawable.jitter, amplitude, self.drawable.frame(), self.drawable.reveal
        )
        self.coords(self._line, *coords)
        self.itemconfigure(self._line, fill=self.color, width=self.thickness * self.scale)


class LogoMark(tk.Canvas):
    """The ThinkFirst lettering with its cyan underline drawn live, so the underline can move"""

    def __init__(self, master, height: float = 56) -> None:
        scale = scaling(master)
        self.scale = scale
        crop_w = LOGO_CROP[2] - LOGO_CROP[0]
        crop_h = LOGO_CROP[3] - LOGO_CROP[1]
        self.k = height * scale / crop_h
        width_px = round(crop_w * self.k)
        height_px = round(crop_h * self.k)
        super().__init__(master, width=width_px, height=height_px, bg=background_of(master),
                         highlightthickness=0, bd=0)
        with Image.open(config.ASSETS_DIR / config.LOGO_FILE) as opened:
            image = opened.crop(LOGO_CROP)
        self._photo = ImageTk.PhotoImage(image.resize((width_px, height_px), Image.LANCZOS),
                                         master=self)
        self._line = self.create_line(0, 0, 1, 1, smooth=True, capstyle="round", joinstyle="round")
        self.create_image(0, 0, image=self._photo, anchor="nw")
        points = [((x - LOGO_CROP[0]) * self.k, (y - LOGO_CROP[1]) * self.k) for x, y in LOGO_UNDERLINE]
        self._samples = resample(points, 5 * scale)
        self._flat = [((x - LOGO_CROP[0]) * self.k, (y - LOGO_CROP[1]) * self.k) for x, y in
                      ((LOGO_UNDERLINE[0][0], 172), (LOGO_UNDERLINE[-1][0], 172))]
        self.drawable = _CanvasDrawable(self, self._redraw)
        self.drawable.safe_redraw()

    def draw_on(self, delay_ms: float = 0) -> None:
        self.drawable.draw_on(delay_ms)

    def _redraw(self) -> None:
        samples = self._samples if settings.current.squiggles else resample(self._flat, 5 * self.scale)
        amplitude = self.drawable.amplitude(0.8 * self.scale)
        coords = stroke_points(
            samples, self.drawable.jitter, amplitude, self.drawable.frame(), self.drawable.reveal
        )
        self.coords(self._line, *coords)
        self.itemconfigure(self._line, fill=config.COLOR_ACCENT, width=LOGO_LINE_WIDTH * self.k)


class RichText(tk.Canvas):
    """Wrapped text where each run has its own colour: 'I'm a ' white, 'student' cyan"""

    def __init__(
        self,
        master,
        runs: Sequence[tuple[str, str]] = (),
        font: tuple = config.FONT_BODY,
        width: float = 400,
        align: str = "left",
    ) -> None:
        self.scale = scaling(master)
        self.font_spec = font
        self.max_width = width
        self.align = align
        self.runs: list[tuple[str, str]] = list(runs)
        super().__init__(master, width=width * self.scale, height=10, bg=background_of(master),
                         highlightthickness=0, bd=0)
        self._layout()

    def cget(self, key):
        if key == "text":
            return "".join(text for text, _color in self.runs)
        return super().cget(key)

    def set_runs(self, runs: Sequence[tuple[str, str]]) -> None:
        self.runs = list(runs)
        self._layout()

    def set_width(self, width: float) -> None:
        if abs(width - self.max_width) > 1:
            self.max_width = width
            self._layout()

    def set_color(self, index: int, color: str) -> None:
        text, _old = self.runs[index]
        self.runs[index] = (text, color)
        self._layout()

    def _layout(self) -> None:
        self.delete("all")
        font = font_for(self, self.font_spec)
        limit = self.max_width * self.scale
        lines: list[list[tuple[str, str, float]]] = [[]]
        x = 0.0
        for text, color in self.runs:
            for token in re.findall(r"\S+\s*|\s+", text):
                word_width = font.measure(token.rstrip())
                if x > 0 and x + word_width > limit and token.strip():
                    lines.append([])
                    x = 0.0
                lines[-1].append((token, color, x))
                x += font.measure(token)
        line_height = font.metrics("linespace")
        for row, line in enumerate(lines):
            line_width = font.measure("".join(t for t, _c, _x in line).rstrip())
            shift = (limit - line_width) / 2 if self.align == "center" else 0
            for token, color, x in line:
                self.create_text(shift + x, row * line_height, text=token, fill=color,
                                 font=font, anchor="nw")
        self.configure(width=limit, height=max(1, len(lines)) * line_height + 2)


class SketchHeading(ctk.CTkFrame):
    """A handwritten title with a squiggle underneath that draws itself on"""

    def __init__(
        self,
        master,
        text: str = "",
        font: tuple = config.FONT_TITLE,
        underline: str = config.COLOR_ACCENT,
        thickness: float = 4,
        align: str = "w",
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.font_spec = font
        self.align = align
        self.label = ctk.CTkLabel(self, text=text, font=font, text_color=config.COLOR_TEXT,
                                  height=1)
        self.label.pack(anchor=align)
        self.underline = Squiggle(self, width=10, color=underline, thickness=thickness,
                                  wave=2.6 if font[1] >= 30 else 2.0)
        self.underline.pack(anchor=align, pady=(0, 2))
        self._fit()

    def _fit(self) -> None:
        text = self.label.cget("text")
        font = font_for(self, self.font_spec)
        width = font.measure(text) / scaling(self) + 18
        self.underline.set_width(max(40.0, width))

    def configure(self, require_redraw=False, **kwargs):
        text = kwargs.pop("text", None)
        if text is not None:
            self.label.configure(text=text)
            self._fit()
        if kwargs or require_redraw:
            super().configure(require_redraw=require_redraw, **kwargs)

    config = configure

    def cget(self, attribute_name: str):
        if attribute_name == "text":
            return self.label.cget("text")
        return super().cget(attribute_name)

    def draw_on(self) -> None:
        self.underline.draw_on()


class TabBar(tk.Canvas):
    """Handwritten tabs. The picked one grows big and cyan with a white squiggle under it, and
    switching springs the sizes, colours and underline across to the new tab"""

    BIG = 50
    SMALL = 19
    GAP = 34
    SWITCH_MS = 620

    def __init__(self, master, tabs: Sequence[str], on_change: Callable[[int], None]) -> None:
        self.scale = scaling(master)
        self.tabs = list(tabs)
        self.on_change = on_change
        self.selected = 0
        self.progress = [1.0 if i == 0 else 0.0 for i in range(len(self.tabs))]
        self.hover_index: int | None = None
        super().__init__(master, height=10, width=10, bg=background_of(master),
                         highlightthickness=0, bd=0, cursor="hand2")
        self.seed = random.randrange(1 << 30)
        self._texts = [self.create_text(0, 0, text=t, anchor="sw") for t in self.tabs]
        self._line = self.create_line(0, 0, 1, 1, smooth=True, capstyle="round", joinstyle="round")
        self._ranges: list[tuple[float, float]] = []
        big = font_for(self, (config.FONT_HANDWRITTEN, self.BIG))
        small = font_for(self, (config.FONT_HANDWRITTEN, self.SMALL))
        self.baseline = big.metrics("ascent") + 4 * self.scale
        height = self.baseline + big.metrics("descent") + 16 * self.scale
        widest = max(
            sum(
                (big if i == chosen else small).measure(t) for i, t in enumerate(self.tabs)
            )
            for chosen in range(len(self.tabs))
        )
        width = widest + self.GAP * self.scale * (len(self.tabs) - 1) + 24 * self.scale
        self.configure(width=width, height=height)
        self.drawable = _CanvasDrawable(self, self._redraw, amplitude=0.8)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._set_hover(None))
        self._redraw()

    def select(self, index: int, notify: bool = True) -> None:
        if index == self.selected:
            return
        self.selected = index
        starts = list(self.progress)

        def step(t: float) -> None:
            for i, start in enumerate(starts):
                target = 1.0 if i == index else 0.0
                self.progress[i] = start + (target - start) * t
            self.drawable.safe_redraw()

        self.drawable.animator.tween(self.SWITCH_MS, step, spring, key=(id(self), "tabs"))
        if notify:
            self.on_change(index)

    def _hit(self, x: float) -> int | None:
        for i, (left, right) in enumerate(self._ranges):
            if left - self.GAP * self.scale / 2 <= x <= right + self.GAP * self.scale / 2:
                return i
        return None

    def _on_click(self, event) -> None:
        index = self._hit(event.x)
        if index is not None:
            self.select(index)

    def _on_motion(self, event) -> None:
        self._set_hover(self._hit(event.x))

    def _set_hover(self, index: int | None) -> None:
        if index != self.hover_index:
            self.hover_index = index
            self.drawable.safe_redraw()

    def _redraw(self) -> None:
        x = 8 * self.scale
        self._ranges = []
        for i, (item, text) in enumerate(zip(self._texts, self.tabs)):
            p = self.progress[i]
            size = max(self.SMALL * 0.85, self.SMALL + (self.BIG - self.SMALL) * p)
            font = font_for(self, (config.FONT_HANDWRITTEN, size))
            base = config.COLOR_ACCENT_SOFT if i == self.hover_index and i != self.selected else config.COLOR_TEXT
            color = mix(base, config.COLOR_ACCENT, p)
            self.itemconfigure(item, font=font, fill=color)
            self.coords(item, x, self.baseline)
            width = font.measure(text)
            self._ranges.append((x, x + width))
            x += width + self.GAP * self.scale
        total = sum(max(0.0, p) for p in self.progress) or 1.0
        left = sum(max(0.0, p) * r[0] for p, r in zip(self.progress, self._ranges)) / total
        right = sum(max(0.0, p) * r[1] for p, r in zip(self.progress, self._ranges)) / total
        width = right - left + 8 * self.scale
        wave = 2.6 if settings.current.squiggles else 0
        points = wave_points(width, 12 * self.scale, wave, self.seed, True, self.scale)
        samples = resample([(left - 4 * self.scale + px, self.baseline + 2 * self.scale + py)
                            for px, py in points], 5 * self.scale)
        amplitude = self.drawable.amplitude(0.8 * self.scale)
        coords = stroke_points(samples, self.drawable.jitter, amplitude, self.drawable.frame(),
                               self.drawable.reveal)
        self.coords(self._line, *coords)
        self.itemconfigure(self._line, fill=config.COLOR_LINE, width=4 * self.scale)


def hop(widget, base_y: float, height: float = 9) -> None:
    """Bounce a place()d CTk widget up and back to base_y, for hovering the role cards"""

    def step(t: float) -> None:
        widget.place(y=base_y - height * wobble(t, damping=4.5, frequency=1.4))

    Animator.of(widget).tween(700, step, lambda t: t, key=(id(widget), "hop"))
