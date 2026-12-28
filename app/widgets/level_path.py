import math
import random
import time
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

from app import config, settings
from app.widgets.bounce import bounce_out, hop_height
from app.widgets.sketch import (
    Animator, icon_image, Jitter, Stroke, _CanvasDrawable, background_of, font_for, mix, resample, scaling,
    stroke_points, svg_supported,
)

STEP_Y = 178
STEP_MAX = 270  # Short paths stretch this far
SWAY = 110  # Least side to side swing
SWAY_MAX = 230
NODE_R = 52
LIP = 15
HALO = 15  # Current level ring gap
TOP_PAD = 86
GATE_Y = 92  # Room for a section sign
GATE_H = 62
BOB_MS = 50
BOB_PX = 3
DROP = 70  # Coins fall in from here
DROP_MS = 620
DROP_GAP_MS = 55
HOP = 20
HOP_MS = 720
HOP_EVERY = 3.2  # Seconds between idle hops
CONFETTI = 34
CONFETTI_MS = 1300
CONFETTI_COLORS = (config.COLOR_TROPHY, config.COLOR_ACCENT, config.COLOR_ERROR,
                   config.COLOR_TEST, config.COLOR_FLASHCARDS)
PRACTICE_ICONS = {
    "concept": "bulb", "vocabulary": "letters", "formula": "root", "problems": "pencil",
    "graphing": "graph", "diagram": "nodes", "reading": "book", "events": "calendar",
    "experiment": "flask", "writing": "note", "research": "lens", "compare": "scales",
    "mistakes": "eraser", "recall": "cards", "review": "review", "test": "clipboard",
    "timed": "timer",
}
BADGE_R = 17  # Done tick on the coin
MODE_COLORS = {"flashcards": config.COLOR_FLASHCARDS, "learn": config.COLOR_LEARN,
               "test": config.COLOR_TEST}
DONE, CURRENT, LOCKED, GOAL = "done", "current", "locked", "goal"


@dataclass
class Level:
    title: str
    detail: str = ""
    mode: str = "flashcards"
    state: str = LOCKED
    section: tuple[str, str] | None = None  # Sign above this level
    practice: str = "concept"


# Smooth hand-cut coin, cached
def coin_image(canvas, radius: float, lip: float, face: str, under: str) -> tk.PhotoImage:
    cache = canvas._root().__dict__.setdefault("_coin_cache", {})
    key = (round(radius), round(lip), face, under)
    if key in cache:
        return cache[key]
    pad = 4
    cx, cy = radius + pad, radius + pad
    rng = random.Random(7)
    wobble = [rng.uniform(-0.012, 0.012) * radius for _ in range(14)]

    # Closed curve, slightly off round
    def blob(r: float, dy: float = 0) -> str:
        count = len(wobble)
        spots = [(cx + (r + wobble[i]) * math.cos(2 * math.pi * i / count),
                  cy + dy + (r + wobble[i]) * math.sin(2 * math.pi * i / count))
                 for i in range(count)]
        path = f"M {spots[0][0]:.2f} {spots[0][1]:.2f}"
        for i in range(count):
            a, b, c, d = (spots[(i + k) % count] for k in (-1, 0, 1, 2))
            path += (f" C {b[0] + (c[0] - a[0]) / 6:.2f} {b[1] + (c[1] - a[1]) / 6:.2f}"
                     f" {c[0] - (d[0] - b[0]) / 6:.2f} {c[1] - (d[1] - b[1]) / 6:.2f}"
                     f" {c[0]:.2f} {c[1]:.2f}")
        return path + " Z"

    dark = mix(under, config.COLOR_BG, 0.45)
    shine = mix(face, "#ffffff", 0.5)
    rim = mix(face, "#ffffff", 0.16)
    line = max(1.6, radius * 0.045)
    r = radius - line

    def arc(size: float, start: float, end: float) -> str:
        a, b = math.radians(start), math.radians(end)
        return (f"M {cx + size * math.cos(a):.2f} {cy + size * math.sin(a):.2f} A {size:.2f} "
                f"{size:.2f} 0 0 1 {cx + size * math.cos(b):.2f} {cy + size * math.sin(b):.2f}")

    side = f"M {cx - r:.2f} {cy:.2f} V {cy + lip:.2f} H {cx + r:.2f} V {cy:.2f} Z"
    width, height = round(2 * cx), round(2 * cy + lip)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
           f'<path d="{blob(r, lip)}" fill="{under}" stroke="{dark}" stroke-width="{line:.1f}"/>'
           f'<path d="{side}" fill="{under}"/>'
           f'<path d="M {cx - r:.2f} {cy:.2f} V {cy + lip:.2f} M {cx + r:.2f} {cy:.2f} '
           f'V {cy + lip:.2f}" stroke="{dark}" stroke-width="{line:.1f}"/>'
           f'<path d="{blob(r)}" fill="{face}" stroke="{dark}" stroke-width="{line:.1f}"/>'
           f'<path d="{blob(r * 0.8)}" fill="none" stroke="{rim}" stroke-width="{line * 1.3:.1f}"/>'
           f'<path d="{arc(r * 0.8, 200, 250)} {arc(r * 0.8, 262, 272)}" fill="none" '
           f'stroke="{shine}" stroke-width="{line * 1.9:.1f}" stroke-linecap="round"/></svg>')
    photo = tk.PhotoImage(master=canvas._root(), format="svg", data=svg)
    if len(cache) > 60:
        cache.clear()
    cache[key] = photo
    return photo


class _Node:
    def __init__(self, canvas: tk.Canvas) -> None:
        self.halo = Stroke(canvas)
        self.jitter = Jitter()
        self.icon_item: int | None = None
        self.tick_item: int | None = None


# Hand-drawn Duolingo-style level path
class LevelPath(tk.Canvas):

    def __init__(self, master, on_open: Callable[[int], None]) -> None:
        self.scale = scaling(master)
        super().__init__(master, bg=background_of(master), highlightthickness=0, bd=0,
                         height=200 * self.scale)
        self.on_open = on_open
        self.levels: list[Level] = []
        self._nodes: list[_Node] = []
        self._trail_done = Stroke(self)
        self._trail_left = Stroke(self)
        self._trail_jitter = Jitter()
        self._bubble = Stroke(self)
        self._bubble_jitter = Jitter()
        self._fills: list[int] = []
        self._texts: list[int] = []
        self._bob = 0
        self._bob_after: str | None = None
        self._tops: list[float] = []  # Level centres
        self._lift: dict[int, float] = {}  # Coin height above its spot
        self._hopped = time.monotonic()
        self.gates: list[tuple[int, float]] = []  # First level, sign top
        self.view_height = 0
        self.drawable = _CanvasDrawable(self, self._redraw, amplitude=0.8)
        self.bind("<Configure>", lambda _e: self._layout(), add="+")
        self.bind("<Destroy>", lambda _e: self._stop_bob(), add="+")

    def set_levels(self, levels: list[Level]) -> None:
        self.levels = levels
        while len(self._nodes) < len(levels):
            self._nodes.append(_Node(self))
        self._measure()
        self._layout()

    # Stretch short paths
    def fit_height(self, pixels: int) -> None:
        if abs(pixels - self.view_height) > 4:
            self.view_height = pixels
            if self.levels:
                self._measure()
                self._layout()

    def _measure(self) -> None:
        s = self.scale
        signs = sum(1 for level in self.levels if level.section)
        gaps = max(1, len(self.levels) - 1)
        fixed = TOP_PAD * 2 + NODE_R * 2 + LIP + GATE_Y * signs
        step = max(STEP_Y, min(STEP_MAX, (self.view_height / s - fixed) / gaps))
        y = TOP_PAD + NODE_R
        self._tops, self.gates = [], []
        for index, level in enumerate(self.levels):
            if index:
                y += step
            if level.section:
                y += GATE_Y
                self.gates.append((index, (y - NODE_R - HALO - GATE_Y + 2) * s))
            self._tops.append(y * s)
        self.configure(height=max((y + NODE_R + LIP + TOP_PAD) * s, self.view_height - 4))

    def center(self, index: int) -> tuple[float, float]:
        s = self.scale
        width = max(self.winfo_width(), 400 * s)
        sway = max(SWAY * s, min(SWAY_MAX * s, width * 0.2))
        return width / 2 + sway * math.sin(index * 1.1), self._tops[index]

    def _all_done(self) -> bool:
        return all(lv.state == DONE for lv in self.levels[:-1])

    def _colors(self, level: Level) -> tuple[str, str, str]:
        if level.state == GOAL:
            if self._all_done():
                return config.COLOR_TROPHY, mix(config.COLOR_TROPHY, config.COLOR_BG, 0.45), \
                    config.COLOR_ON_ACCENT
            face = mix(config.COLOR_TROPHY, config.COLOR_BLUE_LIGHT, 0.55)
            return face, mix(face, config.COLOR_BG, 0.45), config.COLOR_TROPHY
        if level.state == LOCKED:
            # Dimmed coin for locked levels
            face = mix(MODE_COLORS.get(level.mode, config.COLOR_ACCENT),
                       config.COLOR_BLUE_LIGHT, 0.66)
            return face, mix(face, config.COLOR_BG, 0.45), config.COLOR_TEXT
        face = MODE_COLORS.get(level.mode, config.COLOR_ACCENT)
        return face, mix(face, config.COLOR_BG, 0.5), config.COLOR_ON_ACCENT

    def _icon_name(self, level: Level) -> str:
        if level.state == GOAL:
            return "trophy"
        return PRACTICE_ICONS.get(level.practice, "bulb")

    def _badge(self, x: float, y: float) -> tuple[float, float]:
        return x + NODE_R * 0.72 * self.scale, y + NODE_R * 0.72 * self.scale

    def _current(self) -> int | None:
        return next((i for i, lv in enumerate(self.levels) if lv.state == CURRENT), None)

    # Text and fills only
    def _layout(self) -> None:
        for item in self._fills + self._texts:
            self.delete(item)
        self._fills, self._texts = [], []
        self._bob = 0
        self._lift = {}
        s = self.scale
        width = max(self.winfo_width(), 400 * s)
        title_font = font_for(self, (config.FONT_SANS_BOLD, 19, "bold"))
        small_font = font_for(self, config.FONT_BODY)
        solid = svg_supported(self)
        r, lip = NODE_R * s, LIP * s
        for index, level in enumerate(self.levels):
            x, y = self.center(index)
            face, under, _icon = self._colors(level)
            tag = f"level{index}"
            coin = f"coin{index}"
            if solid:
                self._fills.append(self.create_image(
                    x - r - 4, y - r - 4, anchor="nw", tags=(tag, coin),
                    image=coin_image(self, r, lip, face, under)))
            else:
                for drop, color in ((lip, under), (0, face)):
                    self._fills.append(self.create_oval(x - r, y - r + drop, x + r, y + r + drop,
                                                        fill=color, outline="", tags=(tag, coin)))
            if level.state == DONE:
                bx, by, br = *self._badge(x, y), BADGE_R * s
                gold = config.COLOR_TROPHY
                spot = {"tags": (tag, coin, "badge")}
                self._fills.append(self.create_image(
                    bx - br - 4, by - br - 4, anchor="nw", **spot,
                    image=coin_image(self, br, 4 * s, gold, mix(gold, config.COLOR_BG, 0.45)))
                    if solid else self.create_oval(bx - br, by - br, bx + br, by + br, fill=gold,
                                                   outline="", **spot))
            # Text on the open side
            right = math.sin(index * 1.1) <= 0
            tx = x + (r + (HALO + 14) * s) * (1 if right else -1)
            color = config.COLOR_TEXT_MUTED if level.state == LOCKED else config.COLOR_TEXT
            room = max(120 * s, (width - tx if right else tx) - 18 * s)
            title = self.create_text(tx, y + 2 * s, text=level.title, fill=color,
                                     anchor="sw" if right else "se", font=title_font,
                                     width=room, justify="left" if right else "right",
                                     tags=(tag,))
            detail = self.create_text(tx, y + 7 * s, text=level.detail, font=small_font,
                                      anchor="nw" if right else "ne", tags=(tag,),
                                      fill=config.COLOR_TEXT_MUTED)
            # Centre long titles
            tall = self.bbox(title)[3] - self.bbox(title)[1] - 26 * s
            if tall > 8 * s:
                for item in (title, detail):
                    self.move(item, 0, tall / 2)
            self._texts += [title, detail]
            if level.state != LOCKED or index == 0:
                self.tag_bind(tag, "<ButtonPress-1>", lambda _e, i=index: self._press(i, True))
                self.tag_bind(tag, "<ButtonRelease-1>", lambda _e, i=index: self._click(i))
                self.tag_bind(tag, "<Enter>", lambda _e: self.configure(cursor="hand2"))
                self.tag_bind(tag, "<Leave>", lambda _e: self.configure(cursor=""))
        self._layout_gates()
        self._layout_bubble()
        self.drawable.safe_redraw()
        self._start_bob()

    # Section signs across the trail
    def _layout_gates(self) -> None:
        s = self.scale
        width = max(self.winfo_width(), 400 * s)
        big = font_for(self, config.FONT_CARD_TITLE)
        small = font_for(self, config.FONT_BODY)
        face = config.COLOR_BLUE_LIGHT
        for index, top in self.gates:
            title, detail = self.levels[index].section
            x0, x1, h = 10 * s, width - 14 * s, GATE_H * s
            for drop, color in ((6 * s, mix(face, config.COLOR_BG, 0.5)), (0, face)):
                k = 18 * s
                y0, y1 = top + drop, top + h + drop
                self._fills.append(self.create_polygon(
                    x0 + k, y0, x0 + k, y0, x1 - k, y0, x1 - k, y0, x1, y0, x1, y0 + k, x1, y0 + k,
                    x1, y1 - k, x1, y1 - k, x1, y1, x1 - k, y1, x1 - k, y1, x0 + k, y1, x0 + k, y1,
                    x0, y1, x0, y1 - k, x0, y1 - k, x0, y0 + k, x0, y0 + k, x0, y0,
                    fill=color, outline="", smooth=True))
            self._texts.append(self.create_text(x0 + 22 * s, top + h / 2, text=title, anchor="w",
                                                font=big, fill=config.COLOR_TEXT))
            self._texts.append(self.create_text(x1 - 22 * s, top + h / 2, text=detail, anchor="e",
                                                font=small, fill=config.COLOR_ACCENT_SOFT))

    # Coin sinks while held
    def _press(self, index: int, down: bool) -> None:
        shift = LIP * 0.5 * self.scale
        if down != (getattr(self, "_held", None) == index):
            self._held = index if down else None
            self.move(f"coin{index}", 0, shift if down else -shift)

    def _set_lift(self, index: int, lift: float) -> None:
        change = round(lift) - self._lift.get(index, 0)
        if change and index < len(self.levels):
            self._lift[index] = round(lift)
            self.move(f"coin{index}", 0, -change)

    # Coins near this level fall into place
    def drop_in(self, around: int) -> None:
        if not settings.current.animations:
            return
        first = max(0, around - 3)
        for order, index in enumerate(range(first, min(len(self.levels), first + 8))):
            self._set_lift(index, DROP * self.scale)
            Animator.of(self).tween(
                DROP_MS, lambda t, i=index: self._set_lift(i, DROP * self.scale * (1 - t)),
                bounce_out, delay_ms=120 + order * DROP_GAP_MS, key=(id(self), "coin", index))

    def hop(self, index: int, height: float = HOP) -> None:
        self._hopped = time.monotonic()
        if settings.current.animations and index < len(self.levels):
            Animator.of(self).tween(
                HOP_MS, lambda t: self._set_lift(index, height * self.scale * hop_height(t)),
                lambda t: t, key=(id(self), "coin", index))

    # Finished level hops and throws confetti
    def celebrate(self, index: int) -> None:
        if not settings.current.animations or index >= len(self.levels):
            return
        self.hop(index, HOP * 2)
        s = self.scale
        x, y = self.center(index)
        bits = []
        for number in range(CONFETTI):
            angle = math.radians(random.uniform(200, 340))
            speed = random.uniform(260, 620) * s
            size = random.uniform(7, 12) * s
            item = self.create_polygon(0, 0, 0, 0, 0, 0, outline="", tags=("confetti",),
                                       fill=CONFETTI_COLORS[number % len(CONFETTI_COLORS)])
            bits.append((item, math.cos(angle) * speed, math.sin(angle) * speed, size,
                         random.uniform(-9, 9)))

        def step(t: float) -> None:
            seconds = t * CONFETTI_MS / 1000
            for item, vx, vy, size, spin in bits:
                cx = x + vx * seconds
                cy = y + vy * seconds + 560 * s * seconds * seconds
                r = size * min(1.0, (1 - t) * 3)  # Shrink away at the end
                turn = spin * seconds
                self.coords(item, *(c for k in range(4) for c in (
                    cx + r * math.cos(turn + k * math.pi / 2),
                    cy + r * 0.6 * math.sin(turn + k * math.pi / 2))))
            self.tag_raise("confetti")

        Animator.of(self).tween(CONFETTI_MS, step, lambda t: t,
                                done=lambda: [self.delete(bit[0]) for bit in bits])

    def _click(self, index: int) -> None:
        if getattr(self, "_held", None) != index:
            return
        self._press(index, False)
        x, y = self.center(index)
        r = 90 * self.scale
        # Grow page from this coin
        self.winfo_toplevel()._clicked_card = (
            time.monotonic(), self.winfo_rootx() + x - r, self.winfo_rooty() + y - r, 2 * r, 2 * r)
        self.on_open(index)

    def _layout_bubble(self) -> None:
        current = self._current()
        if current is None:
            return
        s = self.scale
        x, y = self.center(current)
        face = self._colors(self.levels[current])[0]
        cy = y - (NODE_R + HALO + 26) * s
        tag = f"level{current}"
        text = self.create_text(x, cy, text="START", fill=mix(face, config.COLOR_BG, 0.35),
                                font=font_for(self, (config.FONT_SANS_BOLD, 16, "bold")),
                                tags=("bubble", tag))
        x0, y0, x1, y1 = self.bbox(text)
        pad_x, pad_y = 14 * s, 7 * s
        self._bubble_box = (x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y)
        self._fills.append(self.create_polygon(*self._bubble_points(smooth_only=True),
                                               fill=config.COLOR_TEXT, outline="", smooth=True,
                                               tags=("bubble", tag)))
        self._texts.append(text)

    # Rounded box with a tail
    def _bubble_points(self, smooth_only: bool = False) -> list[float]:
        s = self.scale
        x0, y0, x1, y1 = self._bubble_box
        y0, y1 = y0 + self._bob, y1 + self._bob
        mid, tail, k = (x0 + x1) / 2, 8 * s, 8 * s
        path = [(x0 + k, y0), (x1 - k, y0), (x1, y0), (x1, y0 + k), (x1, y1 - k), (x1, y1),
                (x1 - k, y1), (mid + tail, y1), (mid, y1 + tail), (mid - tail, y1),
                (x0 + k, y1), (x0, y1), (x0, y1 - k), (x0, y0 + k), (x0, y0), (x0 + k, y0)]
        if smooth_only:
            return [c for p in path for c in p]
        return path

    def _redraw(self) -> None:
        if not self.levels or self.winfo_width() < 50:
            return
        s = self.scale
        still = self.drawable.settled()
        frame = self.drawable.frame()
        amplitude = self.drawable.amplitude(0.8 * s)
        reveal = self.drawable.reveal
        # Trail through every node
        centers = [self.center(i) for i in range(len(self.levels))]
        reached = max((i for i, lv in enumerate(self.levels) if lv.state in (DONE, CURRENT)),
                      default=0)
        for stroke, part, color in ((self._trail_done, centers[:reached + 1], config.COLOR_ACCENT),
                                    (self._trail_left, centers[reached:], config.COLOR_BLUE_HOVER)):
            if len(part) < 2:
                stroke.draw([], color, 0, still)
                continue
            samples = resample(_curve(part), 6 * s)
            coords = stroke_points(samples, self._trail_jitter, amplitude, frame, reveal)
            stroke.draw(coords, color, 9 * s, still)
        self.tag_lower(self._trail_left.line)
        self.tag_lower(self._trail_done.line)
        for item in self._fills:
            self.tag_raise(item)
        r, lip = NODE_R * s, LIP * s

        def arc(cx, cy, radius, start, sweep):
            steps = max(4, int(abs(sweep) / 6))
            return resample([(cx + radius * math.cos(math.radians(start + sweep * i / steps)),
                              cy + radius * math.sin(math.radians(start + sweep * i / steps)))
                             for i in range(steps + 1)], 4 * s)

        def draw(stroke, node, points, color, width, jitter=None, wobble=1.0):
            stroke.draw(stroke_points(points, jitter or node.jitter, amplitude * wobble, frame,
                                      reveal), color, width, still)
            stroke.raise_()

        for number, ((x, y), level, node) in enumerate(zip(centers, self.levels, self._nodes)):
            top = y - self._lift.get(number, 0)
            face, _under, icon_color = self._colors(level)
            if level.state == CURRENT:
                draw(node.halo, node, arc(x, y + lip / 2, r + HALO * s, -90, 360), face, 6 * s)
            else:
                node.halo.draw([], face, 0, still)
            # Icon on 20 unit grid
            unit = r * 0.82 / 20 * 2
            ox, oy = x - 10 * unit, top - 10 * unit
            # Tint under ink
            tint = mix(face, icon_color if level.state in (LOCKED, GOAL) else "#ffffff",
                       0.55 if level.state == LOCKED else 0.6)
            box = 24 * unit
            photo = icon_image(self, self._icon_name(level), tint, box, unit, 2 * unit, 1.5)
            if node.icon_item is None:
                node.icon_item = self.create_image(0, 0, anchor="nw")
            self.coords(node.icon_item, ox - 2 * unit, oy - 2 * unit)
            self.itemconfigure(node.icon_item, image=photo, state="normal",
                               tags=(f"level{number}", f"coin{number}"))
            self.tag_raise(node.icon_item)
            self._draw_tick(node, number, x, top)
        for node in self._nodes[len(self.levels):]:
            node.halo.draw([], config.COLOR_BG, 0, still)
            if node.icon_item is not None:
                self.itemconfigure(node.icon_item, state="hidden")
            if node.tick_item is not None:
                self.itemconfigure(node.tick_item, state="hidden")
        current = self._current()
        if current is not None and hasattr(self, "_bubble_box"):
            face = self._colors(self.levels[current])[0]
            pts = resample(self._bubble_points(), 4 * s)
            self._bubble.draw(stroke_points(pts, self._bubble_jitter, amplitude * 0.6, frame,
                                            reveal), face, 2.5 * s, still)
            self._bubble.raise_()
            self._tag_bubble()
        else:
            self._bubble.draw([], config.COLOR_BG, 0, still)
        for item in self._texts:
            self.tag_raise(item)

    # Tick over the practice icon
    def _draw_tick(self, node: _Node, number: int, x: float, y: float) -> None:
        if self.levels[number].state != DONE:
            if node.tick_item is not None:
                self.itemconfigure(node.tick_item, state="hidden")
            return
        self.tag_raise(f"badge&&level{number}")
        unit = BADGE_R * 1.3 / 20 * self.scale
        bx, by = self._badge(x, y)
        photo = icon_image(self, "check", config.COLOR_TROPHY, 24 * unit, unit, 2 * unit, 2.6)
        if node.tick_item is None:
            node.tick_item = self.create_image(0, 0, anchor="nw")
        self.coords(node.tick_item, bx - 12 * unit, by - 12 * unit)
        self.itemconfigure(node.tick_item, image=photo, state="normal",
                           tags=(f"level{number}", f"coin{number}"))
        self.tag_raise(node.tick_item)

    # Bobbing bubble, moves items only
    def _tag_bubble(self) -> None:
        for item in (self._bubble.line, *self._bubble.images):
            self.addtag_withtag("bubble", item)

    def _start_bob(self) -> None:
        if self._bob_after is None and self._current() is not None:
            self._bob_after = self.after(BOB_MS, self._bob_tick)

    def _stop_bob(self) -> None:
        if self._bob_after is not None:
            try:
                self.after_cancel(self._bob_after)
            except tk.TclError:
                pass
            self._bob_after = None

    def _bob_tick(self) -> None:
        self._bob_after = None
        if self._current() is None:
            return
        if not self.winfo_ismapped():
            self._bob_after = self.after(400, self._bob_tick)  # Wait while hidden
            return
        if time.monotonic() - self._hopped > HOP_EVERY:
            self.hop(self._current())
        wanted = round(-BOB_PX * self.scale * (0.5 + 0.5 * math.sin(time.monotonic() * 4)))
        if wanted != self._bob:
            self._tag_bubble()
            self.move("bubble", 0, wanted - self._bob)
            self._bob = wanted
        self._bob_after = self.after(BOB_MS, self._bob_tick)


# Smooth curve through centres
def _curve(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = []
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        for step in range(8):
            t = step / 8
            # Ease across, straight down
            k = (1 - math.cos(math.pi * t)) / 2
            out.append((ax + (bx - ax) * k, ay + (by - ay) * t))
    out.append(points[-1])
    return out
