# Hand-drawn line widgets

import bisect
import math
import random
import re
import time
import tkinter as tk
import tkinter.font as tkfont
import weakref
from collections import OrderedDict
from collections.abc import Callable, Sequence
from contextlib import contextmanager

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from app import config, settings
from app.widgets import unseen
from app.widgets.still import Morph, Still, mix_colors as mix, paused

BOIL_MS = 280
# Warning, idle boil repaints every line, stalls 50 to 200 ms
IDLE_BOIL = False
BOIL_DRIFT = 0.45
FRAME_MS = 16
BOIL_FRAMES = 3
DRAW_ON_MS = 300
DRAW_NOW_MS = 250  # Longest wait for outlines
SWAP_CAP_MS = 1200  # Longest hold of old frame
FADE_MS = 150
MORPH_MS = 320
KICK_MS = 420
HOVER_MS = 150
HOVER_GROW = 0.4  # Hover line thickening
HOVER_POLL_MS = 90
PRESS_GROW = 0.5  # Click line thickening
KICK_GAIN = 1.0
STROKE_SPREAD = 0.8  # Extra wobble per stroke
SUPERSAMPLE = 4  # Smooth-line supersample factor
RENDER_BUDGET_MS = 10
FRAME_BUDGET_MS = 12  # Moving-stroke SVG budget per tick
RENDER_TILE = 120
CURVED_JOINTS_UP_TO = 150  # Curved-joint point limit

LOGO_CROP = (40, 12, 562, 196)
# Logo underline trace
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


def ease_out_cubic(t: float) -> float:
    return 1 - (1 - t) ** 3


# Soft start, long settle
def ease_in_out(t: float) -> float:
    return 16 * t ** 5 if t < 0.35 else 1 - (1 - t) ** 3 * (1 - 16 * 0.35 ** 5) / 0.65 ** 3


# Spring ease with overshoot
def spring(t: float, damping: float = 6.5, frequency: float = 1.9) -> float:
    if t >= 1:
        return 1.0
    return 1 - math.exp(-damping * t) * math.cos(2 * math.pi * frequency * t)


def wobble(t: float, damping: float = 5.5, frequency: float = 3.0) -> float:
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
    current = widget
    while current is not None:
        if isinstance(current, (ctk.CTkBaseClass, ctk.CTk, ctk.CTkToplevel, ctk.CTkScrollableFrame)):
            fg = current.cget("fg_color")
            if fg not in (None, "transparent"):
                return resolve_color(current, fg)
            if isinstance(current, ctk.CTkScrollableFrame):
                # Colour from outer frame
                current = current._parent_frame
                continue
        elif current is not widget:
            try:
                return current.cget("bg")
            except tk.TclError:
                pass
        current = current.master
    return config.COLOR_BG


# Font scaled like CTk
def font_for(widget, spec: tuple, pixels: float | None = None) -> tkfont.Font:
    family = spec[0]
    size = pixels if pixels is not None else spec[1] * scaling(widget)
    slant = "italic" if "italic" in spec[2:] else "roman"
    weight = "bold" if "bold" in spec[2:] else "normal"
    # Reuse named fonts
    root = widget._root()
    cache = root.__dict__.setdefault("_sketch_fonts", {})
    key = (family, round(size), slant, weight)
    found = cache.get(key)
    if found is None:
        # Negative size means pixels
        found = tkfont.Font(root=root, family=family, size=-max(1, round(size)),
                            slant=slant, weight=weight)
        cache[key] = found
    return found


class Jitter:

    def __init__(self, seed: int | None = None) -> None:
        rng = random.Random(seed if seed is not None else random.random())
        # Long swells only
        wavelengths = (rng.uniform(90, 150), rng.uniform(40, 60), rng.uniform(26, 34))
        weights = (0.6, 0.3, 0.1)
        bases = [rng.uniform(0, 2 * math.pi) for _ in wavelengths]
        self.frames = []
        for _ in range(BOIL_FRAMES):
            self.frames.append([
                (weight, wavelength, base + rng.uniform(-BOIL_DRIFT, BOIL_DRIFT))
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


# Shared animation timer
class Animator:

    def __init__(self, root) -> None:
        self.root = root
        self.items: list[weakref.ref] = []  # Weak refs to views
        self.tweens: list[dict] = []
        self.frame = 0
        self.visible: Callable[[object], bool] = lambda widget: True
        self._after: str | None = None
        self._last_boil = 0.0
        self._ticked = 0.0
        self._render_queue: list["Stroke"] = []
        self._frame_deadline: float | None = None
        self._parked: set["Stroke"] = set()  # Waiting to be seen
        self._still: Still | None = None
        self._swaps = 0
        self._fading = False
        self._find_morph: Callable[[], Morph | None] | None = None
        self._resized: dict["SketchBorder", None] | None = None  # Set while a page settles

    # Tick out of SVG time
    def over_budget(self) -> bool:
        return self._frame_deadline is not None and time.monotonic() > self._frame_deadline

    @staticmethod
    def of(widget) -> "Animator":
        root = widget.winfo_toplevel()
        found = getattr(root, "_sketch_animator", None)
        if found is None:
            found = Animator(root)
            root._sketch_animator = found
            # Draw skipped lines when mapped
            # One call per burst, Tcl does the waiting
            pending, unpark = f"::unpark{id(found)}", root.register(found.unpark)
            root.tk.call("bind", root._w, "<Map>",
                         f"+if {{![info exists {pending}]}} "
                         f"{{set {pending} [after idle {{unset {pending}; {unpark}}}]}}")
        return found

    def register(self, item: "Drawable") -> None:
        self.items.append(weakref.ref(item))
        self._wake()

    def queue_render(self, stroke: "Stroke") -> None:
        self._render_queue.append(stroke)
        self._wake()

    @property
    def rendering(self) -> bool:
        return bool(self._render_queue)

    # Hidden strokes retry when shown
    def park(self, stroke: "Stroke") -> None:
        self._parked.add(stroke)

    def unpark(self) -> None:
        if not self._parked:
            return
        parked, self._parked = self._parked, set()
        for stroke in parked:
            if not stroke.queued:
                stroke.queued = True
                self._render_queue.append(stroke)
        if parked:
            self._wake()

    def _render_some(self) -> None:
        deadline = time.monotonic() + RENDER_BUDGET_MS / 1000
        while self._render_queue and time.monotonic() < deadline:
            stroke = self._render_queue.pop(0)
            try:
                stroke.render(self.visible)
            except tk.TclError:  # Canvas already gone
                stroke.queued = False

    def tween(
        self,
        duration_ms: float,
        step: Callable[[float], None],
        easing: Callable[[float], float] = ease_out_expo,
        delay_ms: float = 0,
        done: Callable[[], None] | None = None,
        key: object = None,
    ) -> None:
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

    # Drop a keyed tween
    def cancel(self, key: object) -> None:
        self.tweens = [t for t in self.tweens if t["key"] != key]

    @property
    def busy(self) -> bool:
        return self._still is not None or bool(self.tweens or self._render_queue)

    @property
    def swapping(self) -> bool:
        return self._still is not None

    # Hold old frame until painted, then blend
    def swap(self, change: Callable[[], None],
             morph: Callable[[], Morph | None] | None = None) -> None:
        root = self.root
        if self._fading:
            self._fading = False
            self._find_morph = None
            self._still.hold()
        if self._still is None and root.winfo_viewable():
            self._still = Still(root)
            self._find_morph = None
        if morph is not None:
            self._find_morph = morph
        self._swaps += 1
        try:
            if self._still is None:
                change()
                return
            with paused(getattr(root, "container", None)), self._settling():
                change()
                root.update_idletasks()
            self.unpark()
            deadline = time.monotonic() + DRAW_NOW_MS / 1000
            while self._render_queue and time.monotonic() < deadline:
                self._render_some()
        finally:
            if self._still is not None:
                self._await_paint(self._swaps, time.monotonic() + SWAP_CAP_MS / 1000)

    # Layout resizes widgets several times, draw outlines once
    @contextmanager
    def _settling(self):
        if self._resized is not None:
            yield
            return
        self._resized = {}
        try:
            yield
        finally:
            resized, self._resized = self._resized, None
            for border in resized:
                border.safe_redraw()

    # Outline waits for the final size
    def wait_for_size(self, border: "SketchBorder") -> bool:
        if self._resized is None:
            return False
        self._resized[border] = None
        return True

    # Idle twice means painted
    def _await_paint(self, swap: int, deadline: float, quiet: int = 0) -> None:
        def check() -> None:
            if swap != self._swaps or self._still is None:
                return
            calm = 0 if self._render_queue else quiet + 1
            if not self._still.fits():
                self._let_go()
            elif calm > 1 or time.monotonic() > deadline:
                self._blend(swap)
            else:
                self._still.paint_below()
                self._await_paint(swap, deadline, calm)

        self.root.after(FRAME_MS, lambda: self.root.after_idle(check))

    def _let_go(self) -> None:
        self._still.drop()
        self._still = None
        self._fading = False
        self._find_morph = None

    # Old frame turns into the new page
    def _blend(self, swap: int) -> None:
        still = self._still
        morph = self._find_morph() if self._find_morph else None
        if not settings.current.animations or not still.begin(morph):
            self._let_go()
            return
        self._fading = True
        length = (MORPH_MS if morph else FADE_MS) / 1000
        started = time.monotonic()

        def step() -> None:
            if swap != self._swaps or self._still is not still:
                return
            progress = (time.monotonic() - started) / length
            if progress >= 1 or not still.fits():
                self._let_go()
                return
            still.show(ease_in_out(progress))
            self.root.after(1, step)

        step()

    # Redraw after settings change
    def refresh_all(self) -> None:
        if not settings.current.animations:
            finished, self.tweens = self.tweens, []
            for tween in finished:
                try:
                    tween["step"](tween["easing"](1.0))
                    if tween["done"]:
                        tween["done"]()
                except tk.TclError:
                    pass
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
        return (IDLE_BOIL and settings.current.animations and settings.current.squiggles
                and bool(self.items))

    def _wake(self, soon: bool = False) -> None:
        if self._after is not None and not soon:
            return
        if self._after is not None:
            try:
                self.root.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        if self.tweens or self._render_queue:
            # Count work toward the frame
            delay = max(1, FRAME_MS - round(1000 * (time.monotonic() - self._ticked)))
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
        now = self._ticked = time.monotonic()
        self._frame_deadline = now + FRAME_BUDGET_MS / 1000
        try:
            self._run_tick(now)
        finally:
            self._frame_deadline = None
        self._render_some()
        self._wake()

    def _run_tick(self, now: float) -> None:
        for tween in list(self.tweens):
            if now < tween["start"]:
                continue
            progress = min(1.0, (now - tween["start"]) / max(tween["duration"], 1e-6))
            try:
                tween["step"](tween["easing"](progress))
            except tk.TclError:  # Widget died mid-tween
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


# Sketchy line state
class Drawable:

    boils = True

    def __init__(self, widget) -> None:
        self.widget = widget
        self.reveal = 1.0
        self.kick_amount = 0.0
        self.hover_amount = 0.0
        self.press_amount = 0.0
        self._last_kick = 0.0
        self.animator = Animator.of(widget)
        self.animator.register(self)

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

    # Short wobble kick
    def kick(self, strength: float = 1.0) -> None:
        now = time.monotonic()
        # One wobble per burst
        if not settings.current.animations or now - self._last_kick < 0.25:
            return
        self._last_kick = now

        def step(progress: float) -> None:
            self.kick_amount = strength * wobble(progress)
            self.safe_redraw()

        self.animator.tween(KICK_MS, step, lambda t: t, key=(id(self), "kick"))

    # Settled and still
    def settled(self) -> bool:
        return (self.reveal >= 1.0 and self.kick_amount == 0.0
                and self.hover_amount in (0.0, 1.0) and self.press_amount == 0.0)

    def blend_hover(self, target: float) -> None:
        start = self.hover_amount

        def step(progress: float) -> None:
            self.hover_amount = start + (target - start) * progress
            self.safe_redraw()

        self.animator.tween(HOVER_MS, step, ease_out_expo, key=(id(self), "hover"))

    def press(self) -> None:
        def step(progress: float) -> None:
            self.press_amount = math.sin(math.pi * progress)
            self.safe_redraw()

        self.animator.tween(220, step, lambda t: t, key=(id(self), "press"))

    def amplitude(self, base: float) -> float:
        if not settings.current.squiggles:
            return 0.0
        return base * (1 + KICK_GAIN * self.kick_amount)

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


# Quadratic B-spline points
def bspline(points: list[tuple[float, float]], steps: int = 5) -> list[tuple[float, float]]:
    if len(points) < 3:
        return list(points)
    curve = [points[0]]
    last = len(points) - 2
    for i in range(1, last + 1):
        (ax, ay), (bx, by), (cx, cy) = points[i - 1], points[i], points[i + 1]
        start = (ax, ay) if i == 1 else ((ax + bx) / 2, (ay + by) / 2)
        end = (cx, cy) if i == last else ((bx + cx) / 2, (by + cy) / 2)
        for step in range(1, steps + 1):
            t = step / steps
            u = 1 - t
            curve.append((
                u * u * start[0] + 2 * u * t * bx + t * t * end[0],
                u * u * start[1] + 2 * u * t * by + t * t * end[1],
            ))
    return curve


def render_stroke(coords: Sequence[float], color: str, width: float):
    points = bspline(list(zip(coords[0::2], coords[1::2])))
    curved = len(points) <= CURVED_JOINTS_UP_TO
    pieces, run = [], [points[0]]
    left = right = points[0][0]
    top = bottom = points[0][1]
    for point in points[1:]:
        run.append(point)
        left, right = min(left, point[0]), max(right, point[0])
        top, bottom = min(top, point[1]), max(bottom, point[1])
        if right - left > RENDER_TILE or bottom - top > RENDER_TILE:
            pieces.append(_render_piece(run, color, width, curved))
            run = [point]
            left = right = point[0]
            top = bottom = point[1]
    if len(run) > 1:
        pieces.append(_render_piece(run, color, width, curved))
    return pieces


def _render_piece(points: list[tuple[float, float]], color: str, width: float, curved: bool):
    # Warning, mask not colour avoids fringe
    pad = width / 2 + 2
    xs = [x for x, _y in points]
    ys = [y for _x, y in points]
    x0, y0 = math.floor(min(xs) - pad), math.floor(min(ys) - pad)
    w = max(1, math.ceil(max(xs) + pad) - x0)
    h = max(1, math.ceil(max(ys) + pad) - y0)
    ss = SUPERSAMPLE
    mask = Image.new("L", (w * ss, h * ss), 0)
    draw = ImageDraw.Draw(mask)
    scaled = [((x - x0) * ss, (y - y0) * ss) for x, y in points]
    line_width = max(1, round(width * ss))
    # Curved joints only when short
    draw.line(scaled, fill=255, width=line_width, joint="curve" if curved else None)
    radius = line_width / 2
    for x, y in (scaled[0], scaled[-1]):  # Draw round caps
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)
    image = Image.new("RGBA", (w, h), color)
    image.putalpha(mask.reduce(ss))
    return image, x0, y0


# Same curve as bspline, SVG does the splitting
def _curve_segments(points: list[tuple[float, float]]) -> list[tuple]:
    if len(points) < 3:
        return [(points[0], points[0], points[-1])]
    segments, start = [], points[0]
    last = len(points) - 2
    for i in range(1, last + 1):
        bend, after = points[i], points[i + 1]
        end = after if i == last else ((bend[0] + after[0]) / 2, (bend[1] + after[1]) / 2)
        segments.append((start, bend, end))
        start = end
    return segments


# SVG tile for one run
def _svg_piece(run: list[tuple], box: tuple, color: str, width: float):
    pad = width / 2 + 2
    left, top, right, bottom = box
    x0, y0 = math.floor(left - pad), math.floor(top - pad)
    w = max(1, math.ceil(right + pad) - x0)
    h = max(1, math.ceil(bottom + pad) - y0)
    (sx, sy), _bend, _end = run[0]
    path = f"M{sx - x0:.2f} {sy - y0:.2f}" + "".join([
        f"Q{bx - x0:.2f} {by - y0:.2f} {ex - x0:.2f} {ey - y0:.2f}"
        for _start, (bx, by), (ex, ey) in run])
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">'
           f'<path d="{path}" stroke="{color}" stroke-width="{width:.2f}" fill="none" '
           'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    return svg, x0, y0


def svg_stroke(canvas, coords: Sequence[float], color: str, width: float) -> list:
    pieces, run = [], []
    left = top = math.inf
    right = bottom = -math.inf
    for segment in _curve_segments(list(zip(coords[0::2], coords[1::2]))):
        if not run:
            (left, top) = (right, bottom) = segment[0]
        run.append(segment)
        for x, y in segment[1:]:
            if x < left:
                left = x
            elif x > right:
                right = x
            if y < top:
                top = y
            elif y > bottom:
                bottom = y
        if right - left > RENDER_TILE or bottom - top > RENDER_TILE:
            pieces.append(_svg_piece(run, (left, top, right, bottom), color, width))
            run = []
    if run:
        pieces.append(_svg_piece(run, (left, top, right, bottom), color, width))
    return [(tk.PhotoImage(master=canvas, data=svg, format="svg"), x0, y0)
            for svg, x0, y0 in pieces]


_svg_support: bool | None = None


# Tk 8.7 reads SVG
def svg_supported(widget) -> bool:
    global _svg_support
    if _svg_support is None:
        try:
            tk.PhotoImage(master=widget, format="svg",
                          data='<svg xmlns="http://www.w3.org/2000/svg" width="2" height="2"/>')
            _svg_support = True
        except tk.TclError:
            _svg_support = False
    return _svg_support


# Smooth canvas line, SVG tiles
class Stroke:

    CACHE_SIZE = BOIL_FRAMES + 3

    def __init__(self, canvas: tk.Canvas) -> None:
        self.canvas = canvas
        self.animator = Animator.of(canvas)
        # Hidden anchor for stacking
        self.line = canvas.create_line(
            0, 0, 0, 0, smooth=True, splinesteps=8, capstyle="round", joinstyle="round",
            state="hidden",
        )
        self.images: list[int] = []  # Image items per piece
        self.dy = 0.0
        self.queued = False
        self._wanted: tuple | None = None
        self._wanted_still = False
        self._cache: OrderedDict = OrderedDict()
        # Warning, hold shown PhotoImages
        self._shown: list = []

    def draw(self, coords: Sequence[float], color: str, width: float, still: bool) -> None:
        if len(coords) < 4:
            self._hide_images()
            return
        key = (tuple(round(c, 1) for c in coords), color, round(width, 2))
        self._wanted, self._wanted_still = key, still
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            self._show(cached)
            return
        # Defer frames past budget
        if svg_supported(self.canvas) and self._on_screen() and not (
                not still and self.animator.over_budget()):
            self._show(self._render(key, still))
            return
        # Render later when hidden
        if not svg_supported(self.canvas):
            self.canvas.coords(self.line, *coords)
            self.canvas.move(self.line, 0, self.dy)
            self.canvas.itemconfigure(self.line, fill=color, width=width, state="normal")
            self._hide_images()
        if not self.queued:
            self.queued = True
            self.animator.queue_render(self)

    def _on_screen(self) -> bool:
        try:
            return bool(self.canvas.winfo_ismapped()) and self.animator.visible(self.canvas)
        except tk.TclError:
            return False

    def _render(self, key: tuple, still: bool) -> list:
        coords, color, width = key
        if svg_supported(self.canvas):
            entry = svg_stroke(self.canvas, coords, color, width)
        else:
            entry = [(ImageTk.PhotoImage(image, master=self.canvas), x0, y0)
                     for image, x0, y0 in render_stroke(coords, color, width)]
        if still:
            self._cache[key] = entry
            while len(self._cache) > self.CACHE_SIZE:
                self._cache.popitem(last=False)
        return entry

    def raise_(self) -> None:
        self.canvas.tag_raise(self.line)
        for item in self.images:
            self.canvas.tag_raise(item)

    def render(self, visible: Callable[[object], bool]) -> None:
        self.queued = False
        key = self._wanted
        if key is None or key in self._cache:
            return
        if not (self.canvas.winfo_ismapped() and visible(self.canvas)):
            self.animator.park(self)
            return
        if not svg_supported(self.canvas) and not self._wanted_still:
            return  # Fallback draws still frames only
        self._show(self._render(key, self._wanted_still))

    def _show(self, entry) -> None:
        while len(self.images) < len(entry):
            item = self.canvas.create_image(0, 0, anchor="nw", state="hidden")
            # Order matters, keep stacking
            self.canvas.tag_raise(item, self.line)
            self.images.append(item)
        for item, (photo, x0, y0) in zip(self.images, entry):
            self.canvas.coords(item, x0, y0 + self.dy)
            self.canvas.itemconfigure(item, image=photo, state="normal")
        for item in self.images[len(entry):]:
            self.canvas.itemconfigure(item, image="", state="hidden")
        self._shown = entry
        self.canvas.itemconfigure(self.line, state="hidden")

    def _hide_images(self) -> None:
        for item in self.images:
            self.canvas.itemconfigure(item, state="hidden")

    def shift(self, dy: float) -> None:
        if dy == self.dy:
            return
        for item in (self.line, *self.images):
            self.canvas.move(item, 0, dy - self.dy)
        self.dy = dy


class SketchBorder(Drawable):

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
        if isinstance(widget, (ctk.CTkFrame, ctk.CTkLabel)):
            unseen.keep_canvas(widget)
        self.canvas = widget._canvas
        # Chunky, steadier pencil
        self.line_width = max(2.0, width * 1.35)
        self.base_amplitude = amplitude * 0.7
        self.radius = radius
        self.tail = tail
        self.tail_right = tail_right
        self.color = color
        self.hover_color = hover_color
        self.focus_color = focus_color
        self.hovered = False
        self.focused = False
        self.jitters = [Jitter() for _ in range(strokes)]
        self.strokes: list[Stroke] = []
        self._size = (0, 0)
        self._samples: list = []
        super().__init__(widget)
        widget._sketch = self

        self.canvas.bind("<Configure>", lambda _e: self._resized(), add="+")
        if hover:
            widget.bind("<Enter>", lambda _e: self._set_hover(True), add=True)
            widget.bind("<Leave>", lambda _e: self._check_pointer(), add=True)
            widget.bind("<Button-1>", lambda _e: self._pressed(), add=True)
        if focus_widget is not None:
            focus_widget.bind("<FocusIn>", lambda _e: self._set_focus(True), add="+")
            focus_widget.bind("<FocusOut>", lambda _e: self._set_focus(False), add="+")

        # Wrap configure for border colour
        original_configure = widget.configure

        def configure(require_redraw=False, **kwargs):
            original_configure(require_redraw=require_redraw, **kwargs)
            if {"border_color", "state", "fg_color", "corner_radius"} & kwargs.keys():
                self._samples = []
                self.safe_redraw()

        widget.configure = configure
        self.safe_redraw()
        # Refit face inside outline
        face = getattr(widget, "_face", None)
        if face is not None:
            face.redraw()

    def _resized(self) -> None:
        self._samples = []
        if not self.animator.wait_for_size(self):
            self.safe_redraw()

    def _set_hover(self, hovered: bool) -> None:
        if hovered == self.hovered:
            return
        self.hovered = hovered
        self.blend_hover(1.0 if hovered else 0.0)
        if hovered:
            self.kick(0.45)
            # Order matters, poll after blend starts
            self._poll_pointer()

    def _pressed(self) -> None:
        self.kick(1.0)
        self.press()

    # Pointer still over widget
    def _pointer_inside(self) -> bool:
        try:
            widget = self.widget
            x, y = widget.winfo_pointerxy()
            left, top = widget.winfo_rootx(), widget.winfo_rooty()
            return (widget.winfo_ismapped() and left <= x < left + widget.winfo_width()
                    and top <= y < top + widget.winfo_height())
        except tk.TclError:
            return False

    # Leave fires over children too
    def _check_pointer(self) -> None:
        if not self._pointer_inside():
            self._set_hover(False)

    def _poll_pointer(self) -> None:
        if not self.hovered:
            return
        if not self._pointer_inside():
            self._set_hover(False)
            return
        try:
            self.widget.after(HOVER_POLL_MS, self._poll_pointer)
        except tk.TclError:
            pass

    def _set_focus(self, focused: bool) -> None:
        if focused and not self.focused:
            self.kick(0.3)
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
        if color == "transparent":
            color = background_of(widget)
        elif not color.startswith("#"):  # Unset, CTk's named grey
            color = config.COLOR_BORDER
        is_error = color == config.COLOR_ERROR
        if self.focused and self.focus_color and not is_error:
            color = self.focus_color
        elif self.hover_amount > 0 and self.hover_color and not is_error:
            color = mix(color, self.hover_color, self.hover_amount)
        if getattr(widget, "_state", "normal") == tk.DISABLED:
            color = mix(color, background_of(widget), 0.55)
        return color

    # Room for peak wobble
    def inset(self, scale: float) -> float:
        peak = self.base_amplitude * scale * (1 + KICK_GAIN)
        reach = peak * (1 + STROKE_SPREAD * (len(self.jitters) - 1))
        return self.line_width * scale / 2 + reach + 1

    def shift(self, dy: float) -> None:
        for stroke in self.strokes:
            stroke.shift(dy)

    def _outline(self, width: int, height: int, scale: float):
        inset = self.inset(scale)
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
        self.canvas.itemconfigure("border_parts", state="hidden")  # Hide CTk border
        color = self.current_color()
        amplitude = self.amplitude(self.base_amplitude * scale)
        while len(self.strokes) < len(self.jitters):
            self.strokes.append(Stroke(self.canvas))
        still = self.settled()
        for index, (stroke, jitter) in enumerate(zip(self.strokes, self.jitters)):
            frame = (self.frame() + index) % BOIL_FRAMES
            shift = amplitude * STROKE_SPREAD * index
            coords = stroke_points(self._samples, jitter, amplitude + shift, frame, self.reveal)
            grow = 1 + HOVER_GROW * self.hover_amount + PRESS_GROW * self.press_amount
            width = self.line_width * scale * grow * (1 if index == 0 else 0.8)
            stroke.draw(coords, color, width, still)
            stroke.raise_()  # Keep above CTk drawing


class SketchToggle(Drawable):

    def __init__(self, widget, kind: str = "check", color: str = config.COLOR_ACCENT) -> None:
        self.kind = kind
        self.canvas = widget._canvas
        self.color = color
        self.hovered = False
        self.mark_reveal = 1.0 if getattr(widget, "_check_state", False) else 0.0
        self._was_on = bool(getattr(widget, "_check_state", False))
        self.box = Stroke(self.canvas)
        self.mark = Stroke(self.canvas)
        self.jitter = Jitter()
        self.mark_jitter = Jitter()
        self._samples: tuple = ()
        super().__init__(widget)
        self._hide_ctk()
        widget._sketch_toggle = self

        # Redraw after every CTk redraw
        original_draw = widget._draw

        def draw(*args, **kwargs):
            original_draw(*args, **kwargs)
            self._state_changed()
            self.safe_redraw()

        widget._draw = draw
        for target in (self.canvas, getattr(widget, "_text_label", None)):
            if target is not None:
                target.bind("<Enter>", lambda _e: self._hover(True), add="+")
                target.bind("<Leave>", lambda _e: self._hover(False), add="+")
        self.canvas.bind("<Configure>", lambda _e: self._resized(), add="+")
        self.safe_redraw()

    # CTk shapes in background colour
    def _hide_ctk(self) -> None:
        widget = self.widget
        back = background_of(widget.master)  # Own fg_color is the accent
        options = {"fg_color": back, "hover_color": back, "border_color": back}
        if self.kind == "check":
            options["checkmark_color"] = back
        widget.configure(**options)

    def _resized(self) -> None:
        self._samples = ()
        self.safe_redraw()

    def _hover(self, on: bool) -> None:
        if on and not self.hovered:
            self.kick(0.5)
        self.hovered = on
        self.blend_hover(1.0 if on else 0.0)

    def _state_changed(self) -> None:
        on = bool(getattr(self.widget, "_check_state", False))
        if on == self._was_on:
            return
        self._was_on = on
        if not on:
            self.mark_reveal = 0.0
            return
        self.kick(0.8)
        if not settings.current.animations:
            self.mark_reveal = 1.0
            return

        def step(t: float) -> None:
            self.mark_reveal = t
            self.safe_redraw()

        self.animator.tween(220, step, ease_out_cubic, key=(id(self), "mark"))

    def settled(self) -> bool:
        return super().settled() and self.mark_reveal in (0.0, 1.0)

    def _shapes(self, width: float, height: float, scale: float):
        size = min(width, height)
        x0, y0 = (width - size) / 2, (height - size) / 2
        inset = 2.2 * scale
        if self.kind == "radio":
            r = size / 2 - inset
            cx, cy = x0 + size / 2, y0 + size / 2
            box = [(cx + r * math.cos(a / 24 * math.tau), cy + r * math.sin(a / 24 * math.tau))
                   for a in range(25)]
            # Fill dots with thick loop
            dot = r * 0.42
            loop = dot * 0.4
            mark = [(cx + loop * math.cos(a / 12 * math.tau), cy + loop * math.sin(a / 12 * math.tau))
                    for a in range(13)]
            return (resample(box, 3 * scale, extra=4 * scale), resample(mark, 0.8 * scale),
                    dot * 1.25)
        radius = min(6 * scale, size / 3)
        box = rounded_outline(x0 + inset, y0 + inset, x0 + size - inset, y0 + size - inset,
                              radius, 0, False)
        unit = (size - 2 * inset) / 20
        mark = [(x0 + inset + px * unit, y0 + inset + py * unit) for px, py in ICONS["check"][0]]
        return resample(box, 3 * scale, extra=4 * scale), resample(mark, 1.5 * scale), 2.6 * scale

    def redraw(self) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 6 or height < 6:
            return
        scale = scaling(self.widget)
        if not self._samples:
            self._samples = self._shapes(width, height, scale)
        box_samples, mark_samples, mark_width = self._samples
        on = bool(getattr(self.widget, "_check_state", False))
        disabled = getattr(self.widget, "_state", "normal") == tk.DISABLED
        base = self.color if on else config.COLOR_BORDER
        color = mix(base, config.COLOR_ACCENT_SOFT if on else config.COLOR_PURPLE, self.hover_amount)
        if disabled:
            color = mix(color, background_of(self.widget.master), 0.55)
        amplitude = self.amplitude(0.6 * scale)
        still = self.settled()
        frame = self.frame()
        box = stroke_points(box_samples, self.jitter, amplitude, frame, self.reveal)
        self.box.draw(box, color, (2.0 + 0.6 * self.hover_amount) * scale, still)
        self.box.raise_()
        if on and self.mark_reveal > 0:
            reveal = min(self.reveal, self.mark_reveal)
            mark = stroke_points(mark_samples, self.mark_jitter, amplitude * 0.6, frame, reveal)
            self.mark.draw(mark, self.color, mark_width, still)
            self.mark.raise_()
        else:
            self.mark.draw([], self.color, 0, still)


def sketch_toggle(widget, kind: str = "check") -> "SketchToggle":
    return SketchToggle(widget, kind)


class SketchScrollbar(Drawable):

    def __init__(self, bar) -> None:
        self.bar = bar
        self.canvas = bar._canvas
        self.thumb = Stroke(self.canvas)
        self.jitter = Jitter()
        self.hovered = False
        self.dragging = False
        super().__init__(bar)
        bar._sketch_scrollbar = self

        self._pending: str | None = None
        # Redraw once per idle
        original_draw = bar._draw

        def draw(*args, **kwargs):
            original_draw(*args, **kwargs)
            self._hide_ctk()
            if self._pending is None:
                self._pending = self.canvas.after_idle(self._flush)

        bar._draw = draw
        self.canvas.bind("<Enter>", lambda _e: self._hover(True), add="+")
        self.canvas.bind("<Leave>", lambda _e: self._hover(False), add="+")
        self.canvas.bind("<ButtonPress-1>", lambda _e: self._drag(True), add="+")
        self.canvas.bind("<ButtonRelease-1>", lambda _e: self._drag(False), add="+")
        self.canvas.bind("<Configure>", lambda _e: self.safe_redraw(), add="+")
        # Thumb images still grab
        self.canvas.tag_bind("sketch_thumb", "<Button-1>", bar._clicked_scrollbar)
        self._hide_ctk()
        self.safe_redraw()

    def _flush(self) -> None:
        self._pending = None
        self.safe_redraw()

    # CTk thumb in track colour
    def _hide_ctk(self) -> None:
        track = self.canvas.cget("bg")
        if self.bar._button_color != track or self.bar._button_hover_color != track:
            self.bar._button_color = self.bar._button_hover_color = track
            self.canvas.itemconfig("scrollbar_parts", fill=track, outline=track)

    def _hover(self, on: bool) -> None:
        if on and not self.hovered:
            self.kick(0.4)
        self.hovered = on
        if not self.dragging:
            self.blend_hover(1.0 if on else 0.0)

    def _drag(self, on: bool) -> None:
        self.dragging = on
        if on:
            self.press()
        elif not self.hovered:
            self.blend_hover(0.0)

    def redraw(self) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 4 or height < 4:
            return
        bar = self.bar
        scale = scaling(bar)
        vertical = bar._orientation == "vertical"
        length, across = (height, width) if vertical else (width, height)
        spacing = bar._apply_widget_scaling(bar._border_spacing)
        start, end = bar._get_scrollbar_values_for_minimum_pixel_size()
        thick = max(3.0, (across - 2 * spacing) * 0.5) * (1 + 0.35 * self.hover_amount
                                                           + 0.2 * self.press_amount)
        cap = thick / 2 + 1
        first = spacing + start * (length - 2 * spacing) + cap
        last = spacing + end * (length - 2 * spacing) - cap
        if last - first < 1 or (start <= 0 and end >= 1):
            self.thumb.draw([], config.COLOR_SCROLLBAR, 0, True)
            return
        middle = across / 2
        line = [(middle, first), (middle, last)] if vertical else [(first, middle), (last, middle)]
        samples = resample(line, 3 * scale)
        points = stroke_points(samples, self.jitter, self.amplitude(0.5 * scale), self.frame(),
                               self.reveal)
        idle = mix(config.COLOR_SCROLLBAR, self.canvas.cget("bg"), 0.3)
        color = mix(idle, config.COLOR_ACCENT, self.hover_amount)
        self.thumb.draw(points, color, thick, self.settled())
        self.thumb.raise_()
        for item in self.thumb.images:
            self.canvas.addtag_withtag("sketch_thumb", item)


# Redraw after CTk draw
def _after_ctk_draw(widget, callback) -> None:
    original_draw = widget._draw

    def draw(*args, **kwargs):
        original_draw(*args, **kwargs)
        callback()

    widget._draw = draw


class SketchChevron(Drawable):

    def __init__(self, menu) -> None:
        self.menu = menu
        self.canvas = menu._canvas
        self.line = Stroke(self.canvas)
        self.jitter = Jitter()
        self.hovered = False
        super().__init__(menu)
        _after_ctk_draw(menu, self._after_draw)
        for target in (self.canvas, getattr(menu, "_text_label", None)):
            if target is not None:
                target.bind("<Enter>", lambda _e: self._hover(True), add="+")
                target.bind("<Leave>", lambda _e: self._hover(False), add="+")
        self.canvas.bind("<Configure>", lambda _e: self.safe_redraw(), add="+")
        self._after_draw()

    def _after_draw(self) -> None:
        self.canvas.itemconfigure("dropdown_arrow", state="hidden")
        self.safe_redraw()

    def _hover(self, on: bool) -> None:
        if on and not self.hovered:
            self.kick(0.5)
        self.hovered = on
        self.blend_hover(1.0 if on else 0.0)

    def redraw(self) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 10 or height < 10:
            return
        scale = scaling(self.menu)
        size = height * 0.3
        cx, cy = width - height / 2, height / 2 + size * 0.1
        shape = [(cx - size / 2, cy - size / 4), (cx, cy + size / 4), (cx + size / 2, cy - size / 4)]
        points = stroke_points(resample(shape, 1.5 * scale), self.jitter,
                               self.amplitude(0.4 * scale), self.frame(), self.reveal)
        color = mix(config.COLOR_TEXT_MUTED, config.COLOR_ACCENT, self.hover_amount)
        self.line.draw(points, color, 2.2 * scale, self.settled())
        self.line.raise_()


class SketchSlider(Drawable):

    def __init__(self, slider, color: str = config.COLOR_ACCENT) -> None:
        self.slider = slider
        self.canvas = slider._canvas
        self.color = color
        self.track = Stroke(self.canvas)
        self.fill = Stroke(self.canvas)
        self.knob = Stroke(self.canvas)
        self.jitters = (Jitter(), Jitter(), Jitter())
        self.hovered = False
        super().__init__(slider)
        back = background_of(slider.master)
        slider.configure(fg_color=back, progress_color=back, button_color=back,
                         button_hover_color=back)
        _after_ctk_draw(slider, self.safe_redraw)
        self.canvas.bind("<Enter>", lambda _e: self._hover(True), add="+")
        self.canvas.bind("<Leave>", lambda _e: self._hover(False), add="+")
        self.canvas.bind("<Configure>", lambda _e: self.safe_redraw(), add="+")
        self.safe_redraw()

    def _hover(self, on: bool) -> None:
        if on and not self.hovered:
            self.kick(0.5)
        self.hovered = on
        self.blend_hover(1.0 if on else 0.0)

    def redraw(self) -> None:
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width < 10 or height < 6:
            return
        scale = scaling(self.slider)
        radius = height * 0.32
        left, right, cy = radius + 2, width - radius - 2, height / 2
        x = left + self.slider._value * (right - left)
        amplitude = self.amplitude(0.5 * scale)
        frame, still = self.frame(), self.settled()

        # Track then filled part
        if right - x - radius > 2:
            track = stroke_points(resample([(x + radius, cy), (right, cy)], 3 * scale),
                                  self.jitters[0], amplitude, frame, self.reveal)
            self.track.draw(track, config.COLOR_BORDER, 2.0 * scale, still)
        else:
            self.track.draw([], config.COLOR_BORDER, 0, still)
        if x - radius - left > 2:
            done = stroke_points(resample([(left, cy), (x - radius, cy)], 3 * scale),
                                 self.jitters[1], amplitude, frame, self.reveal)
            self.fill.draw(done, self.color, 3.2 * scale, still)
        else:
            self.fill.draw([], self.color, 0, still)

        # Knob ring
        ring = [(x + radius * math.cos(a / 20 * math.tau), cy + radius * math.sin(a / 20 * math.tau))
                for a in range(21)]
        knob = stroke_points(resample(ring, 2 * scale), self.jitters[2], amplitude, frame,
                             self.reveal)
        color = mix(self.color, config.COLOR_ACCENT_SOFT, self.hover_amount)
        self.knob.draw(knob, color, (2.4 + 0.8 * self.hover_amount) * scale, still)
        for stroke in (self.track, self.fill, self.knob):
            stroke.raise_()


def sketch_chevron(menu) -> SketchChevron:
    return SketchChevron(menu)


def sketch_slider(slider, color: str = config.COLOR_ACCENT) -> SketchSlider:
    return SketchSlider(slider, color)


def sketch_scrollbar(bar) -> "SketchScrollbar":
    return SketchScrollbar(bar)


def install_sketch_scrollbars() -> None:
    unseen.install()
    # Warning, keep first init across reloads
    if not hasattr(ctk.CTkScrollbar, "_plain_init"):
        ctk.CTkScrollbar._plain_init = ctk.CTkScrollbar.__init__
    original_init = ctk.CTkScrollbar._plain_init

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        sketch_scrollbar(self)

    ctk.CTkScrollbar.__init__ = init

    for widget_class in (ctk.CTkScrollbar, ctk.CTkOptionMenu):
        _quiet_draw(widget_class)


# Warning, these CTk draws flush all app layout, even in init
def _quiet_draw(widget_class) -> None:
    if not hasattr(widget_class, "_plain_draw"):
        widget_class._plain_draw = widget_class._draw
    plain_draw = widget_class._plain_draw

    def draw(self, no_color_updates=False):
        if "update_idletasks" not in self._canvas.__dict__:
            self._canvas.update_idletasks = lambda: None
        plain_draw(self, no_color_updates)

    widget_class._draw = draw


def sketch(widget, **options) -> SketchBorder:
    if isinstance(widget, (ctk.CTkFrame, ctk.CTkLabel)) and not hasattr(widget, "_face"):
        CardFace(widget, lip=0)
    return SketchBorder(widget, **options)


# Pressable and lipped faces

LIP_PX = 4  # Darker bottom edge
PRESS_MS = 70
SPRING_MS = 260


def _rounded(x0: float, y0: float, x1: float, y1: float, r: float, steps: int = 6) -> list:
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    points = []
    for cx, cy, start in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90),
                          (x0 + r, y0 + r, 180)):
        for i in range(steps + 1):
            angle = math.radians(start + 90 * i / steps)
            points += [cx + r * math.cos(angle), cy + r * math.sin(angle)]
    return points


# Face and lip under content
class _Face:
    def __init__(self, widget, lip: float = LIP_PX) -> None:
        self.widget = widget
        if isinstance(widget, (ctk.CTkFrame, ctk.CTkLabel)):
            unseen.keep_canvas(widget)
        self.canvas = widget._canvas
        self.lip = lip
        widget._face = self
        self._drawn: tuple | None = None
        # Face covers CTk fill
        self.canvas.delete("inner_parts", "border_parts")
        self.offset = 0.0  # 0 resting, 1 pressed flat
        self.hovered = False
        _after_ctk_draw(widget, self.redraw)
        # CTk skips same-size draws
        self.canvas.bind("<Configure>", lambda _e: self.redraw(), add="+")

    def colors(self) -> tuple[str, str] | None:
        raise NotImplementedError

    def redraw(self) -> None:
        c = self.canvas
        try:
            w, h = c.winfo_width(), c.winfo_height()
        except tk.TclError:
            return
        if w < 6 or h < 6:
            return
        colors = self.colors()
        if colors is None:
            c.delete("lip_shape", "face_shape")
            self._drawn = None
            return
        face, lip_color = colors
        widget = self.widget
        scale = widget._apply_widget_scaling(1)
        lip = self.lip * scale
        r = widget._corner_radius * scale
        off = self.offset * max(0, lip - 1)
        bg = widget._apply_appearance_mode(widget._bg_color)
        # Outline covers the polygon's stair steps
        border = getattr(widget, "_sketch", None)
        edge = border.inset(scale) if border is not None else 0
        bottom = h - max(edge, lip)
        r = max(0, r - edge / 2)
        if border is not None:
            border.shift(off)
        look = (w, h, face, lip_color, bg, lip, r, off, edge)
        if look == self._drawn:
            self.after_draw(face, off, lip)
            return
        self._drawn = look
        shapes = [("face_shape", _rounded(edge + 0.5, edge + 0.5 + off, w - edge - 1,
                                          bottom - 1 + off, r), face, face)]
        if lip:
            shapes.insert(0, ("lip_shape", _rounded(edge, edge + lip, w - edge, bottom + lip - 1, r),
                              lip_color, mix(lip_color, bg, 0.5)))
        for tag, points, color, rim in shapes:
            if c.find_withtag(tag):
                c.coords(tag, *points)
                c.itemconfigure(tag, fill=color, outline=rim)
            else:
                c.create_polygon(*points, fill=color, outline=rim, tags=(tag,))
        # Order matters, face under outline
        c.tag_lower("face_shape")
        c.tag_lower("lip_shape")
        self.after_draw(face, off, lip)

    def after_draw(self, face: str, off: float, lip: float) -> None:
        """Hook for labels"""


class CardFace(_Face):
    def colors(self) -> tuple[str, str] | None:
        face = self.widget._apply_appearance_mode(self.widget._fg_color)
        if not face.startswith("#"):
            return None
        return face, mix(face, config.COLOR_BG, 0.55)


# Pressable button, squish and spring
class PressFace(_Face):
    def __init__(self, button, face: str, hover_face: str | None = None) -> None:
        self.face = face
        self.hover_face = hover_face or mix(face, "#ffffff", 0.14)
        self._bound: set[str] = set()
        self.keep = False  # Disabled keeps face
        self.animator = Animator.of(button)
        button._press_face = self
        button.configure(hover=False)
        super().__init__(button)
        # Click flash resets label colour
        original_leave = button._on_leave

        def leave(event=None):
            original_leave(event)
            self.redraw()

        button._on_leave = leave
        self._bind(self.canvas)
        self.redraw()

    def colors(self) -> tuple[str, str]:
        if self.widget._state == tk.DISABLED and not self.keep:
            face = config.COLOR_SURFACE_ALT
            return face, mix(face, config.COLOR_BG, 0.55)
        face = self.hover_face if self.hovered else self.face
        return face, mix(self.face, config.COLOR_BG, 0.5)

    def set_face(self, face: str, hover_face: str | None = None) -> None:
        self.face = face
        self.hover_face = hover_face or mix(face, "#ffffff", 0.14)
        self.redraw()

    # Result pop, press then spring
    def pop(self) -> None:
        self.offset = 1.0
        self._press(False)

    def _bind(self, target) -> None:
        if target is None or str(target) in self._bound:
            return
        self._bound.add(str(target))
        target.bind("<Enter>", lambda _e: self._hover(True), add="+")
        target.bind("<Leave>", lambda _e: self._hover(False), add="+")
        target.bind("<ButtonPress-1>", lambda _e: self._press(True), add="+")
        target.bind("<ButtonRelease-1>", lambda _e: self._press(False), add="+")

    def after_draw(self, face: str, off: float, lip: float) -> None:
        top = int(round(off))
        for label in (self.widget._text_label, self.widget._image_label):
            if label is None:
                continue
            self._bind(label)
            label.configure(bg=face)
            label.grid_configure(pady=(top, max(0, int(round(lip)) - top)))

    def _hover(self, on: bool) -> None:
        if self.hovered != on:
            self.hovered = on
            self.redraw()

    def _set_offset(self, value: float) -> None:
        self.offset = value
        try:
            self.redraw()
        except tk.TclError:
            pass

    def _press(self, down: bool) -> None:
        if self.widget._state == tk.DISABLED:
            return
        start = self.offset
        if down:
            self.animator.tween(PRESS_MS, lambda t: self._set_offset(start + (1 - start) * t),
                                ease_out_cubic, key=("press", id(self)))
        else:
            # Spring back with overshoot
            self.animator.tween(SPRING_MS, lambda t: self._set_offset(start * (1 - t)),
                                spring, key=("press", id(self)))


def press_face(button, face: str, hover_face: str | None = None) -> PressFace:
    return PressFace(button, face, hover_face)


def card_face(frame) -> CardFace:
    return CardFace(frame)


# Numbers that tick up
def count_up(label, value: float, fmt: Callable[[float], str] = lambda v: f"{v:.0f}",
             duration_ms: float = 650) -> None:
    animator = Animator.of(label)

    def step(t: float) -> None:
        try:
            label.configure(text=fmt(value * t))
        except tk.TclError:
            pass

    animator.tween(duration_ms, step, ease_out_cubic, key=("count", str(label)))


# Underline points
def wave_points(
    width: float, height: float, wave: float, seed: int, hook: bool, scale: float
) -> list[tuple[float, float]]:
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
        self._stroke = Stroke(self)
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
        self._stroke.draw(coords, self.color, self.thickness * self.scale, self.drawable.settled())


class _CanvasDrawable(Drawable):
    def __init__(self, canvas, draw: Callable[[], None], amplitude: float = 1.0) -> None:
        self.jitter = Jitter()
        self._draw = draw
        self.base_amplitude = amplitude
        canvas.drawable = self
        super().__init__(canvas)

    def redraw(self) -> None:
        self._draw()


class SketchBar(tk.Canvas):

    def __init__(self, master, height: float = 10, width: float | None = None,
                 progress_color: str = config.COLOR_ACCENT, fg_color: str | None = None,
                 **_ignored) -> None:
        scale = scaling(master)
        self.scale = scale
        self.bar_height = height
        self.progress_color = progress_color
        self.track_color = fg_color if fg_color and fg_color.startswith("#") else config.COLOR_SURFACE_ALT
        self.value = 0.0
        self.parts: list[tuple[float, str]] = []  # Target fractions and colours
        self._shown: list[float] = []
        options = {"width": width * scale} if width else {}
        super().__init__(master, height=(height + 6) * scale, bg=background_of(master),
                         highlightthickness=0, bd=0, **options)
        self._track = Stroke(self)
        self._fills: list[Stroke] = []
        self._jitters: list[Jitter] = []
        self.drawable = _CanvasDrawable(self, self._redraw, amplitude=0.7)
        self.bind("<Configure>", lambda _e: self.drawable.safe_redraw(), add="+")

    # Single value, 0 to 1
    def set(self, value: float) -> None:
        self.value = max(0.0, min(1.0, float(value)))
        self.set_parts([(self.value, self.progress_color)])

    def get(self) -> float:
        return self.value

    # Stacked parts, left to right
    def set_parts(self, parts: list[tuple[float, str]]) -> None:
        self.parts = [(max(0.0, min(1.0, f)), c) for f, c in parts]
        start = (self._shown + [0.0] * len(self.parts))[:len(self.parts)]
        target = [f for f, _c in self.parts]

        def step(t: float) -> None:
            self._shown = [a + (b - a) * t for a, b in zip(start, target)]
            self.drawable.safe_redraw()

        # Overshoots a little, then settles
        self.drawable.animator.tween(620, step, spring, key=(id(self), "fill"))

    def configure(self, cnf=None, **kwargs):
        if "progress_color" in kwargs:
            self.progress_color = kwargs.pop("progress_color")
            if len(self.parts) == 1:
                self.parts = [(self.parts[0][0], self.progress_color)]
        if "fg_color" in kwargs:
            self.track_color = kwargs.pop("fg_color")
        if "width" in kwargs:
            kwargs["width"] = kwargs["width"] * self.scale
        for key in ("corner_radius", "mode", "border_width"):
            kwargs.pop(key, None)
        result = super().configure(cnf, **kwargs) if (cnf or kwargs) else None
        self.drawable.safe_redraw()
        return result

    config = configure

    def cget(self, key):
        if key == "progress_color":
            return self.progress_color
        return super().cget(key)

    def _line(self, x0: float, x1: float, y: float, jitter: "Jitter", width: float):
        samples = resample([(x0, y), (x1, y)], 5 * self.scale)
        amplitude = self.drawable.amplitude(0.7 * self.scale)
        return stroke_points(samples, jitter, amplitude, self.drawable.frame(),
                             self.drawable.reveal), width

    def _redraw(self) -> None:
        width, height = self.winfo_width(), self.winfo_height()
        if width < 8 or height < 4:
            return
        thick = self.bar_height * self.scale
        y = height / 2
        pad = thick / 2 + 2 * self.scale
        still = self.drawable.settled()
        coords, line_width = self._line(pad, width - pad, y, self.drawable.jitter, thick * 0.8)
        self._track.draw(coords, self.track_color, line_width, still)
        while len(self._fills) < len(self.parts):
            self._fills.append(Stroke(self))
            self._jitters.append(Jitter())
        x = pad
        span = width - 2 * pad
        for index, stroke in enumerate(self._fills):
            share = self._shown[index] if index < len(self._shown) else 0.0
            if index >= len(self.parts) or share * span < 1:
                stroke.draw([], "", 0, still)
                continue
            end = min(width - pad, x + span * share)
            coords, line_width = self._line(x, end, y, self._jitters[index], thick)
            stroke.draw(coords, self.parts[index][1], line_width, still)
            stroke.raise_()
            x = end


def _ring(cx: float, cy: float, r: float, start: float = 0, sweep: float = 360) -> list:
    steps = max(6, int(sweep / 20))
    return [(cx + r * math.cos(math.radians(start + sweep * i / steps)),
             cy + r * math.sin(math.radians(start + sweep * i / steps))) for i in range(steps + 1)]


# Icons on 20 unit grid
ICONS: dict[str, list[list[tuple[float, float]]]] = {
    "cards": [[(3, 6), (14, 6), (14, 17), (3, 17), (3, 6)], [(6, 3), (17, 3), (17, 14)]],
    "calendar": [[(2, 5), (18, 5), (18, 18), (2, 18), (2, 5)], [(2, 9), (18, 9)],
                 [(6, 2), (6, 6)], [(14, 2), (14, 6)]],
    "timer": [_ring(10, 11, 7), [(10, 11), (10, 7)], [(8, 2), (12, 2)]],
    "note": [[(3, 3), (17, 3), (17, 12), (12, 17), (3, 17), (3, 3)], [(12, 17), (12, 12), (17, 12)]],
    "nodes": [_ring(4, 15, 2.4), _ring(10, 4, 2.4), _ring(16, 15, 2.4),
              [(5.5, 13), (8.6, 6)], [(11.4, 6), (14.5, 13)], [(6.4, 15), (13.6, 15)]],
    "stack": [[(3, 5), (17, 5)], [(3, 10), (17, 10)], [(3, 15), (17, 15)]],
    "person": [_ring(10, 6, 3.5), _ring(10, 19, 7, 200, 140)],
    "board": [[(2, 3), (18, 3), (18, 13), (2, 13), (2, 3)], [(6, 13), (4, 18)], [(14, 13), (16, 18)]],
    "review": [_ring(10, 10, 7, -60, 300), [(13.5, 2.5), (13.5, 4), (15.5, 4.5)]],
    "back": [[(16, 10), (4, 10)], [(8, 6), (4, 10), (8, 14)]],
    "check": [[(4, 10.5), (8.5, 15), (16.5, 5.5)]],
    "star": [[(10.0, 2.0), (15.0, 17.4), (1.9, 7.9), (18.1, 7.9), (5.0, 17.4), (10.0, 2.0)]],
    "home": [[(2, 10), (10, 3), (18, 10)], [(4.5, 8), (4.5, 17), (15.5, 17), (15.5, 8)],
             [(8.5, 17), (8.5, 12), (11.5, 12), (11.5, 17)]],
    "clipboard": [[(4, 4), (16, 4), (16, 18), (4, 18), (4, 4)], [(7, 2.5), (13, 2.5), (13, 5.5), (7, 5.5), (7, 2.5)],
                  [(7, 10), (9, 12.5), (13.5, 8)]],
    # Pace bar charts
    "steady": [[(2, 18), (18, 18)], [(4, 15), (4, 9)], [(8, 15), (8, 9)], [(12, 15), (12, 9)],
               [(16, 15), (16, 9)]],
    "build": [[(2, 18), (18, 18)], [(4, 15), (4, 13)], [(8, 15), (8, 10)], [(12, 15), (12, 7)],
              [(16, 15), (16, 3)]],
    "final": [[(2, 18), (18, 18)], [(4, 15), (4, 14)], [(8, 15), (8, 14)], [(12, 15), (12, 13)],
              [(16, 15), (16, 3)]],
    "bolt": [[(11, 2), (5, 11), (10, 11), (8, 18), (15, 8), (10, 8), (11, 2)]],
    "trophy": [[(5, 3), (15, 3), (14.5, 8), (12.5, 11.5), (10, 12.5), (7.5, 11.5), (5.5, 8), (5, 3)],
               [(5.2, 4.5), (2.5, 4.5), (2.5, 7), (5.8, 9.2)], [(14.8, 4.5), (17.5, 4.5), (17.5, 7), (14.2, 9.2)],
               [(10, 12.5), (10, 15.5), (7, 15.5), (6.5, 17.5), (13.5, 17.5), (13, 15.5), (10, 15.5)]],
    # Create tile badges
    "letters": [[(1.5, 17), (6.5, 3), (11.5, 17)], [(3.6, 12), (9.4, 12)], _ring(15, 14, 3),
                [(18, 10.5), (18, 17)]],
    "upload": [[(10, 13), (10, 3)], [(5.5, 7.5), (10, 3), (14.5, 7.5)],
               [(3, 11.5), (3, 17.5), (17, 17.5), (17, 11.5)]],
    "question": [_ring(10, 6.8, 5, 180, 250) + [(10, 13.2)], _ring(10, 17.3, 1.6)],
    "plus": [[(10, 3), (10, 17)], [(3, 10), (17, 10)]],
    # Kinds of practice
    "bulb": [_ring(10, 8, 5.6, 125, 290) + [(12.8, 14.6), (7.2, 14.6), (6.8, 12.6)],
             [(7.8, 17.4), (12.2, 17.4)]],
    "root": [[(2, 11), (4.5, 10), (7, 16.5), (10, 4), (18, 4)], [(11.5, 8.5), (16.5, 15.5)],
             [(16.5, 8.5), (11.5, 15.5)]],
    "pencil": [[(3, 17), (4.2, 12.6), (13.4, 3.4), (16.6, 6.6), (7.4, 15.8), (3, 17)],
               [(11.4, 5.4), (14.6, 8.6)]],
    "graph": [[(3, 2), (3, 17), (18, 17)],
              [(5, 5), (6.5, 10), (8.5, 13), (10.5, 13.6), (12.5, 12.4), (14.5, 9), (16.5, 3.5)]],
    "book": [[(10, 5), (7, 3.4), (2, 3.6), (2, 15.6), (7, 15.4), (10, 17), (10, 5)],
             [(10, 5), (13, 3.4), (18, 3.6), (18, 15.6), (13, 15.4), (10, 17)]],
    "flask": [[(8, 3), (8, 8), (3.4, 16), (4.4, 17.6), (15.6, 17.6), (16.6, 16), (12, 8), (12, 3)],
              [(6.6, 3), (13.4, 3)], [(5.8, 12.4), (14.2, 12.4)]],
    "lens": [_ring(8.5, 8.5, 5.6), [(12.7, 12.7), (17.6, 17.6)]],
    "scales": [[(10, 2.5), (10, 17)], [(6, 17), (14, 17)], [(3.5, 5), (16.5, 5)],
               [(3.5, 5), (1.2, 11), (5.8, 11), (3.5, 5)],
               [(16.5, 5), (14.2, 11), (18.8, 11), (16.5, 5)]],
    "eraser": [[(3, 12), (11, 4), (17, 10), (10.5, 16.5), (7, 16.5), (3, 12)], [(7, 8), (13, 14)],
               [(5, 18.4), (17, 18.4)]],
    "down": [[(4, 7), (10, 13), (16, 7)]],
}


# Solid shapes behind line-only icons
ICON_FILLS: dict[str, list[list[tuple[float, float]]]] = {
    "home": [[(4.5, 8), (10, 3.4), (15.5, 8), (15.5, 17), (4.5, 17)]],
    "person": [_ring(10, 19, 7, 180, 180)],
    "trophy": [[(7, 15.5), (13, 15.5), (13.5, 17.5), (6.5, 17.5)]],
    "upload": [[(3, 14.5), (17, 14.5), (17, 17.5), (3, 17.5)]],
}
ICON_INK = "#0b0f0e"
ICON_OFFSET = 0.9  # Fill prints off the ink


def _icon_path(points, dx: float, dy: float, rng: random.Random, wobble: float) -> str:
    moved = [(x + dx + rng.uniform(-wobble, wobble), y + dy + rng.uniform(-wobble, wobble))
             for x, y in points]
    return "M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in moved)


# Offset fill under dark ink
def icon_svg(name: str, color: str, box: float, unit: float, pad: float, ink: float) -> str:
    rng = random.Random(name)
    lines = ICONS[name]
    closed = [line for line in lines if math.dist(line[0], line[-1]) < 0.01]
    o = ICON_OFFSET
    # Heavier colour for line icons
    under = 1.7 if closed or name in ICON_FILLS else 2.6
    body = []
    for shape in closed + ICON_FILLS.get(name, []):
        body.append(f'<path d="{_icon_path(shape, o, o, rng, 0.15)} Z" fill="{color}"/>')
    for line in lines:
        body.append(f'<path d="{_icon_path(line, o, o, rng, 0.15)}" stroke="{color}" '
                    f'stroke-width="{ink * under:.2f}" fill="none"/>')
    for line in lines:
        body.append(f'<path d="{_icon_path(line, 0, 0, rng, 0.12)}" stroke="{ICON_INK}" '
                    f'stroke-width="{ink:.2f}" fill="none"/>')
    # Second pencil pass
    for line in lines:
        body.append(f'<path d="{_icon_path(line, 0, 0, rng, 0.4)}" stroke="{ICON_INK}" '
                    f'stroke-width="{ink * 0.5:.2f}" fill="none" opacity="0.85"/>')
    size = f"{box:.0f}"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}">'
            f'<g transform="translate({pad:.2f} {pad:.2f}) scale({unit:.3f})" '
            f'stroke-linecap="round" stroke-linejoin="round">{"".join(body)}</g></svg>')


# Cached square icon image
def icon_image(master, name: str, color: str, box: float, unit: float, pad: float,
               ink: float) -> tk.PhotoImage:
    # Warning, images die with their Tk root
    root = master._root()
    cache = root.__dict__.setdefault("_icon_cache", OrderedDict())
    key = (name, color, round(box, 1), round(unit, 2), round(ink, 2))
    photo = cache.get(key)
    if photo is None:
        photo = tk.PhotoImage(master=root, format="svg",
                              data=icon_svg(name, color, box, unit, pad, ink))
        cache[key] = photo
        while len(cache) > 400:
            cache.popitem(last=False)
    return photo


class SketchIcon(tk.Canvas):

    def __init__(self, master, name: str, size: float = 20, color: str = config.COLOR_TEXT,
                 width: float = 1.6) -> None:
        scale = scaling(master)
        self.scale = scale
        self.name = name
        self.size = size
        self.color = color
        self.line_width = width
        box = (size + 4) * scale
        super().__init__(master, width=box, height=box, bg=background_of(master),
                         highlightthickness=0, bd=0)
        self._item: int | None = None
        self._redraw()

    def set_color(self, color: str, background: str | None = None) -> None:
        if background:
            self.configure(bg=background)
        if color != self.color:
            self.color = color
            self._redraw()

    def _redraw(self) -> None:
        unit = self.size * self.scale / 20
        pad = 2 * self.scale
        # Thicken ink on big icons
        ink = 1.05 + 0.2 * max(0.0, self.line_width - 1.6)
        if not svg_supported(self):
            self._draw_lines(unit, pad)
            return
        photo = icon_image(self, self.name, self.color, (self.size + 4) * self.scale, unit, pad,
                           ink)
        if self._item is None:
            self._item = self.create_image(0, 0, anchor="nw", image=photo)
        else:
            self.itemconfigure(self._item, image=photo)

    # Plain lines without SVG
    def _draw_lines(self, unit: float, pad: float) -> None:
        self.delete("all")
        for line in ICONS[self.name]:
            coords = [v for x, y in line for v in (pad + x * unit, pad + y * unit)]
            self.create_line(*coords, fill=self.color, width=max(1.5, 1.8 * self.scale),
                             capstyle="round", joinstyle="round")


class WavyDivider(tk.Canvas):

    def __init__(self, master, color: str = config.COLOR_LINE, thickness: float = 2.2) -> None:
        scale = scaling(master)
        self.scale = scale
        self.color = color
        self.thickness = thickness
        self.seed = random.randrange(1 << 30)
        super().__init__(master, width=16 * scale, height=200, bg=background_of(master),
                         highlightthickness=0, bd=0)
        self._stroke = Stroke(self)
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
        self._stroke.draw(coords, self.color, self.thickness * self.scale, self.drawable.settled())


class LogoMark(tk.Canvas):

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
        # Underline under lettering
        self._stroke = Stroke(self)
        self.create_image(0, 0, image=self._photo, anchor="nw")
        points = [((x - LOGO_CROP[0]) * self.k, (y - LOGO_CROP[1]) * self.k) for x, y in LOGO_UNDERLINE]
        self._samples = resample(points, 5 * scale)
        # Flat underline fallback
        self._flat = [((x - LOGO_CROP[0]) * self.k, (y - LOGO_CROP[1]) * self.k) for x, y in
                      ((LOGO_UNDERLINE[0][0], 172), (LOGO_UNDERLINE[-1][0], 172))]
        self.drawable = _CanvasDrawable(self, self._redraw)
        self.drawable.safe_redraw()

    def _redraw(self) -> None:
        samples = self._samples if settings.current.squiggles else resample(self._flat, 5 * self.scale)
        amplitude = self.drawable.amplitude(0.8 * self.scale)
        coords = stroke_points(
            samples, self.drawable.jitter, amplitude, self.drawable.frame(), self.drawable.reveal
        )
        self._stroke.draw(coords, config.COLOR_ACCENT, LOGO_LINE_WIDTH * self.k,
                          self.drawable.settled())


class ArrowNote(tk.Canvas):

    TEXT_X = 50  # Text offset px
    HEAD_AT = 0.75  # Shaft share of draw-on

    def __init__(
        self,
        master,
        lines: Sequence[str],
        command: Callable[[], None] | None = None,
        tip_y: float = 15,
        color: str = config.COLOR_LINE,
        text_color: str = config.COLOR_ACCENT_SOFT,
        font: tuple = (config.FONT_HANDWRITTEN, 19),
    ) -> None:
        scale = self.scale = scaling(master)
        self.command = command
        self.color = color
        self.text_color = text_color
        text_font = font_for(master, font)
        line_height = text_font.metrics("linespace")
        text_top = 22 * scale
        width = self.TEXT_X * scale + max(text_font.measure(line) for line in lines) + 6 * scale
        height = max(tip_y * scale + 12 * scale, text_top + len(lines) * line_height + 2 * scale)
        super().__init__(master, width=width, height=height, bg=background_of(master),
                         highlightthickness=0, bd=0, cursor="hand2")

        self._shaft = Stroke(self)
        self._head = Stroke(self)
        self._texts = [
            self.create_text(self.TEXT_X * scale, text_top + row * line_height, text=line,
                             fill=text_color, font=text_font, anchor="nw")
            for row, line in enumerate(lines)
        ]

        # Curved arrow shaft
        tail = ((self.TEXT_X - 6) * scale, text_top + line_height * 0.9)
        bend = (20 * scale, text_top + line_height * 1.1)
        tip = (4 * scale, tip_y * scale)
        curve = []
        for i in range(25):
            t = i / 24
            u = 1 - t
            curve.append((
                u * u * tail[0] + 2 * u * t * bend[0] + t * t * tip[0],
                u * u * tail[1] + 2 * u * t * bend[1] + t * t * tip[1],
            ))
        self._shaft_samples = resample(curve, 4 * scale)

        # Arrow barbs, one stroke
        dx, dy = tip[0] - bend[0], tip[1] - bend[1]
        length = math.hypot(dx, dy)
        back = math.atan2(-dy / length, -dx / length)
        barb = 10 * scale
        ends = [(tip[0] + barb * math.cos(back + side * 0.5),
                 tip[1] + barb * math.sin(back + side * 0.5)) for side in (-1, 1)]
        self._head_samples = resample([ends[0], tip, ends[1]], 3 * scale)
        self._head_jitter = Jitter()

        self.drawable = _CanvasDrawable(self, self._redraw, amplitude=0.7)
        self.drawable.safe_redraw()
        self.bind("<Enter>", self._on_enter, add="+")
        self.bind("<Leave>", self._on_leave, add="+")
        self.bind("<Button-1>", self._on_click, add="+")

    def cget(self, key):
        if key == "text":
            return " ".join(self.itemcget(item, "text") for item in self._texts)
        return super().cget(key)

    def invoke(self) -> None:
        if self.command is not None:
            self.command()

    def _on_enter(self, _event=None) -> None:
        for item in self._texts:
            self.itemconfigure(item, fill=config.COLOR_ACCENT)
        self.drawable.kick(0.5)

    def _on_leave(self, _event=None) -> None:
        for item in self._texts:
            self.itemconfigure(item, fill=self.text_color)

    def _on_click(self, _event=None) -> None:
        self.invoke()

    def _redraw(self) -> None:
        drawable = self.drawable
        amplitude = drawable.amplitude(0.7 * self.scale)
        frame = drawable.frame()
        reveal = drawable.reveal
        still = drawable.settled()
        width = 2.2 * self.scale
        shaft = stroke_points(self._shaft_samples, drawable.jitter, amplitude, frame,
                              min(1.0, reveal / self.HEAD_AT))
        self._shaft.draw(shaft, self.color, width, still)
        head = []
        if reveal > self.HEAD_AT:
            head_reveal = min(1.0, (reveal - self.HEAD_AT) / (1 - self.HEAD_AT))
            head = stroke_points(self._head_samples, self._head_jitter, amplitude * 0.5, frame,
                                 head_reveal)
        self._head.draw(head, self.color, width, still)


class SketchSwitch(tk.Canvas):

    SLIDE_MS = 260

    def __init__(
        self,
        master,
        variable: tk.BooleanVar,
        command: Callable[[], None] | None = None,
        width: float = 66,
        height: float = 30,
    ) -> None:
        scale = self.scale = scaling(master)
        self.variable = variable
        self.command = command
        self.size = (width, height)
        self.progress = 1.0 if variable.get() else 0.0
        super().__init__(master, width=width * scale, height=height * scale,
                         bg=background_of(master), highlightthickness=0, bd=0, cursor="hand2")
        # Order matters, fill, outline, knob
        self._fill = Stroke(self)
        self._outline = Stroke(self)
        self._knob = Stroke(self)
        self._track_samples = self._make_track()
        self._knob_jitter = Jitter()
        self.drawable = _CanvasDrawable(self, self._redraw, amplitude=0.6)
        self.drawable.safe_redraw()
        variable.trace_add("write", lambda *_a: self._slide())
        self.bind("<Button-1>", lambda _e: self.toggle(), add="+")
        self.bind("<Enter>", lambda _e: self.drawable.kick(0.4), add="+")

    def get(self) -> bool:
        return bool(self.variable.get())

    def select(self) -> None:
        self.variable.set(True)

    def deselect(self) -> None:
        self.variable.set(False)

    def toggle(self) -> None:
        self.variable.set(not self.get())
        if self.command is not None:
            self.command()

    def _make_track(self) -> list:
        width, height = (v * self.scale for v in self.size)
        inset = 2.5 * self.scale
        outline = rounded_outline(inset, inset, width - inset, height - inset, height)
        # Overlap closing point
        return resample(outline, 4 * self.scale, extra=8 * self.scale)

    def _slide(self) -> None:
        start, target = self.progress, 1.0 if self.get() else 0.0
        if start == target:
            return

        def step(t: float) -> None:
            self.progress = start + (target - start) * t
            self.drawable.safe_redraw()

        self.drawable.animator.tween(self.SLIDE_MS, step, ease_out_expo, key=(id(self), "slide"))

    def _redraw(self) -> None:
        drawable = self.drawable
        scale = self.scale
        width, height = (v * scale for v in self.size)
        p = self.progress
        frame = drawable.frame()
        # Smooth render at rest
        still = drawable.settled() and p in (0.0, 1.0)
        amplitude = drawable.amplitude(0.6 * scale)
        middle = height / 2
        knob_radius = middle - 6 * scale
        left, right = middle, width - middle
        knob_x = left + (right - left) * p

        # Track fill stroke
        fill_width = height - 9 * scale
        if p > 0.02:
            self._fill.draw([left, middle, max(left + 1, knob_x), middle],
                            mix(background_of(self), config.COLOR_ACCENT, 0.32 * p),
                            fill_width, still)
        else:
            self._fill.draw([], "", 1, still)

        outline = stroke_points(self._track_samples, drawable.jitter, amplitude, frame,
                                drawable.reveal)
        self._outline.draw(outline, mix(config.COLOR_BORDER, config.COLOR_ACCENT, p),
                           1.6 * scale, still)

        # Knob as solid ring
        ring = []
        for i in range(19):
            angle = 2 * math.pi * i / 16  # Slightly over one turn
            ring.append((knob_x + knob_radius / 2 * math.cos(angle),
                         middle + knob_radius / 2 * math.sin(angle)))
        knob = stroke_points(resample(ring, 2 * scale), self._knob_jitter, amplitude * 0.5,
                             frame, drawable.reveal)
        self._knob.draw(knob, mix(config.COLOR_TEXT_MUTED, config.COLOR_ACCENT, p),
                        knob_radius, still)


# Multi-colour wrapped text
class RichText(tk.Canvas):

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


class TabBar(tk.Canvas):

    BIG = 40
    SMALL = 19
    GAP = 34
    SWITCH_MS = 620

    def __init__(self, master, tabs: Sequence[str], on_change: Callable[[int], None],
                 selected: int = 0) -> None:
        self.scale = scaling(master)
        self.tabs = list(tabs)
        self.on_change = on_change
        self.selected = selected
        self.progress = [1.0 if i == selected else 0.0 for i in range(len(self.tabs))]
        self.hover_index: int | None = None
        super().__init__(master, height=10, width=10, bg=background_of(master),
                         highlightthickness=0, bd=0, cursor="hand2")
        self.seed = random.randrange(1 << 30)
        self._texts = [self.create_text(0, 0, text=t, anchor="sw") for t in self.tabs]
        self._stroke = Stroke(self)
        self._ranges: list[tuple[float, float]] = []
        big = font_for(self, (config.FONT_HANDWRITTEN, self.BIG))
        small = font_for(self, (config.FONT_HANDWRITTEN, self.SMALL))
        self.baseline = big.metrics("ascent") + 4 * self.scale
        height = self.baseline + big.metrics("descent") + 16 * self.scale
        # Size for big tab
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
            # Clamp font, keep bounce
            size = self.SMALL + (self.BIG - self.SMALL) * min(1.0, max(0.0, p))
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
        resting = all(p in (0.0, 1.0) for p in self.progress)  # Mid-switch is moving
        self._stroke.draw(coords, config.COLOR_LINE, 4 * self.scale,
                          resting and self.drawable.settled())


def hop(widget, base_y: float, height: float = 9) -> None:

    def step(t: float) -> None:
        widget.place(y=base_y - height * wobble(t, damping=4.5, frequency=1.4))

    Animator.of(widget).tween(700, step, lambda t: t, key=(id(widget), "hop"))


class PencilLoader(tk.Canvas):

    # Lap phase shares
    WRITE_END = 0.42
    HOP_END = 0.5
    LINE_END = 0.74
    FADE_START = 0.86
    CYCLE_MS = 2600
    LEAST_MS = 350  # Shortest time on screen
    WORDLESS_CYCLE_MS = 1500
    IDLE_MS = 250  # Hidden recheck interval
    PENCIL = 44  # Pencil length px
    PENCIL_HALF = 4.2
    PENCIL_ANGLE = 58  # Pencil tilt degrees

    def __init__(
        self,
        master,
        text: str = "Loading",
        font: tuple = (config.FONT_HANDWRITTEN, 26),
        text_color: str = config.COLOR_TEXT,
        line_color: str = config.COLOR_ACCENT,
        line_width: float = 3.4,
    ) -> None:
        scale = self.scale = scaling(master)
        self.text = text
        self.font_spec = font
        self.text_color = text_color
        self.line_color = line_color
        self.line_width = line_width
        # Fade target as hex
        red, green, blue = (v // 256 for v in master.winfo_rgb(background_of(master)))
        self.bg = f"#{red:02x}{green:02x}{blue:02x}"
        text_font = font_for(master, font)
        self.text_width = text_font.measure(text) if text else 0
        self.text_height = text_font.metrics("linespace") if text else 0

        pencil_x = self.PENCIL * math.cos(math.radians(self.PENCIL_ANGLE)) * scale
        pencil_y = self.PENCIL * math.sin(math.radians(self.PENCIL_ANGLE)) * scale
        self.left = 8 * scale
        self.top = pencil_y + 4 * scale
        self.line_y = self.top + self.text_height + (6 if text else 0) * scale
        self.line_length = max(self.text_width + 10 * scale, 70 * scale)
        width = self.left + self.line_length + pencil_x + 10 * scale
        height = self.line_y + 12 * scale
        super().__init__(master, width=width, height=height, bg=self.bg, highlightthickness=0,
                         bd=0)

        self._text = self.create_text(self.left, self.top, text=text, anchor="nw",
                                      font=text_font, fill=text_color)
        # Cover slides to reveal
        self._cover = self.create_rectangle(0, 0, 0, 0, fill=self.bg, outline="")
        self._stroke = Stroke(self)
        self._pencil = [self.create_polygon(0, 0, 0, 0, 0, 0, outline=config.COLOR_LINE,
                                            width=1.3 * scale, joinstyle="round")
                        for _ in range(5)]
        fills = (config.COLOR_ACCENT, mix(config.COLOR_TEXT_MUTED, config.COLOR_TEXT, 0.4),
                 config.COLOR_SURFACE_ALT, config.COLOR_TEXT_MUTED, config.COLOR_ERROR)
        for item, fill in zip(self._pencil, fills):
            self.itemconfigure(item, fill=fill)

        self.seed = random.randrange(1 << 30)
        self.jitter = Jitter()
        self._samples: list = []
        self.animator = Animator.of(self)
        self._after: str | None = None
        self._started = 0.0
        self._shown_at = 0.0
        self._waiting: str | None = None
        self.bind("<Map>", lambda _e: self._kick_off(), add="+")
        self._draw(self.FADE_START, still=True)

    def cget(self, key):
        if key == "text":
            return self.text
        return super().cget(key)

    def set_text(self, text: str) -> None:
        if text == self.text:
            return
        scale = self.scale
        text_font = font_for(self, self.font_spec)
        self.text = text
        self.text_width = text_font.measure(text) if text else 0
        self.line_length = max(self.text_width + 10 * scale, 70 * scale)
        self._samples = []
        pencil_x = self.PENCIL * math.cos(math.radians(self.PENCIL_ANGLE)) * scale
        self.configure(width=self.left + self.line_length + pencil_x + 10 * scale)
        self.itemconfigure(self._text, text=text)
        self._started = time.monotonic()  # Restart writing
        if not self.running:
            self._draw(self.FADE_START, still=True)

    @property
    def running(self) -> bool:
        return self._after is not None

    # Let word finish writing
    def after_lap(self, then: Callable[[], None], least_ms: int | None = None) -> None:
        if self._waiting is not None:
            self.after_cancel(self._waiting)
            self._waiting = None
        least = self.LEAST_MS if least_ms is None else least_ms
        left = least - (time.monotonic() - self._shown_at) * 1000
        if left <= 0 or not settings.current.animations or not self.winfo_viewable():
            then()
            return

        def run() -> None:
            self._waiting = None
            self.animator.swap(then)

        self._waiting = self.after(round(left), run)

    def show(self, **pack_options) -> None:
        pack_options.setdefault("pady", 8)
        if not self.winfo_manager():
            self._shown_at = time.monotonic()
        self.pack(**pack_options)
        self._started = time.monotonic()
        self._kick_off()

    def hide(self) -> None:
        self.pack_forget()
        self._stop()

    def destroy(self) -> None:
        self._stop()
        super().destroy()

    def _kick_off(self) -> None:
        if not settings.current.animations:
            self._stop()
            self._draw(self.FADE_START, still=True)
            return
        if self._after is None and self.winfo_manager():
            self._tick()

    def _stop(self) -> None:
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def _tick(self) -> None:
        self._after = None
        try:
            if not self.winfo_exists() or not self.winfo_manager():
                return
            if not settings.current.animations:
                self._draw(self.FADE_START, still=True)
                return
            showing = self.winfo_ismapped() and self.animator.visible(self)
            if showing:
                cycle = self.CYCLE_MS if self.text else self.WORDLESS_CYCLE_MS
                elapsed = (time.monotonic() - self._started) * 1000
                phase = (elapsed % cycle) / cycle
                if not self.text:  # Underline-only lap
                    phase = self.HOP_END + phase * (1 - self.HOP_END)
                self._draw(phase, still=False)
            self._after = self.after(FRAME_MS if showing else self.IDLE_MS, self._tick)
        except tk.TclError:  # Torn down mid-frame
            self._after = None

    def _line_samples(self) -> list:
        if not self._samples:
            wave = 2.4 if settings.current.squiggles else 0
            points = wave_points(self.line_length, 0, wave, self.seed, True, self.scale)
            self._samples = resample(
                [(self.left + x, self.line_y + y) for x, y in points], 4 * self.scale
            )
        return self._samples

    def _draw(self, phase: float, still: bool) -> None:
        scale = self.scale
        samples = self._line_samples()
        written = min(1.0, phase / self.WRITE_END)
        line = min(1.0, max(0.0, (phase - self.HOP_END) / (self.LINE_END - self.HOP_END)))
        fade = max(0.0, (phase - self.FADE_START) / (1 - self.FADE_START))
        ink = ease_out_expo(fade) if fade else 0.0

        reveal_x = self.left + self.text_width * written
        self.coords(self._cover, reveal_x, self.top - 2 * scale,
                    self.left + self.text_width + 4 * scale, self.line_y - 4 * scale)
        self.itemconfigure(self._text, fill=mix(self.text_color, self.bg, ink))

        frame = int(time.monotonic() * 1000 / BOIL_MS) % BOIL_FRAMES if not still else 0
        amplitude = 0.7 * scale if settings.current.squiggles else 0.0
        if line > 0:
            coords = stroke_points(samples, self.jitter, amplitude, frame, ease_out_expo(line)
                                   if line < 1 else 1.0)
        else:
            coords = []
        self._stroke.draw(coords, mix(self.line_color, self.bg, ink),
                          self.line_width * scale, still)

        # Pencil tip point
        end_x, end_y = (coords[-2], coords[-1]) if coords else (samples[0][0], samples[0][1])
        lift = 0.0
        if phase < self.WRITE_END and self.text:
            # Writing loops
            loops = max(3, len(self.text))
            wiggle = math.sin(2 * math.pi * loops * written)
            tip = (reveal_x, self.top + self.text_height * (0.48 + 0.2 * wiggle))
        elif phase < self.HOP_END and self.text:
            # Hop back to start
            t = (phase - self.WRITE_END) / (self.HOP_END - self.WRITE_END)
            t = t * t * (3 - 2 * t)
            start = (self.left + self.text_width, self.top + self.text_height * 0.48)
            tip = (start[0] + (end_x - start[0]) * t, start[1] + (end_y - start[1]) * t)
            lift = math.sin(math.pi * t) * 12 * scale
        elif phase < self.FADE_START or not self.text:
            tip = (end_x, end_y)
        else:
            # Fade and drift back
            t = ease_out_expo(fade)
            home = (self.left, self.top + self.text_height * 0.48)
            tip = (end_x + (home[0] - end_x) * t, end_y + (home[1] - end_y) * t)
            lift = math.sin(math.pi * t) * 16 * scale
        if still:
            lift = 0.0
        tilt = 0.0 if still else 4 * math.sin(phase * 2 * math.pi * 9)
        self._place_pencil(tip[0], tip[1] - lift, self.PENCIL_ANGLE + tilt)

    def _place_pencil(self, x: float, y: float, angle: float) -> None:
        scale = self.scale
        radians = math.radians(angle)
        ux, uy = math.cos(radians), -math.sin(radians)  # Along the pencil
        vx, vy = -uy, ux  # Across the pencil
        half = self.PENCIL_HALF

        def at(along: float, across: float) -> tuple[float, float]:
            return (x + (ux * along + vx * across) * scale, y + (uy * along + vy * across) * scale)

        lead, cone, body, band = 5, 12, 35, 39
        end = self.PENCIL
        shapes = (
            [at(0, 0), at(lead, -1.6), at(lead, 1.6)],
            [at(lead, -1.6), at(cone, -half), at(cone, half), at(lead, 1.6)],
            [at(cone, -half), at(body, -half), at(body, half), at(cone, half)],
            [at(body, -half), at(band, -half), at(band, half), at(body, half)],
            [at(band, -half), at(end - 1.5, -half), at(end, -half * 0.5), at(end, half * 0.5),
             at(end - 1.5, half), at(band, half)],
        )
        for item, points in zip(self._pencil, shapes):
            self.coords(item, *[c for point in points for c in point])
