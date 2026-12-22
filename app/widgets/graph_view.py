import math
import tkinter as tk

import customtkinter as ctk

from app import config
from app.widgets import ui
from app.mathtext import symbols
from app.graphing import (
    Diagram, DiagramNode, Figure, Graph, fit_y, format_number, nice_step, parse_diagram,
    parse_figure, parse_graph,
)
from app.widgets.sketch import font_for, mix, sketch_slider

CURVE_COLORS = (config.COLOR_ACCENT, config.COLOR_ERROR, "#ffd166", "#7ee081", "#b39dfa",
                "#ff9f43")
NODE_COLORS = {"accent": config.COLOR_ACCENT, "pink": config.COLOR_ERROR, "yellow": "#ffd166",
               "green": "#7ee081", "muted": config.COLOR_TEXT_MUTED}
GRAPH_HEIGHT = 260
DIAGRAM_HEIGHT = 280
SAMPLE_PX = 2
HOVER_PX = 36
ZOOM_STEP = 1.25
FAR = 1e5  # Clamp far coordinates


def _small_font(widget):
    return font_for(widget, config.FONT_SMALL)


class GraphView(ctk.CTkFrame):
    def __init__(self, master, graph: Graph | str, height: int = GRAPH_HEIGHT) -> None:
        super().__init__(master, fg_color=config.COLOR_SURFACE, corner_radius=14)
        self.graph = parse_graph(graph) if isinstance(graph, str) else graph
        self.home_x = self.graph.x_range
        self.home_y = self.graph.y_range or fit_y(self.graph, self.home_x)
        self.x_range = self.home_x
        self.y_range = self.home_y
        self._drag: tuple[int, int, tuple[float, float], tuple[float, float]] | None = None
        self._hover: tuple[int, int] | None = None
        self._redraw_pending = False

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=12, pady=(8, 0))
        if self.graph.title:
            ctk.CTkLabel(top, text=self.graph.title, font=(config.FONT_SANS_BOLD, 13, "bold"),
                         text_color=config.COLOR_TEXT).pack(side="left")
        for text, command in (("Reset", self.reset), ("−", lambda: self.zoom(ZOOM_STEP)),
                              ("+", lambda: self.zoom(1 / ZOOM_STEP))):
            ctk.CTkButton(top, text=text, command=command, width=28 if len(text) == 1 else 50,
                          height=24, font=config.FONT_SMALL, fg_color="transparent",
                          hover_color=config.COLOR_HOVER, text_color=config.COLOR_ACCENT_SOFT,
                          corner_radius=8).pack(side="right")

        self.canvas = tk.Canvas(self, height=height, bg=config.COLOR_SURFACE,
                                highlightthickness=0, bd=0, cursor="fleur")
        self.canvas.pack(fill="x", padx=8, pady=(4, 0))

        legend = ctk.CTkFrame(self, fg_color="transparent")
        if len(self.graph.curves) > 1 or any(not c.vertical for c in self.graph.curves[:1]):
            legend.pack(fill="x", padx=12)
        for index, curve in enumerate(self.graph.curves):
            ctk.CTkLabel(legend, text=f"━ {symbols(curve.label)}", font=config.FONT_SMALL,
                         text_color=CURVE_COLORS[index % len(CURVE_COLORS)]).pack(
                side="left", padx=(0, 12))

        self.slider_values: dict[str, ctk.CTkLabel] = {}
        self.sliders: dict[str, ctk.CTkSlider] = {}
        for slider in self.graph.sliders:
            row = ctk.CTkFrame(self, fg_color="transparent")
            row.pack(fill="x", padx=12, pady=(2, 0))
            ctk.CTkLabel(row, text=slider.name, width=18, font=(config.FONT_SANS_ITALIC, 13),
                         text_color=config.COLOR_TEXT).pack(side="left")
            step = slider.step or nice_step(slider.high - slider.low, 60)
            steps = round((slider.high - slider.low) / step)
            widget = ctk.CTkSlider(
                row, from_=slider.low, to=slider.high, number_of_steps=max(1, steps),
                button_color=config.COLOR_ACCENT, button_hover_color=config.COLOR_ACCENT_SOFT,
                progress_color=config.COLOR_ACCENT_HOVER, fg_color=config.COLOR_SURFACE_ALT,
                command=lambda value, s=slider: self.set_slider(s.name, value),
            )
            widget.set(slider.value)
            sketch_slider(widget)
            widget.pack(side="left", fill="x", expand=True, padx=8)
            value = ctk.CTkLabel(row, text=format_number(slider.value), width=44,
                                 font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED)
            value.pack(side="left")
            self.sliders[slider.name] = widget
            self.slider_values[slider.name] = value

        hint = "Drag to move  |  Ctrl+scroll to zoom  |  double-click to reset"
        if self.graph.problems:
            hint = "Couldn't draw: " + "; ".join(self.graph.problems[:2])
        # Plain label wraps errors
        make = ctk.CTkLabel if self.graph.problems else ui.SplitLabel
        self.hint = make(self, text=hint, font=config.FONT_SMALL, wraplength=520,
                                 justify="left",
                                 text_color=config.COLOR_ERROR if self.graph.problems
                                 else config.COLOR_TEXT_MUTED)
        self.hint.pack(anchor="w", padx=12, pady=(2, 8))

        self.canvas.bind("<Configure>", lambda _e: self.redraw(), add="+")
        self.canvas.bind("<ButtonPress-1>", self._press, add="+")
        self.canvas.bind("<B1-Motion>", self._move, add="+")
        self.canvas.bind("<ButtonRelease-1>", lambda _e: self._end_drag(), add="+")
        self.canvas.bind("<Double-Button-1>", lambda _e: self.reset(), add="+")
        self.canvas.bind("<Motion>", self._hover_at, add="+")
        self.canvas.bind("<Leave>", lambda _e: self._hover_at(None), add="+")
        self.canvas.bind("<Control-MouseWheel>", self._wheel, add="+")

    def set_slider(self, name: str, value: float) -> None:
        for slider in self.graph.sliders:
            if slider.name == name:
                slider.value = float(value)
                self.slider_values[name].configure(text=format_number(slider.value))
        self.redraw()

    def zoom(self, factor: float, around: tuple[float, float] | None = None) -> None:
        cx, cy = around or ((self.x_range[0] + self.x_range[1]) / 2,
                            (self.y_range[0] + self.y_range[1]) / 2)
        x0, x1 = self.x_range
        y0, y1 = self.y_range
        if (x1 - x0) * factor < 1e-6 or (x1 - x0) * factor > 1e6:
            return
        self.x_range = (cx + (x0 - cx) * factor, cx + (x1 - cx) * factor)
        self.y_range = (cy + (y0 - cy) * factor, cy + (y1 - cy) * factor)
        self.redraw()

    def reset(self) -> None:
        self.x_range, self.y_range = self.home_x, self.home_y
        self.redraw()

    def _press(self, event) -> None:
        self._drag = (event.x, event.y, self.x_range, self.y_range)

    def _move(self, event) -> None:
        if self._drag is None:
            return
        start_x, start_y, (x0, x1), (y0, y1) = self._drag
        width, height = self._size()
        dx = (event.x - start_x) / width * (x1 - x0)
        dy = (event.y - start_y) / height * (y1 - y0)
        self.x_range = (x0 - dx, x1 - dx)
        self.y_range = (y0 + dy, y1 + dy)
        self._hover = None
        self.redraw()

    def _end_drag(self) -> None:
        self._drag = None

    def _wheel(self, event) -> str:
        factor = 1 / ZOOM_STEP if event.delta > 0 else ZOOM_STEP
        self.zoom(factor, (self._to_x(event.x), self._to_y(event.y)))
        return "break"  # Stop page scroll

    def _hover_at(self, event) -> None:
        self._hover = None if event is None else (event.x, event.y)
        self.redraw()

    def _size(self) -> tuple[int, int]:
        return max(2, self.canvas.winfo_width()), max(2, self.canvas.winfo_height())

    def _px(self, x: float) -> float:
        width, _ = self._size()
        x0, x1 = self.x_range
        return (x - x0) / (x1 - x0) * width

    def _py(self, y: float) -> float:
        _, height = self._size()
        y0, y1 = self.y_range
        return height - (y - y0) / (y1 - y0) * height

    def _to_x(self, px: float) -> float:
        width, _ = self._size()
        x0, x1 = self.x_range
        return x0 + px / width * (x1 - x0)

    def _to_y(self, py: float) -> float:
        _, height = self._size()
        y0, y1 = self.y_range
        return y0 + (height - py) / height * (y1 - y0)

    def redraw(self) -> None:
        # Redraw once per idle
        if not self._redraw_pending:
            self._redraw_pending = True
            self.after_idle(self._paint)

    def _paint(self) -> None:
        self._redraw_pending = False
        if not self.canvas.winfo_exists():
            return
        canvas = self.canvas
        canvas.delete("all")
        width, height = self._size()
        font = _small_font(canvas)
        grid = mix(config.COLOR_SURFACE, config.COLOR_BORDER, 0.45)
        axis = config.COLOR_TEXT_MUTED

        x_step = nice_step(self.x_range[1] - self.x_range[0], max(4, width // 70))
        y_step = nice_step(self.y_range[1] - self.y_range[0], max(3, height // 45))
        zero_x = min(max(self._px(0), 0), width)
        zero_y = min(max(self._py(0), 0), height)
        # Pin labels to axis
        label_y = min(max(zero_y + 4, 2), height - 16)
        label_x = min(max(zero_x - 4, 26), width - 2)

        first = math.ceil(self.x_range[0] / x_step)
        for index in range(first, first + 200):
            x = index * x_step
            if x > self.x_range[1]:
                break
            px = self._px(x)
            canvas.create_line(px, 0, px, height, fill=grid)
            if abs(x) > x_step / 2 and 12 < px < width - 12:
                canvas.create_text(px, label_y, text=format_number(x), fill=axis, font=font,
                                   anchor="n")
        first = math.ceil(self.y_range[0] / y_step)
        for index in range(first, first + 200):
            y = index * y_step
            if y > self.y_range[1]:
                break
            py = self._py(y)
            canvas.create_line(0, py, width, py, fill=grid)
            if abs(y) > y_step / 2 and 8 < py < height - 8:
                canvas.create_text(label_x, py, text=format_number(y), fill=axis, font=font,
                                   anchor="e")
        if 0 <= self._px(0) <= width:
            canvas.create_line(zero_x, 0, zero_x, height, fill=axis, width=1.4)
        if 0 <= self._py(0) <= height:
            canvas.create_line(0, zero_y, width, zero_y, fill=axis, width=1.4)

        values = self.graph.values()
        for index, curve in enumerate(self.graph.curves):
            color = CURVE_COLORS[index % len(CURVE_COLORS)]
            if curve.vertical:
                at = curve.expression(values)
                if at is not None:
                    px = self._px(at)
                    canvas.create_line(px, 0, px, height, fill=color, width=2, dash=(6, 4))
                continue
            for piece in self._pieces(curve, values, width, height):
                if len(piece) >= 4:
                    canvas.create_line(*piece, fill=color, width=2.4, capstyle="round",
                                       joinstyle="round")

        for point in self.graph.points:
            x, y = point.x(values), point.y(values)
            if x is None or y is None:
                continue
            px, py = self._px(x), self._py(y)
            canvas.create_oval(px - 4.5, py - 4.5, px + 4.5, py + 4.5, fill=config.COLOR_TEXT,
                               outline=config.COLOR_SURFACE, width=2)
            label = f"{point.label} " if point.label else ""
            canvas.create_text(px + 8, py - 8, anchor="sw", fill=config.COLOR_TEXT, font=font,
                               text=f"{label}({format_number(x)}, {format_number(y)})")

        if self._hover is not None and self._drag is None:
            self._draw_hover(values, font)

    # Split curve at gaps
    def _pieces(self, curve, values, width, height) -> list[list[float]]:
        pieces: list[list[float]] = []
        current: list[float] = []
        previous: float | None = None
        for px in range(0, width + SAMPLE_PX, SAMPLE_PX):
            y = curve.expression({**values, "x": self._to_x(px)})
            if y is None:
                previous = None
                if current:
                    pieces.append(current)
                    current = []
                continue
            py = self._py(y)
            # Don't join asymptotes
            if previous is not None and abs(py - previous) > height * 3:
                pieces.append(current)
                current = []
            current.extend((px, max(-FAR, min(FAR, py))))
            previous = py
        if current:
            pieces.append(current)
        return pieces

    def _draw_hover(self, values, font) -> None:
        mx, my = self._hover
        x = self._to_x(mx)
        best: tuple[float, float, str] | None = None
        for index, curve in enumerate(self.graph.curves):
            if curve.vertical:
                continue
            y = curve.expression({**values, "x": x})
            if y is None:
                continue
            distance = abs(self._py(y) - my)
            if distance < HOVER_PX and (best is None or distance < best[0]):
                best = (distance, y, CURVE_COLORS[index % len(CURVE_COLORS)])
        if best is None:
            return
        _, y, color = best
        px, py = self._px(x), self._py(y)
        self.canvas.create_line(px, py, px, self._py(0), fill=color, dash=(2, 3))
        self.canvas.create_oval(px - 5, py - 5, px + 5, py + 5, outline=color, width=2,
                                fill=config.COLOR_SURFACE)
        text = f"({format_number(round(x, 2))}, {format_number(round(y, 2))})"
        width, _ = self._size()
        anchor = "se" if px > width - 110 else "sw"
        item = self.canvas.create_text(px + (-10 if anchor == "se" else 10), py - 8, text=text,
                                       anchor=anchor, fill=color, font=font)
        box = self.canvas.bbox(item)
        if box:
            back = self.canvas.create_rectangle(box[0] - 4, box[1] - 2, box[2] + 4, box[3] + 2,
                                                fill=config.COLOR_SURFACE, outline=color)
            self.canvas.tag_lower(back, item)


class DiagramView(ctk.CTkFrame):
    def __init__(self, master, diagram: Diagram | str, height: int = DIAGRAM_HEIGHT) -> None:
        super().__init__(master, fg_color=config.COLOR_SURFACE, corner_radius=14)
        self.source = diagram if isinstance(diagram, str) else ""
        self.diagram = parse_diagram(diagram) if isinstance(diagram, str) else diagram
        self.home = {ident: (node.x, node.y) for ident, node in self.diagram.nodes.items()}
        self.hovered: str | None = None
        self.selected: str | None = None
        self._drag: str | None = None
        self._moved = False
        self._boxes: dict[str, tuple[float, float, float, float]] = {}

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=12, pady=(8, 0))
        if self.diagram.title:
            ctk.CTkLabel(top, text=self.diagram.title, font=(config.FONT_SANS_BOLD, 13, "bold"),
                         text_color=config.COLOR_TEXT).pack(side="left")
        ctk.CTkButton(top, text="Reset", command=self.reset, width=50, height=24,
                      font=config.FONT_SMALL, fg_color="transparent",
                      hover_color=config.COLOR_HOVER, text_color=config.COLOR_ACCENT_SOFT,
                      corner_radius=8).pack(side="right")
        self.canvas = tk.Canvas(self, height=height, bg=config.COLOR_SURFACE,
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill="x", padx=8, pady=(4, 0))
        has_notes = any(node.note for node in self.diagram.nodes.values())
        hint = "Drag the boxes around." + (" Click one to read its note." if has_notes else "")
        if self.diagram.problems:
            hint = "Couldn't read: " + "; ".join(self.diagram.problems[:2])
        self.note = ctk.CTkLabel(self, text=hint, font=config.FONT_SMALL, wraplength=520,
                                 justify="left",
                                 text_color=config.COLOR_ERROR if self.diagram.problems
                                 else config.COLOR_TEXT_MUTED)
        self.note.pack(anchor="w", padx=12, pady=(2, 8))
        self.canvas.bind("<Configure>", lambda _e: self.redraw(), add="+")
        self.canvas.bind("<Motion>", self._motion, add="+")
        self.canvas.bind("<Leave>", lambda _e: self._set_hover(None), add="+")
        self.canvas.bind("<ButtonPress-1>", self._press, add="+")
        self.canvas.bind("<B1-Motion>", self._drag_to, add="+")
        self.canvas.bind("<ButtonRelease-1>", self._release, add="+")

    def reset(self) -> None:
        for ident, (x, y) in self.home.items():
            self.diagram.nodes[ident].x, self.diagram.nodes[ident].y = x, y
        self.select(None)
        self.redraw()

    def select(self, ident: str | None) -> None:
        self.selected = ident
        node = self.diagram.nodes.get(ident) if ident else None
        if node is not None and node.note:
            self.note.configure(text=f"{node.label}: {node.note}", text_color=config.COLOR_TEXT)
        elif not self.diagram.problems:
            has_notes = any(n.note for n in self.diagram.nodes.values())
            self.note.configure(
                text="Drag the boxes around." + (" Click one to read its note." if has_notes
                                                  else ""),
                text_color=config.COLOR_TEXT_MUTED)
        self.redraw()

    def _node_at(self, x: float, y: float) -> str | None:
        for ident, (x0, y0, x1, y1) in reversed(list(self._boxes.items())):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return ident
        return None

    def _set_hover(self, ident: str | None) -> None:
        if ident != self.hovered:
            self.hovered = ident
            self.canvas.configure(cursor="hand2" if ident else "")
            self.redraw()

    def _motion(self, event) -> None:
        if self._drag is None:
            self._set_hover(self._node_at(event.x, event.y))

    def _press(self, event) -> None:
        self._drag = self._node_at(event.x, event.y)
        self._moved = False

    def _drag_to(self, event) -> None:
        if self._drag is None:
            return
        width, height = self._size()
        node = self.diagram.nodes[self._drag]
        node.x = max(0.0, min(100.0, (event.x - self._margin_x()) / self._usable(width) * 100))
        node.y = max(0.0, min(100.0, (event.y - self._margin_y()) / self._usable(height, True)
                              * 100))
        self._moved = True
        self.redraw()

    def _release(self, event) -> None:
        ident, self._drag = self._drag, None
        if not self._moved:
            self.select(None if ident == self.selected else ident)

    def _size(self) -> tuple[int, int]:
        return max(2, self.canvas.winfo_width()), max(2, self.canvas.winfo_height())

    def _margin_x(self) -> float:
        return 70.0

    def _margin_y(self) -> float:
        return 30.0

    def _usable(self, length: int, vertical: bool = False) -> float:
        margin = self._margin_y() if vertical else self._margin_x()
        return max(1.0, length - 2 * margin)

    def _place(self, node: DiagramNode) -> tuple[float, float]:
        width, height = self._size()
        return (self._margin_x() + (node.x or 0) / 100 * self._usable(width),
                self._margin_y() + (node.y or 0) / 100 * self._usable(height, True))

    def redraw(self) -> None:
        if not self.canvas.winfo_exists():
            return
        canvas = self.canvas
        canvas.delete("all")
        font = _small_font(canvas)
        focus = self.hovered or self.selected
        linked = {focus} if focus else set()
        for edge in self.diagram.edges:
            if focus in (edge.source, edge.target):
                linked |= {edge.source, edge.target}

        # Measure boxes first
        self._boxes = {}
        texts = {}
        for ident, node in self.diagram.nodes.items():
            cx, cy = self._place(node)
            # Tighter circle wrap
            item = canvas.create_text(cx, cy, text=node.label, justify="center", font=font,
                                      width=80 if node.shape == "circle" else 130)
            x0, y0, x1, y1 = canvas.bbox(item)
            pad_x, pad_y = (16, 14) if node.shape in ("circle", "diamond") else (12, 8)
            box = (x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y)
            if node.shape == "circle":
                side = max(box[2] - box[0], box[3] - box[1])
                box = (cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2)
            self._boxes[ident] = box
            texts[ident] = item

        for edge in self.diagram.edges:
            a, b = self._boxes[edge.source], self._boxes[edge.target]
            ax, ay = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
            bx, by = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            if edge.source == edge.target:
                continue
            sx, sy = _edge_point(a, bx, by)
            ex, ey = _edge_point(b, ax, ay)
            lit = not focus or (edge.source in linked and edge.target in linked
                                and focus in (edge.source, edge.target))
            color = config.COLOR_TEXT if lit else mix(config.COLOR_SURFACE, config.COLOR_BORDER,
                                                      0.8)
            arrow = {"->": "last", "<->": "both"}.get(edge.arrow, "none")
            canvas.create_line(sx, sy, ex, ey, fill=color, width=1.8 if lit else 1.2,
                               arrow=arrow, arrowshape=(10, 12, 4))
            if edge.label:
                mx, my = (sx + ex) / 2, (sy + ey) / 2
                label = canvas.create_text(mx, my, text=edge.label, font=font, width=120,
                                           fill=config.COLOR_TEXT_MUTED if lit else color)
                box = canvas.bbox(label)
                back = canvas.create_rectangle(box[0] - 3, box[1] - 1, box[2] + 3, box[3] + 1,
                                               fill=config.COLOR_SURFACE, outline="")
                canvas.tag_lower(back, label)

        for ident, node in self.diagram.nodes.items():
            x0, y0, x1, y1 = self._boxes[ident]
            color = NODE_COLORS.get(node.color, config.COLOR_ACCENT)
            dim = focus is not None and ident not in linked
            outline = mix(config.COLOR_SURFACE, color, 0.35) if dim else color
            fill = mix(config.COLOR_SURFACE, color, 0.22 if ident == focus else 0.08)
            width = 2.6 if ident == self.selected else 1.8
            if node.shape == "circle":
                shape = canvas.create_oval(x0, y0, x1, y1, outline=outline, fill=fill, width=width)
            elif node.shape == "diamond":
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                shape = canvas.create_polygon(cx, y0 - 6, x1 + 8, cy, cx, y1 + 6, x0 - 8, cy,
                                              outline=outline, fill=fill, width=width)
            else:
                radius = (y1 - y0) / 2 if node.shape == "pill" else 8
                shape = canvas.create_polygon(_rounded(x0, y0, x1, y1, radius), smooth=True,
                                              outline=outline, fill=fill, width=width)
            canvas.tag_lower(shape, texts[ident])
            canvas.itemconfigure(texts[ident], fill=config.COLOR_TEXT_MUTED if dim
                                 else config.COLOR_TEXT)
            canvas.tag_raise(texts[ident])


class FigureView(ctk.CTkFrame):
    MARGIN = 34

    def __init__(self, master, figure: Figure | str, height: int = DIAGRAM_HEIGHT) -> None:
        super().__init__(master, fg_color=config.COLOR_SURFACE, corner_radius=14)
        self.figure = parse_figure(figure) if isinstance(figure, str) else figure
        if self.figure.title:
            ctk.CTkLabel(self, text=self.figure.title, font=(config.FONT_SANS_BOLD, 13, "bold"),
                         text_color=config.COLOR_TEXT).pack(anchor="w", padx=14, pady=(8, 0))
        self.canvas = tk.Canvas(self, height=height, bg=config.COLOR_SURFACE,
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill="x", padx=8, pady=8)
        self.canvas.bind("<Configure>", lambda _e: self.redraw(), add="+")

    def redraw(self) -> None:
        canvas = self.canvas
        width, height = canvas.winfo_width(), canvas.winfo_height()
        canvas.delete("all")
        if width < 20 or height < 20:
            return
        font = _small_font(canvas)
        if not self.figure.parts:
            canvas.create_text(width / 2, height / 2, text="Couldn't draw this figure.",
                               font=font, fill=config.COLOR_TEXT_MUTED)
            return
        left, bottom, right, top = self.figure.bounds()
        # Same scale both ways
        unit = min((width - 2 * self.MARGIN) / max(right - left, 1e-6),
                   (height - 2 * self.MARGIN) / max(top - bottom, 1e-6))
        unit = max(unit, 1e-6)
        off_x = (width - (right - left) * unit) / 2
        off_y = (height - (top - bottom) * unit) / 2

        def at(point) -> tuple[float, float]:
            return off_x + (point[0] - left) * unit, height - off_y - (point[1] - bottom) * unit

        labels = []
        for part in self.figure.parts:
            color = config.COLOR_TEXT if part.color == "white" else NODE_COLORS.get(
                part.color, config.COLOR_ACCENT)
            fill = mix(config.COLOR_SURFACE, color, 0.3 if part.filled else 0.08)
            dash = (6, 5) if part.dashed else ()
            spots = [at(p) for p in part.points]
            x, y = spots[0]
            flat = [v for spot in spots for v in spot]
            style = {"width": 2.2, "dash": dash}
            label_at = (x, y)
            if part.kind in ("line", "arrow"):
                canvas.create_line(*flat, fill=color, **style, capstyle="round",
                                   arrow="last" if part.kind == "arrow" else "none",
                                   arrowshape=(12, 14, 5))
                (ax, ay), (bx, by) = spots[0], spots[-1]
                length = max(1.0, math.hypot(bx - ax, by - ay))
                # Beside the middle, outward
                nx, ny = (by - ay) / length, -(bx - ax) / length
                mx, my = (ax + bx) / 2, (ay + by) / 2
                if (mx - width / 2) * nx + (my - height / 2) * ny < 0:
                    nx, ny = -nx, -ny
                push = 12 + 0.5 * abs(nx) * _text_width(canvas, part.label, font)
                label_at = (mx + nx * push, my + ny * push)
            elif part.kind == "polygon":
                canvas.create_polygon(*flat, outline=color, fill=fill, **style)
                label_at = (sum(flat[::2]) / len(spots), sum(flat[1::2]) / len(spots))
            elif part.kind in ("circle", "ellipse"):
                rx = part.sizes[0] * unit
                ry = part.sizes[1] * unit if part.kind == "ellipse" else rx
                canvas.create_oval(x - rx, y - ry, x + rx, y + ry, outline=color, fill=fill,
                                   **style)
            elif part.kind == "box":
                w, h = part.sizes[0] * unit, part.sizes[1] * unit
                canvas.create_rectangle(x, y - h, x + w, y, outline=color, fill=fill, **style)
                label_at = (x + w / 2, y - h / 2)
            elif part.kind == "arc":
                r, start, end = part.sizes[0] * unit, part.sizes[1], part.sizes[2]
                canvas.create_arc(x - r, y - r, x + r, y + r, start=start, extent=end - start,
                                  style="arc", outline=color, **style)
                middle = math.radians((start + end) / 2)
                label_at = (x + (r + 16) * math.cos(middle), y - (r + 16) * math.sin(middle))
            elif part.kind == "angle":
                # Corner is the middle point
                (ax, ay), (x, y), (bx, by) = spots[:3]
                first = math.degrees(math.atan2(y - ay, ax - x))
                extent = (math.degrees(math.atan2(y - by, bx - x)) - first + 180) % 360 - 180
                r = 24
                if abs(abs(extent) - 90) < 0.5:
                    turn, other = math.radians(first), math.radians(first + extent)
                    k = 13
                    a = (x + k * math.cos(turn), y - k * math.sin(turn))
                    b = (x + k * math.cos(other), y - k * math.sin(other))
                    canvas.create_line(*a, a[0] + b[0] - x, a[1] + b[1] - y, *b, fill=color,
                                       width=1.8)
                else:
                    canvas.create_arc(x - r, y - r, x + r, y + r, start=first, extent=extent,
                                      style="arc", outline=color, width=1.8)
                middle = math.radians(first + extent / 2)
                label_at = (x + (r + 18) * math.cos(middle), y - (r + 14) * math.sin(middle))
            elif part.kind == "point":
                canvas.create_oval(x - 4, y - 4, x + 4, y + 4, fill=color, outline="")
                label_at = (x, y - 14)
            if part.label:
                labels.append((label_at, part.label, config.COLOR_TEXT if part.kind == "label"
                               else mix(color, "#ffffff", 0.35)))
        # Keep text above shapes
        for (x, y), text, color in labels:
            item = canvas.create_text(x, y, text=text, font=font, fill=color, width=170,
                                      justify="center")
            x0, y0, x1, y1 = canvas.bbox(item)
            canvas.move(item, max(4 - x0, 0) + min(width - 4 - x1, 0),
                        max(2 - y0, 0) + min(height - 2 - y1, 0))


def _text_width(canvas, text: str, font) -> float:
    return font.measure(text) if text and hasattr(font, "measure") else 7.0 * len(text)


def _edge_point(box, toward_x: float, toward_y: float) -> tuple[float, float]:
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    dx, dy = toward_x - cx, toward_y - cy
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return cx, cy
    half_w, half_h = (x1 - x0) / 2 + 3, (y1 - y0) / 2 + 3
    scale = min(half_w / abs(dx) if dx else math.inf, half_h / abs(dy) if dy else math.inf)
    return cx + dx * scale, cy + dy * scale


def _rounded(x0: float, y0: float, x1: float, y1: float, r: float) -> list[float]:
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
            x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
