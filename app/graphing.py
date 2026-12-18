"""Graphs and diagrams written as text, for the study engine and for anyone typing them

Two fenced block languages, both small enough to write by hand (docs/diagram_template.md has
copyable examples of each):

    ```graph                              ```diagram
    title: Moving a parabola              title: Parts of a parabola
    y = a(x - h)^2 + k                    node v "Vertex" at 50,80
    slider a: -3..3 = 1                   node axis "Axis of symmetry"
    slider h: -5..5 = 2                   v -> axis "sits on"
    slider k: -5..5 = -3                  note v: The turning point
    point (h, k) "vertex"                 ```
    x: -6..8
    ```

Expressions are read by a small parser here, never by eval(): text from a model or a user
can only ever become arithmetic on the names below. Nothing in this module imports Tk
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field

FUNCTIONS: dict[str, Callable[[float], float]] = {
    "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "arcsin": math.asin, "arccos": math.acos, "arctan": math.atan,
    "sec": lambda v: 1 / math.cos(v), "csc": lambda v: 1 / math.sin(v),
    "cot": lambda v: 1 / math.tan(v),
    "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh,
    "sqrt": math.sqrt, "√": math.sqrt, "cbrt": lambda v: math.copysign(abs(v) ** (1 / 3), v),
    "abs": abs, "ln": math.log, "log": math.log10, "exp": math.exp,
    "floor": math.floor, "ceil": math.ceil, "round": round,
    "sign": lambda v: (v > 0) - (v < 0),
}
CONSTANTS = {"pi": math.pi, "π": math.pi, "e": math.e, "tau": math.tau, "τ": math.tau}
SUPERSCRIPT_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
MAX_EXPRESSION = 300  # characters; a graph line is never longer than this in real use


class ExpressionError(ValueError):
    pass


Node = Callable[[dict[str, float]], float]


def _tokens(text: str, variables: set[str]) -> list[str]:
    text = text.replace("−", "-").replace("·", "*").replace("×", "*").replace("÷", "/")
    # x² typed with the symbol: becomes ^2
    text = re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+", lambda m: "^" + m.group(0).translate(SUPERSCRIPT_DIGITS),
                  text)
    tokens: list[str] = []
    index = 0
    while index < len(text):
        ch = text[index]
        if ch.isspace():
            index += 1
            continue
        number = re.match(r"\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+", text[index:])
        if number:
            tokens.append(number.group(0))
            index += len(number.group(0))
            continue
        word = re.match(r"[A-Za-zα-ωΑ-Ω_]+", text[index:])
        if word:
            tokens.extend(_split_word(word.group(0), variables))
            index += len(word.group(0))
            continue
        if ch in "+-*/^()|,√π":
            tokens.append("**" if text.startswith("**", index) else ch)
            index += 2 if text.startswith("**", index) else 1
            continue
        raise ExpressionError(f"Can't read '{ch}'")
    return tokens


def _split_word(word: str, variables: set[str]) -> list[str]:
    """'sinx' is sin x, '4ax' is 4 a x: known names first, longest first, then single letters"""
    names = set(FUNCTIONS) | set(CONSTANTS) | variables
    if word in names:
        return [word]
    out = []
    index = 0
    while index < len(word):
        for size in range(len(word) - index, 0, -1):
            piece = word[index:index + size]
            if piece in names:
                out.append(piece)
                index += size
                break
        else:
            raise ExpressionError(f"Don't know '{word[index:]}'")
    return out


class _Parser:
    """expr   = term (('+' | '-') term)*
    term   = unary (('*' | '/') unary | <implicit> power)*
    unary  = ('-' | '+') unary | power
    power  = call ('^' unary)?
    call   = FUNCTION call | atom
    atom   = NUMBER | NAME | '(' expr ')' | '|' expr '|'
    """

    def __init__(self, tokens: list[str], variables: set[str]) -> None:
        self.tokens = tokens
        self.position = 0
        self.variables = variables
        self.used: set[str] = set()

    def peek(self) -> str | None:
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def take(self, expected: str | None = None) -> str:
        token = self.peek()
        if token is None or (expected is not None and token != expected):
            raise ExpressionError(f"Expected '{expected}'" if expected else "Ends too early")
        self.position += 1
        return token

    def expression(self) -> Node:
        node = self.term()
        while self.peek() in ("+", "-"):
            op = self.take()
            right = self.term()
            node = (lambda a, b: lambda v: a(v) + b(v))(node, right) if op == "+" else \
                (lambda a, b: lambda v: a(v) - b(v))(node, right)
        return node

    def starts_atom(self) -> bool:
        token = self.peek()
        return token is not None and (token[0].isdigit() or token[0] == "." or token == "("
                                      or token in FUNCTIONS or token in CONSTANTS
                                      or token in self.variables or token == "√")

    def term(self) -> Node:
        node = self.unary()
        while True:
            token = self.peek()
            if token in ("*", "/"):
                self.take()
                right = self.unary()
                node = (lambda a, b: lambda v: a(v) * b(v))(node, right) if token == "*" else \
                    (lambda a, b: lambda v: a(v) / b(v))(node, right)
            elif self.starts_atom():  # 2x, 3(x + 1), x sin x
                right = self.power()
                node = (lambda a, b: lambda v: a(v) * b(v))(node, right)
            else:
                return node

    def unary(self) -> Node:
        if self.peek() == "-":
            self.take()
            inner = self.unary()
            return lambda v: -inner(v)
        if self.peek() == "+":
            self.take()
            return self.unary()
        return self.power()

    def power(self) -> Node:
        base = self.call()
        if self.peek() in ("^", "**"):
            self.take()
            exponent = self.unary()
            return lambda v: _pow(base(v), exponent(v))
        return base

    def call(self) -> Node:
        token = self.peek()
        if token in FUNCTIONS:
            self.take()
            function = FUNCTIONS[token]
            # sin^2 x means (sin x)^2
            if self.peek() in ("^", "**"):
                self.take()
                exponent = self.unary()
                argument = self.call()
                return lambda v: _pow(function(argument(v)), exponent(v))
            argument = self.call()
            return lambda v: function(argument(v))
        return self.atom()

    def atom(self) -> Node:
        token = self.take()
        if token[0].isdigit() or token[0] == ".":
            value = float(token)
            return lambda _v: value
        if token in CONSTANTS:
            value = CONSTANTS[token]
            return lambda _v: value
        if token in self.variables:
            self.used.add(token)
            return lambda v: v[token]
        if token == "(":
            inner = self.expression()
            self.take(")")
            return inner
        if token == "|":
            inner = self.expression()
            self.take("|")
            return lambda v: abs(inner(v))
        raise ExpressionError(f"Unexpected '{token}'")


def _pow(base: float, exponent: float) -> float:
    # (-8)^(1/3) is -2 on paper; Python would give a complex number
    if base < 0 and exponent != int(exponent):
        inverse = 1 / exponent
        if abs(inverse - round(inverse)) < 1e-9 and round(inverse) % 2:
            return -((-base) ** exponent)
    return base ** exponent


@dataclass
class Expression:
    text: str
    node: Node
    used: set[str]

    def __call__(self, values: dict[str, float]) -> float | None:
        """The value, or None where it isn't defined (log of a negative, 1/0, overflow)"""
        try:
            result = self.node(values)
        except (ArithmeticError, ValueError, TypeError, OverflowError):
            return None
        if isinstance(result, complex) or result is None or not math.isfinite(result):
            return None
        return float(result)


def compile_expression(text: str, variables: set[str] | None = None) -> Expression:
    if len(text) > MAX_EXPRESSION:
        raise ExpressionError("That expression is too long")
    names = set(variables or ()) | {"x"}
    parser = _Parser(_tokens(text, names), names)
    if parser.peek() is None:
        raise ExpressionError("Nothing to graph")
    node = parser.expression()
    if parser.peek() is not None:
        raise ExpressionError(f"Unexpected '{parser.peek()}'")
    return Expression(text, node, parser.used)


# -------------------------------------------------------------------------------- graphs

@dataclass
class Slider:
    name: str
    low: float
    high: float
    value: float
    step: float = 0.0  # 0 means smooth


@dataclass
class Curve:
    label: str
    expression: Expression
    vertical: bool = False  # x = 3


@dataclass
class Point:
    x: Expression
    y: Expression
    label: str = ""


@dataclass
class Graph:
    title: str = ""
    curves: list[Curve] = field(default_factory=list)
    points: list[Point] = field(default_factory=list)
    sliders: list[Slider] = field(default_factory=list)
    x_range: tuple[float, float] = (-10.0, 10.0)
    y_range: tuple[float, float] | None = None  # None: fit to the curves
    problems: list[str] = field(default_factory=list)  # lines that couldn't be read

    def values(self) -> dict[str, float]:
        return {slider.name: slider.value for slider in self.sliders}


NUMBER = r"-?(?:\d+\.?\d*|\.\d+|pi|π)"
RANGE = re.compile(rf"^\s*({NUMBER})\s*(?:\.\.|to|,|…)\s*({NUMBER})\s*$")
MAX_CURVES = 6
MAX_SLIDERS = 6


def _number(text: str) -> float:
    text = text.strip()
    sign = -1 if text.startswith("-") else 1
    text = text.lstrip("-")
    return sign * (math.pi if text in ("pi", "π") else float(text))


def parse_graph(source: str) -> Graph:
    graph = Graph()
    lines = [line.strip() for line in source.splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    # sliders first: a curve can use a slider declared below it
    for line in lines:
        match = re.match(rf"^slider\s+([A-Za-z])\s*:?\s*({NUMBER})\s*(?:\.\.|to)\s*({NUMBER})"
                         rf"(?:\s*=\s*({NUMBER}))?(?:\s+step\s+({NUMBER}))?\s*$", line)
        if match and len(graph.sliders) < MAX_SLIDERS and match.group(1) not in ("x", "y", "e"):
            low, high = sorted((_number(match.group(2)), _number(match.group(3))))
            value = _number(match.group(4)) if match.group(4) else (low + high) / 2
            graph.sliders.append(Slider(match.group(1), low, high,
                                        min(high, max(low, value)),
                                        abs(_number(match.group(5))) if match.group(5) else 0.0))
    names = {slider.name for slider in graph.sliders}
    for line in lines:
        lower = line.lower()
        try:
            if lower.startswith("slider"):
                if not any(line.split()[1:2] == [s.name] or line.split()[1:2] == [s.name + ":"]
                           for s in graph.sliders):
                    raise ExpressionError("Write sliders as: slider a: -5..5 = 1")
                continue
            if lower.startswith("title:"):
                graph.title = line.split(":", 1)[1].strip()
                continue
            axis = re.match(r"^([xy])\s*(?::|in|from)\s*(.+)$", line)
            if axis and RANGE.match(axis.group(2)):
                found = RANGE.match(axis.group(2))
                low, high = sorted((_number(found.group(1)), _number(found.group(2))))
                if high - low > 1e-9:
                    if axis.group(1) == "x":
                        graph.x_range = (low, high)
                    else:
                        graph.y_range = (low, high)
                continue
            if lower.startswith("point") or line.startswith("("):
                body = line[5:].strip() if lower.startswith("point") else line
                match = re.match(r"^\(\s*([^,]+?)\s*,\s*([^)]+?)\s*\)\s*(.*)$", body)
                if not match:
                    raise ExpressionError("Write points as: point (2, -3) \"label\"")
                graph.points.append(Point(compile_expression(match.group(1), names),
                                          compile_expression(match.group(2), names),
                                          match.group(3).strip().strip("\"'")))
                continue
            if len(graph.curves) >= MAX_CURVES:
                raise ExpressionError(f"Only {MAX_CURVES} curves fit on one graph")
            vertical = re.match(rf"^x\s*=\s*({NUMBER}|[A-Za-z])\s*$", line)
            if vertical:
                graph.curves.append(Curve(line, compile_expression(vertical.group(1), names),
                                          vertical=True))
                continue
            # y = ..., f(x) = ..., or a bare expression
            match = re.match(r"^(?:y|[a-zA-Z]\s*\(\s*x\s*\))\s*=\s*(.+)$", line)
            body = match.group(1) if match else line
            graph.curves.append(Curve(line, compile_expression(body, names)))
        except ExpressionError as error:
            graph.problems.append(f"{line}: {error}")
    return graph


def nice_step(span: float, target_ticks: int = 8) -> float:
    """A tick spacing of 1, 2 or 5 times a power of ten that gives about target_ticks ticks"""
    if span <= 0 or not math.isfinite(span):
        return 1.0
    raw = span / target_ticks
    power = 10 ** math.floor(math.log10(raw))
    for multiple in (1, 2, 5, 10):
        if raw <= multiple * power:
            return multiple * power
    return 10 * power


def fit_y(graph: Graph, x_range: tuple[float, float], samples: int = 120) -> tuple[float, float]:
    """A y window that shows the curves: the middle 90% of their values, padded a little"""
    values = graph.values()
    found: list[float] = []
    low, high = x_range
    for curve in graph.curves:
        if curve.vertical:
            continue
        for step in range(samples + 1):
            x = low + (high - low) * step / samples
            y = curve.expression({**values, "x": x})
            if y is not None:
                found.append(y)
    for point in graph.points:
        y = point.y(values)
        if y is not None:
            found.append(y)
    if not found:
        return (-10.0, 10.0)
    found.sort()
    cut = len(found) // 20
    bottom, top = found[cut], found[len(found) - 1 - cut]
    # pull the x axis into view when it's close, so roots and signs are easy to read
    if 0 < bottom < (top - bottom):
        bottom = 0.0
    if 0 > top > -(top - bottom):
        top = 0.0
    if top - bottom < 1e-6:
        bottom, top = bottom - 1, top + 1
    pad = (top - bottom) * 0.12
    return (bottom - pad, top + pad)


def format_number(value: float) -> str:
    if abs(value) < 1e-9:
        return "0"
    if abs(value - round(value)) < 1e-9 and abs(value) < 1e6:
        return str(int(round(value)))
    return f"{value:.3g}" if abs(value) >= 1e-3 else f"{value:.2e}"


# ------------------------------------------------------------------------------ diagrams

SHAPES = ("box", "circle", "pill", "diamond")
COLORS = ("accent", "pink", "yellow", "green", "muted")


@dataclass
class DiagramNode:
    id: str
    label: str
    x: float | None = None  # 0..100 across, None to lay it out automatically
    y: float | None = None
    shape: str = "box"
    color: str = "accent"
    note: str = ""


@dataclass
class DiagramEdge:
    source: str
    target: str
    label: str = ""
    arrow: str = "->"  # ->, <->, --


@dataclass
class Diagram:
    title: str = ""
    nodes: dict[str, DiagramNode] = field(default_factory=dict)
    edges: list[DiagramEdge] = field(default_factory=list)
    direction: str = "right"  # where automatic layout flows: right or down
    problems: list[str] = field(default_factory=list)


MAX_NODES = 24
NODE_LINE = re.compile(
    # "node" is optional when a label follows: start "Begin here" pill
    r"^(?:node\s+([\w-]+)(?:\s+\"([^\"]*)\"|\s+'([^']*)')?"
    r"|([\w-]+)(?:\s+\"([^\"]*)\"|\s+'([^']*)'))(?P<rest>(?:\s.*)?)$", re.IGNORECASE
)
EDGE_LINE = re.compile(
    r"^([\w-]+)\s*(<->|->|--|=>|→|↔)\s*([\w-]+)(?:\s*[:]?\s*\"([^\"]*)\"|\s*:\s*(.+))?$"
)


def parse_diagram(source: str) -> Diagram:
    diagram = Diagram()
    for raw in source.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        lower = line.lower()
        if lower.startswith("title:"):
            diagram.title = line.split(":", 1)[1].strip()
            continue
        if lower.startswith("direction:") or lower.startswith("flow:"):
            diagram.direction = "down" if "down" in lower else "right"
            continue
        if lower.startswith("note "):
            match = re.match(r"^note\s+([\w-]+)\s*:\s*(.+)$", line, re.IGNORECASE)
            if match and match.group(1) in diagram.nodes:
                diagram.nodes[match.group(1)].note = match.group(2).strip()
            else:
                diagram.problems.append(f"{line}: notes go after their node, as note id: text")
            continue
        node = NODE_LINE.match(line)
        if node:
            if len(diagram.nodes) >= MAX_NODES:
                diagram.problems.append(f"{line}: only {MAX_NODES} nodes fit")
                continue
            ident = node.group(1) or node.group(4)
            label = next((g for g in (node.group(2), node.group(3), node.group(5),
                                      node.group(6)) if g is not None), None)
            item = DiagramNode(ident, label if label is not None else ident)
            rest = node.group("rest")
            place = re.search(r"\bat\s+(-?[\d.]+)\s*,\s*(-?[\d.]+)", rest)
            if place:
                item.x = max(0.0, min(100.0, float(place.group(1))))
                item.y = max(0.0, min(100.0, float(place.group(2))))
            for shape in SHAPES:
                if re.search(rf"\b{shape}\b", rest):
                    item.shape = shape
            for color in COLORS:
                if re.search(rf"\b{color}\b", rest):
                    item.color = color
            diagram.nodes[ident] = item
            continue
        edge = EDGE_LINE.match(line)
        if edge:
            arrow = {"→": "->", "↔": "<->", "=>": "->"}.get(edge.group(2), edge.group(2))
            label = edge.group(4) if edge.group(4) is not None else (edge.group(5) or "")
            for ident in (edge.group(1), edge.group(3)):
                if ident not in diagram.nodes and len(diagram.nodes) < MAX_NODES:
                    diagram.nodes[ident] = DiagramNode(ident, ident)
            if edge.group(1) in diagram.nodes and edge.group(3) in diagram.nodes:
                diagram.edges.append(DiagramEdge(edge.group(1), edge.group(3),
                                                 label.strip().strip("\"'"), arrow))
            continue
        diagram.problems.append(f"{line}: not a node, an arrow or a note")
    layout(diagram)
    return diagram


def layout(diagram: Diagram) -> None:
    """Give every node without a position one: columns by how many arrows lead to it from a
    starting node, spread evenly down each column (or rows, with direction: down)"""
    loose = [node for node in diagram.nodes.values() if node.x is None or node.y is None]
    if not loose:
        return
    if _has_cycle(diagram):
        # a cycle (water cycle, cell cycle) reads best as a ring
        for index, node in enumerate(loose):
            angle = -math.pi / 2 + 2 * math.pi * index / len(loose)
            node.x = 50 + 36 * math.cos(angle)
            node.y = 50 + 36 * math.sin(angle)
        return
    depth = {ident: 0 for ident in diagram.nodes}
    # longest path from a start, with a pass limit so a cycle can't loop forever
    for _ in range(len(diagram.nodes)):
        changed = False
        for edge in diagram.edges:
            if edge.arrow != "->" or edge.source == edge.target:
                continue
            if depth[edge.target] < depth[edge.source] + 1 and depth[edge.source] + 1 < len(
                    diagram.nodes):
                depth[edge.target] = depth[edge.source] + 1
                changed = True
        if not changed:
            break
    columns: dict[int, list[DiagramNode]] = {}
    for node in loose:
        columns.setdefault(depth[node.id], []).append(node)
    used = sorted(columns)
    for order, column in enumerate(used):
        across = 50.0 if len(used) == 1 else 10 + 80 * order / (len(used) - 1)
        nodes = columns[column]
        for index, node in enumerate(nodes):
            down = 50.0 if len(nodes) == 1 else 15 + 70 * index / (len(nodes) - 1)
            if diagram.direction == "down":
                node.x, node.y = down, across
            else:
                node.x, node.y = across, down


def _has_cycle(diagram: Diagram) -> bool:
    following: dict[str, list[str]] = {ident: [] for ident in diagram.nodes}
    for edge in diagram.edges:
        if edge.arrow == "->" and edge.source != edge.target:
            following[edge.source].append(edge.target)
    state: dict[str, int] = {}  # 1 on the current path, 2 finished

    def visit(ident: str) -> bool:
        state[ident] = 1
        for after in following[ident]:
            if state.get(after) == 1 or (after not in state and visit(after)):
                return True
        state[ident] = 2
        return False

    return any(ident not in state and visit(ident) for ident in diagram.nodes)
