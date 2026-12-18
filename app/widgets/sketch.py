"""Hand-drawn lines for the whole interface

Every border, underline and divider here is a path pushed slightly off its ideal shape. Three
jittered versions of each line are cycled a few times a second ("line boil", the way hand-drawn
animation wobbles), new lines draw themselves on when a screen opens, and clicks and hovers give a
line a short damped wobble. settings.current turns the motion and the squiggles off
independently: without squiggles the same code draws clean rounded rectangles.

Tk's canvas can't anti-alias, so a line at rest is drawn by PIL as a smooth image (see Stroke).
"""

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

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from app import config, settings

BOIL_MS = 280
BOIL_DRIFT = 0.45  # how far the boil frames stray from each other, radians of phase
FRAME_MS = 16
BOIL_FRAMES = 3
DRAW_ON_MS = 420
STAGGER_MS = 35
STAGGER_CAP_MS = 300
KICK_MS = 560
KICK_GAIN = 1.0  # a full kick doubles the wobble, and borders leave room for exactly that
STROKE_SPREAD = 0.8  # each extra stroke of a border wobbles this much more than the first
SUPERSAMPLE = 4  # smooth lines are drawn this many times bigger, then scaled down
RENDER_BUDGET_MS = 10  # smooth-line rendering per animator tick, so a busy screen never stalls
RENDER_TILE = 120  # px; smooth lines are rendered in pieces about this size (see render_stroke)
CURVED_JOINTS_UP_TO = 150  # spline points in a whole line; see _render_piece

LOGO_CROP = (40, 12, 562, 196)
# traced off logo_text.png in the image's own pixels, LOGO_CROP gets taken off later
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
                # its master is the inner canvas, the colour that shows is on the frame around it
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
    # every tkfont.Font is a named font living inside Tk. Redraws ask for fonts constantly,
    # so hand back the same ones instead of piling up new ones
    root = widget._root()
    cache = root.__dict__.setdefault("_sketch_fonts", {})
    key = (family, round(size), slant, weight)
    found = cache.get(key)
    if found is None:
        # negative size = pixels to Tk, positive would be points
        found = tkfont.Font(root=root, family=family, size=-max(1, round(size)),
                            slant=slant, weight=weight)
        cache[key] = found
    return found


class Jitter:
    """A seeded wobble along a line: the same seed gives the same hand every time"""

    def __init__(self, seed: int | None = None) -> None:
        rng = random.Random(seed if seed is not None else random.random())
        # long, lazy swells only. A short wavelength in here reads as a shaky, pixel-ish edge
        # rather than a confident pen line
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
        self.items: list[weakref.ref] = []  # weak: views get torn down and rebuilt all the time
        self.tweens: list[dict] = []
        self.frame = 0
        self.visible: Callable[[object], bool] = lambda widget: True
        self._after: str | None = None
        self._last_boil = 0.0
        self._burst_start = 0.0
        self._burst_count = 0
        self._render_queue: list["Stroke"] = []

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

    def queue_render(self, stroke: "Stroke") -> None:
        self._render_queue.append(stroke)
        self._wake()

    def _render_some(self) -> None:
        deadline = time.monotonic() + RENDER_BUDGET_MS / 1000
        while self._render_queue and time.monotonic() < deadline:
            stroke = self._render_queue.pop(0)
            try:
                stroke.render(self.visible)
            except tk.TclError:  # its canvas went away while it waited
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
        if self.tweens or self._render_queue:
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
            except tk.TclError:  # widget died mid-tween, call it finished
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
        self._render_some()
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
        # lines on a view that isn't showing wait for play_entrance when it is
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
        # hover and click arrive almost together, one wobble is plenty
        if not settings.current.animations or now - self._last_kick < 0.25:
            return
        self._last_kick = now

        def step(progress: float) -> None:
            self.kick_amount = strength * wobble(progress)
            self.safe_redraw()

        self.animator.tween(KICK_MS, step, lambda t: t, key=(id(self), "kick"))

    def settled(self) -> bool:
        """Fully drawn on and not wobbling: the next frame looks like one already seen"""
        return self.reveal >= 1.0 and self.kick_amount == 0.0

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


def bspline(points: list[tuple[float, float]], steps: int = 5) -> list[tuple[float, float]]:
    """The curve Tk draws for smooth=True, worked out by hand so PIL can draw the same shape

    A quadratic B-spline: each corner point pulls the curve towards it without the curve passing
    through it, which is what rounds the polyline off
    """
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
    """Anti-aliased images of the line, each with where its top left corner goes on the canvas

    The line comes back in pieces no bigger than RENDER_TILE across. A panel outline drawn as
    one image means supersampling the whole empty middle of the panel too (about 40ms for a
    big one); in pieces it is a few thin strips. Neighbouring pieces share an end point and
    both have round ends there, so the seam doesn't show
    """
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
    # drawn as a coverage mask at SUPERSAMPLE times the size and averaged back down, then used
    # as the alpha of a solid colour. Drawing the colour onto a transparent image and shrinking
    # that would average in the transparent black and leave a dark fringe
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
    # joint="curve" draws a pie slice per vertex in Python, which tripled the render time of a
    # panel outline. Long gentle lines don't need it, the spline points are close enough that
    # plain joints leave no notch. Short fat ones do: the switch knob is a tight little loop
    # and came out spiky without it
    draw.line(scaled, fill=255, width=line_width, joint="curve" if curved else None)
    radius = line_width / 2
    for x, y in (scaled[0], scaled[-1]):  # PIL has no round caps
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)
    image = Image.new("RGBA", (w, h), color)
    image.putalpha(mask.reduce(ss))
    return image, x0, y0


class Stroke:
    """One hand-drawn line on a canvas, smooth and anti-aliased whenever it holds still

    Tk's canvas draws lines without anti-aliasing, so every curve shows pixel stair-steps. A line
    at rest is drawn by PIL instead (render_stroke) and shown as an image. Boil only cycles
    BOIL_FRAMES poses, so after one lap every pose is cached and boiling is just an image swap.
    While the line moves (drawing on, a wobble, a tab switch) each frame is new, and rendering
    them all would stall the window, so the plain Tk line stands in until it settles. Renders
    queue on the Animator and run a few at a time, between frames
    """

    CACHE_SIZE = BOIL_FRAMES + 3

    def __init__(self, canvas: tk.Canvas) -> None:
        self.canvas = canvas
        self.animator = Animator.of(canvas)
        self.line = canvas.create_line(
            0, 0, 0, 0, smooth=True, splinesteps=8, capstyle="round", joinstyle="round"
        )
        self.images: list[int] = []  # one canvas item per rendered piece, grown as needed
        self.queued = False
        self._wanted: tuple | None = None
        self._wanted_still = False
        self._cache: OrderedDict = OrderedDict()
        # the images the canvas items point at right now. The cache can drop an entry while
        # it's still on screen, and a PhotoImage nobody holds is deleted from Tk, after which
        # touching the item that used it fails with "image doesn't exist"
        self._shown: list = []

    def draw(self, coords: Sequence[float], color: str, width: float, still: bool) -> None:
        if len(coords) < 4:
            self.canvas.itemconfigure(self.line, state="hidden")
            self._hide_images()
            return
        key = (tuple(round(c, 1) for c in coords), color, round(width, 2))
        self._wanted, self._wanted_still = key, still
        cached = self._cache.get(key) if still else None
        if cached is not None:
            self._cache.move_to_end(key)
            self._show(cached)
            return
        self.canvas.coords(self.line, *coords)
        self.canvas.itemconfigure(self.line, fill=color, width=width, state="normal")
        self._hide_images()
        if still and not self.queued:
            self.queued = True
            self.animator.queue_render(self)

    def raise_(self) -> None:
        self.canvas.tag_raise(self.line)
        for item in self.images:
            self.canvas.tag_raise(item)

    def render(self, visible: Callable[[object], bool]) -> None:
        self.queued = False
        key = self._wanted
        # moving again, or off screen: drop it. The next still redraw queues it again
        if key is None or not self._wanted_still or key in self._cache:
            return
        if not (self.canvas.winfo_ismapped() and visible(self.canvas)):
            return
        coords, color, width = key
        entry = [
            (ImageTk.PhotoImage(image, master=self.canvas), x0, y0)
            for image, x0, y0 in render_stroke(coords, color, width)
        ]
        self._cache[key] = entry
        while len(self._cache) > self.CACHE_SIZE:
            self._cache.popitem(last=False)
        if self._wanted == key:
            self._show(entry)

    def _show(self, entry) -> None:
        while len(self.images) < len(entry):
            item = self.canvas.create_image(0, 0, anchor="nw", state="hidden")
            # new pieces go right where the line is in the stacking order, not on top of
            # everything (the logo's lettering has to stay above its underline)
            self.canvas.tag_raise(item, self.line)
            self.images.append(item)
        for item, (photo, x0, y0) in zip(self.images, entry):
            self.canvas.coords(item, x0, y0)
            self.canvas.itemconfigure(item, image=photo, state="normal")
        for item in self.images[len(entry):]:
            self.canvas.itemconfigure(item, image="", state="hidden")
        self._shown = entry
        self.canvas.itemconfigure(self.line, state="hidden")

    def _hide_images(self) -> None:
        for item in self.images:
            self.canvas.itemconfigure(item, state="hidden")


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
        self.strokes: list[Stroke] = []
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

        # CTk has no hook for border_color changing, and mark_invalid / clear_invalid only ever
        # call configure. Wrapping it is how the pink error outline actually gets drawn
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
            self.kick(0.3)
        self.hovered = hovered
        self.safe_redraw()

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
        is_error = color == config.COLOR_ERROR
        if self.focused and self.focus_color and not is_error:
            color = self.focus_color
        elif self.hovered and self.hover_color and not is_error:
            color = self.hover_color
        if getattr(widget, "_state", "normal") == tk.DISABLED:
            color = mix(color, background_of(widget), 0.55)
        return color

    def _outline(self, width: int, height: int, scale: float):
        # room for the widest the wobble ever gets: a full kick on the outermost stroke.
        # Any less and the line runs off the canvas and gets clipped mid-wobble
        peak = self.base_amplitude * scale * (1 + KICK_GAIN)
        reach = peak * (1 + STROKE_SPREAD * (len(self.jitters) - 1))
        inset = self.line_width * scale / 2 + reach + 1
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
        self.canvas.itemconfigure("border_parts", state="hidden")  # CTk's own border, ours replaces it
        color = self.current_color()
        amplitude = self.amplitude(self.base_amplitude * scale)
        while len(self.strokes) < len(self.jitters):
            self.strokes.append(Stroke(self.canvas))
        still = self.settled()
        for index, (stroke, jitter) in enumerate(zip(self.strokes, self.jitters)):
            frame = (self.frame() + index) % BOIL_FRAMES
            shift = amplitude * STROKE_SPREAD * index
            coords = stroke_points(self._samples, jitter, amplitude + shift, frame, self.reveal)
            width = self.line_width * scale * (1 if index == 0 else 0.8)
            stroke.draw(coords, color, width, still)
            stroke.raise_()  # stay above anything CTk drew since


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
        # underline first so the lettering sits on top of it
        self._stroke = Stroke(self)
        self.create_image(0, 0, image=self._photo, anchor="nw")
        points = [((x - LOGO_CROP[0]) * self.k, (y - LOGO_CROP[1]) * self.k) for x, y in LOGO_UNDERLINE]
        self._samples = resample(points, 5 * scale)
        # straight version for when squiggles are off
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
        self._stroke.draw(coords, config.COLOR_ACCENT, LOGO_LINE_WIDTH * self.k,
                          self.drawable.settled())


class ArrowNote(tk.Canvas):
    """A handwritten note with an arrow curling up from it to whatever sits just to its left

    The arrow's tip is at the canvas's left edge, tip_y down, so place the canvas flush against
    the thing it points at. The whole note is one click target
    """

    TEXT_X = 50  # logical px; the arrow lives in the strip left of the text
    HEAD_AT = 0.75  # share of the draw-on spent on the shaft before the head goes on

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

        # a quadratic curve from beside the text up to the tip, bowing down on the way, so it
        # reads as a quick flick of the pen rather than a ruler line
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

        # barbs swing back off the direction the shaft arrives from; drawn as one stroke,
        # barb, tip, barb, the way a pen does it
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

    def draw_on(self, delay_ms: float = 0) -> None:
        self.drawable.draw_on(delay_ms)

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
    """An on/off switch drawn like the rest: a wobbly pill with a scribbled-in knob

    Tied to a BooleanVar both ways. Setting the variable from elsewhere (the View menu) slides
    the knob over too
    """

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
        # stacking order is creation order: fill under outline under knob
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
        # walk on a little past the start so the pen overlaps itself where it closes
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
        # a frame mid-slide is a one-off, so only a resting switch gets the smooth render
        still = drawable.settled() and p in (0.0, 1.0)
        amplitude = drawable.amplitude(0.6 * scale)
        middle = height / 2
        knob_radius = middle - 6 * scale
        left, right = middle, width - middle
        knob_x = left + (right - left) * p

        # the filled part of the track is one fat stroke from the left end to the knob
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

        # a ring as wide as its own radius is a solid disc, and Stroke draws that smoothly
        ring = []
        for i in range(19):
            angle = 2 * math.pi * i / 16  # 18 steps over 16ths: goes round once and a bit
            ring.append((knob_x + knob_radius / 2 * math.cos(angle),
                         middle + knob_radius / 2 * math.sin(angle)))
        knob = stroke_points(resample(ring, 2 * scale), self._knob_jitter, amplitude * 0.5,
                             frame, drawable.reveal)
        self._knob.draw(knob, mix(config.COLOR_TEXT_MUTED, config.COLOR_ACCENT, p),
                        knob_radius, still)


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

    # tkinter's Misc.config is bound to the original configure, point it at ours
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
        self._stroke = Stroke(self)
        self._ranges: list[tuple[float, float]] = []
        big = font_for(self, (config.FONT_HANDWRITTEN, self.BIG))
        small = font_for(self, (config.FONT_HANDWRITTEN, self.SMALL))
        self.baseline = big.metrics("ascent") + 4 * self.scale
        height = self.baseline + big.metrics("descent") + 16 * self.scale
        # sized for whichever tab is the big one, so the bar never resizes mid-switch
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
            # the spring overshoots past 1, but the canvas is only as tall as a BIG tab, so a
            # bigger font gets its top sliced off. The underline keeps the bounce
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
        resting = all(p in (0.0, 1.0) for p in self.progress)  # mid-switch counts as moving
        self._stroke.draw(coords, config.COLOR_LINE, 4 * self.scale,
                          resting and self.drawable.settled())


def hop(widget, base_y: float, height: float = 9) -> None:
    """Bounce a place()d CTk widget up and back to base_y, for hovering the role cards"""

    def step(t: float) -> None:
        widget.place(y=base_y - height * wobble(t, damping=4.5, frequency=1.4))

    Animator.of(widget).tween(700, step, lambda t: t, key=(id(widget), "hop"))


class PencilLoader(tk.Canvas):
    """The loading indicator: a pencil writes the message out, underlines it in cyan the way the
    logo is underlined, then the ink fades and it starts over

    show() packs it and starts the loop, hide() takes it away again. While it sits on a screen
    that isn't showing it only checks back now and then. With motion off it's drawn once,
    finished, with the pencil resting at the end of the line
    """

    # one lap, as shares of CYCLE_MS: write the words, hop down, underline, hold, fade
    WRITE_END = 0.42
    HOP_END = 0.5
    LINE_END = 0.74
    FADE_START = 0.86
    CYCLE_MS = 2600
    WORDLESS_CYCLE_MS = 1500
    IDLE_MS = 250  # how often a loader on a hidden screen checks whether it's back
    PENCIL = 44  # logical px from the lead tip to the end of the eraser
    PENCIL_HALF = 4.2
    PENCIL_ANGLE = 58  # degrees up from the line, leaning right like a right hand holds it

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
        # the fade mixes toward this, and mix() only reads #rrggbb, not names like gray86
        red, green, blue = (v // 256 for v in master.winfo_rgb(background_of(master)))
        self.bg = f"#{red:02x}{green:02x}{blue:02x}"
        text_font = font_for(master, font)
        self.text_width = text_font.measure(text) if text else 0
        self.text_height = text_font.metrics("linespace") if text else 0

        pencil_x = self.PENCIL * math.cos(math.radians(self.PENCIL_ANGLE)) * scale
        pencil_y = self.PENCIL * math.sin(math.radians(self.PENCIL_ANGLE)) * scale
        self.left = 8 * scale
        self.top = pencil_y + 4 * scale  # the pencil sticks up this far above the words
        self.line_y = self.top + self.text_height + (6 if text else 0) * scale
        self.line_length = max(self.text_width + 10 * scale, 70 * scale)
        width = self.left + self.line_length + pencil_x + 10 * scale
        height = self.line_y + 12 * scale
        super().__init__(master, width=width, height=height, bg=self.bg, highlightthickness=0,
                         bd=0)

        self._text = self.create_text(self.left, self.top, text=text, anchor="nw",
                                      font=text_font, fill=text_color)
        # the words are always all there; this sheet of background slides off them to the
        # right, which is what makes them look written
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
        self.bind("<Map>", lambda _e: self._kick_off(), add="+")
        self._draw(self.FADE_START, still=True)

    def cget(self, key):
        if key == "text":
            return self.text
        return super().cget(key)

    def set_text(self, text: str) -> None:
        """Change the message, for a long wait that goes through steps"""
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
        self._started = time.monotonic()  # write the new words from the start
        if not self.running:
            self._draw(self.FADE_START, still=True)

    @property
    def running(self) -> bool:
        return self._after is not None

    def show(self, **pack_options) -> None:
        pack_options.setdefault("pady", 8)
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
                if not self.text:  # nothing to write, so a lap is just the underline
                    phase = self.HOP_END + phase * (1 - self.HOP_END)
                self._draw(phase, still=False)
            self._after = self.after(FRAME_MS if showing else self.IDLE_MS, self._tick)
        except tk.TclError:  # torn down mid-frame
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
        """One frame. `phase` runs 0 to 1 over a lap"""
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

        # where the lead touches the paper
        end_x, end_y = (coords[-2], coords[-1]) if coords else (samples[0][0], samples[0][1])
        lift = 0.0
        if phase < self.WRITE_END and self.text:
            # small up-and-down loops across the letters, about one per letter
            loops = max(3, len(self.text))
            wiggle = math.sin(2 * math.pi * loops * written)
            tip = (reveal_x, self.top + self.text_height * (0.48 + 0.2 * wiggle))
        elif phase < self.HOP_END and self.text:
            # a quick hop from the end of the words back to the start of the line
            t = (phase - self.WRITE_END) / (self.HOP_END - self.WRITE_END)
            t = t * t * (3 - 2 * t)
            start = (self.left + self.text_width, self.top + self.text_height * 0.48)
            tip = (start[0] + (end_x - start[0]) * t, start[1] + (end_y - start[1]) * t)
            lift = math.sin(math.pi * t) * 12 * scale
        elif phase < self.FADE_START or not self.text:
            tip = (end_x, end_y)
        else:
            # the ink fades while the pencil drifts back to where the words start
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
        ux, uy = math.cos(radians), -math.sin(radians)  # along the pencil, tip to eraser
        vx, vy = -uy, ux  # across it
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
