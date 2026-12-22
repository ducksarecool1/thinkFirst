import re
from dataclasses import dataclass, field

SUPERSCRIPT = dict(zip(
    "0123456789+-=()nixyabcdefghjklmoprstuvwz",
    "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱˣʸᵃᵇᶜᵈᵉᶠᵍʰʲᵏˡᵐᵒᵖʳˢᵗᵘᵛʷᶻ",
))
SUBSCRIPT = dict(zip("0123456789+-=()aeoxhklmnpst", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜ"))

GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ",
    "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π",
    "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}

# LaTeX commands
COMMANDS = {
    **GREEK,
    "pm": "±", "mp": "∓", "times": "×", "div": "÷", "cdot": "·", "ast": "∗",
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈",
    "equiv": "≡", "sim": "∼", "propto": "∝", "infty": "∞", "partial": "∂", "nabla": "∇",
    "to": "→", "rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒", "Leftarrow": "⇐",
    "leftrightarrow": "↔", "iff": "⇔", "implies": "⇒", "mapsto": "↦",
    "degree": "°", "circ": "°", "angle": "∠", "triangle": "△", "perp": "⊥",
    "parallel": "∥", "therefore": "∴", "because": "∵",
    "in": "∈", "notin": "∉", "subset": "⊂", "subseteq": "⊆", "cup": "∪", "cap": "∩",
    "emptyset": "∅", "forall": "∀", "exists": "∃", "neg": "¬", "land": "∧", "lor": "∨",
    "sum": "∑", "prod": "∏", "int": "∫", "oint": "∮", "ldots": "…", "cdots": "⋯",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "langle": "⟨", "rangle": "⟩",
    "mathbb{R}": "ℝ", "mathbb{N}": "ℕ", "mathbb{Z}": "ℤ", "mathbb{Q}": "ℚ", "mathbb{C}": "ℂ",
    "quad": "  ", ",": " ", ";": " ", "!": "", "left": "", "right": "",
}

# Keyboard spellings, order matters
ASCII = [
    ("<->", "↔"), ("<=>", "⇔"), ("+-", "±"), ("-+", "∓"), ("<=", "≤"), (">=", "≥"),
    ("!=", "≠"), ("=/=", "≠"), ("~=", "≈"), ("->", "→"), ("=>", "⇒"), ("<-", "←"),
    ("...", "…"),
]


def _group(text: str, start: int) -> tuple[str, int]:
    if start >= len(text):
        return "", start
    opener = text[start]
    closer = {"{": "}", "(": ")"}.get(opener)
    if closer is None:
        # Digit runs as one exponent
        match = re.match(r"-?\d+|\w", text[start:])
        if match is None:
            return text[start], start + 1
        return match.group(0), start + len(match.group(0))
    depth = 0
    for index in range(start, len(text)):
        if text[index] == opener:
            depth += 1
        elif text[index] == closer:
            depth -= 1
            if depth == 0:
                return text[start + 1:index], index + 1
    return text[start + 1:], len(text)


def _script(inside: str, table: dict[str, str], mark: str, kept_parens: bool) -> str:
    if inside and all(ch in table for ch in inside.replace(" ", "")):
        return "".join(table.get(ch, "") for ch in inside if ch != " ")
    # Fallback without Unicode
    return f"{mark}({inside})" if kept_parens or len(inside) > 1 else f"{mark}{inside}"


VULGAR = {"1/2": "½", "1/3": "⅓", "2/3": "⅔", "1/4": "¼", "3/4": "¾", "1/5": "⅕", "2/5": "⅖",
          "3/5": "⅗", "4/5": "⅘", "1/6": "⅙", "5/6": "⅚", "1/8": "⅛", "3/8": "⅜", "5/8": "⅝",
          "7/8": "⅞"}


def _fraction(top: str, bottom: str, followed: bool) -> str:
    if top.isdigit() and bottom.isdigit():
        return VULGAR.get(f"{top}/{bottom}") or (
            "".join(SUPERSCRIPT[d] for d in top) + "⁄" + "".join(SUBSCRIPT[d] for d in bottom))
    simple = re.compile(r"[\w²³⁴√π.]+")
    top = top if simple.fullmatch(top) else f"({top})"
    bottom = bottom if simple.fullmatch(bottom) else f"({bottom})"
    return f"({top}/{bottom})" if followed else f"{top}/{bottom}"


def _commands(text: str) -> str:
    out = []
    index = 0
    while index < len(text):
        if text[index] != "\\":
            out.append(text[index])
            index += 1
            continue
        if text.startswith("\\frac", index) or text.startswith("\\dfrac", index):
            name_end = index + (5 if text.startswith("\\frac", index) else 6)
            top, after_top = _group(text, name_end)
            bottom, end = _group(text, after_top)
            out.append(_fraction(symbols(top), symbols(bottom),
                                 end < len(text) and (text[end].isalnum() or text[end] == "\\")))
            index = end
            continue
        if text.startswith("\\sqrt", index):
            inside, end = _group(text, index + 5)
            inside = symbols(inside)
            out.append(f"√{inside}" if re.fullmatch(r"[\w²³.]+", inside) else f"√({inside})")
            index = end
            continue
        for name in sorted(COMMANDS, key=len, reverse=True):
            if text.startswith(name, index + 1):
                after = index + 1 + len(name)
                # Warning, match whole command names
                if name[-1].isalpha() and after < len(text) and text[after].isalpha():
                    continue
                out.append(COMMANDS[name])
                index = after
                break
        else:
            out.append("\\")
            index += 1
    return "".join(out)


# Keyboard maths to symbols
def symbols(text: str, math: bool = False) -> str:
    if not text:
        return text
    if "\\" in text:
        text = _commands(text)
    for typed, symbol in ASCII:
        text = text.replace(typed, symbol)
    text = re.sub(r"\bsqrt\s*(?=\()", "√", text)
    text = re.sub(r"\bsqrt\s+(\w+)", r"√\1", text)
    if math:
        text = re.sub(r"\b(" + "|".join(sorted(GREEK, key=len, reverse=True)) + r")\b",
                      lambda m: GREEK[m.group(1)], text)
        text = re.sub(r"\binfinity\b|\binf\b", "∞", text)
        text = re.sub(r"(?<=[\w)²³])\s*\*\s*(?=[\w(√π])", "·", text)
    # Super and subscripts last
    out = []
    index = 0
    while index < len(text):
        ch = text[index]
        before = text[index - 1] if index else ""
        if ch == "^" and before and not before.isspace() and index + 1 < len(text):
            inside, end = _group(text, index + 1)
            parens = text[index + 1] in "{("
            out.append(_script(inside, SUPERSCRIPT, "^", parens))
            index = end
            continue
        if (ch == "_" and before and (before.isalnum() or before in ")]")
                and index + 1 < len(text) and (text[index + 1].isdigit() or text[index + 1] == "{")):
            inside, end = _group(text, index + 1)
            out.append(_script(inside, SUBSCRIPT, "_", text[index + 1] == "{"))
            index = end
            continue
        out.append(ch)
        index += 1
    return "".join(out)


@dataclass
class Run:
    text: str
    styles: frozenset = frozenset()


@dataclass
class Block:
    kind: str
    runs: list[Run] = field(default_factory=list)
    level: int = 0  # Heading or list depth
    marker: str = ""  # Number for numbered items
    source: str = ""  # Raw block source

    @property
    def text(self) -> str:
        return "".join(run.text for run in self.runs)


PICTURES = ("graph", "diagram", "figure")
FENCE = re.compile(r"^\s*(```|~~~)\s*([\w-]*)\s*$")
HEADING = re.compile(r"^(#{1,3})\s+(.*)$")
BULLET = re.compile(r"^(\s*)[-*+•]\s+(.*)$")
NUMBER = re.compile(r"^(\s*)(\d{1,3})[.)]\s+(.*)$")
RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")

# Inline tokens, word-edge emphasis
INLINE = re.compile(
    r"(?P<code>`+)(?P<code_text>.+?)(?P=code)"
    r"|(?<![\w$\\])\$(?P<math>[^\s$](?:[^$]*?[^\s$])?)\$(?![\w$])"
    r"|\\\((?P<math2>.+?)\\\)"
    r"|(?P<bold>\*\*|__)(?=\S)(?P<bold_text>.+?)(?<=\S)(?P=bold)"
    r"|(?<![\w*])\*(?=[^\s*])(?P<em_text>.+?)(?<=[^\s*])\*(?![\w*])"
    r"|(?<![\w_])_(?=[^\s_])(?P<em2_text>.+?)(?<=[^\s_])_(?![\w_])"
    r"|~~(?=\S)(?P<strike>.+?)(?<=\S)~~"
    r"|<i>(?P<em3_text>.+?)</i>"
    r"|<u>(?P<under_text>.+?)</u>"
)


def inline(text: str, styles: frozenset = frozenset()) -> list[Run]:
    runs: list[Run] = []
    position = 0
    for match in INLINE.finditer(text):
        if match.start() > position:
            runs.append(Run(symbols(text[position:match.start()]), styles))
        if match.group("code"):
            runs.append(Run(match.group("code_text"), styles | {"code"}))
        elif match.group("math") is not None or match.group("math2") is not None:
            body = match.group("math") if match.group("math") is not None else match.group("math2")
            runs.append(Run(symbols(body, math=True), styles | {"math"}))
        elif match.group("bold"):
            runs.extend(inline(match.group("bold_text"), styles | {"bold"}))
        elif match.group("em_text") is not None or match.group("em2_text") is not None:
            body = match.group("em_text") if match.group("em_text") is not None \
                else match.group("em2_text")
            runs.extend(inline(body, styles | {"italic"}))
        elif match.group("strike") is not None:
            runs.extend(inline(match.group("strike"), styles | {"strike"}))
        elif match.group("em3_text") is not None:
            runs.extend(inline(match.group("em3_text"), styles | {"italic"}))
        elif match.group("under_text") is not None:
            runs.extend(inline(match.group("under_text"), styles | {"underline"}))
        position = match.end()
    if position < len(text):
        runs.append(Run(symbols(text[position:]), styles))
    # Merge same-style runs
    merged: list[Run] = []
    for run in runs:
        if merged and merged[-1].styles == run.styles:
            merged[-1] = Run(merged[-1].text + run.text, run.styles)
        elif run.text:
            merged.append(run)
    return merged


def parse(text: str) -> list[Block]:
    blocks: list[Block] = []
    lines = (text or "").replace("\r\n", "\n").split("\n")
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            runs: list[Run] = []
            for number, line in enumerate(paragraph):
                if number:
                    runs.append(Run("\n"))
                runs.extend(inline(line.strip()))
            blocks.append(Block("paragraph", _merge(runs)))
            paragraph.clear()

    index = 0
    while index < len(lines):
        line = lines[index]
        fence = FENCE.match(line)
        if fence:
            flush()
            closer = fence.group(1)
            language = fence.group(2).lower()
            body = []
            index += 1
            while index < len(lines) and lines[index].strip() != closer:
                body.append(lines[index])
                index += 1
            index += 1  # Closing fence or end
            source = "\n".join(body)
            kind = language if language in PICTURES else "code"
            if language in ("math", "latex", "tex"):
                blocks.append(Block("math", [Run(symbols(source.strip(), math=True),
                                                 frozenset({"math"}))]))
            else:
                blocks.append(Block(kind, [Run(source, frozenset({"code"}))], source=source,
                                    marker=language))
            continue
        stripped = line.strip()
        if stripped.startswith("$$"):
            flush()
            body = stripped[2:]
            if body.endswith("$$") and len(body) >= 2:
                body = body[:-2]
            else:
                index += 1
                while index < len(lines) and "$$" not in lines[index]:
                    body += " " + lines[index].strip()
                    index += 1
                if index < len(lines):
                    body += " " + lines[index].split("$$")[0].strip()
            blocks.append(Block("math", [Run(symbols(body.strip(), math=True),
                                             frozenset({"math"}))]))
            index += 1
            continue
        if not stripped:
            flush()
            index += 1
            continue
        if RULE.match(line):
            flush()
            blocks.append(Block("rule"))
            index += 1
            continue
        heading = HEADING.match(stripped)
        bullet = BULLET.match(line)
        number = NUMBER.match(line)
        if heading:
            flush()
            blocks.append(Block("heading", inline(heading.group(2).strip().rstrip("#").strip()),
                                level=len(heading.group(1))))
        elif bullet:
            flush()
            depth = len(bullet.group(1).replace("\t", "  ")) // 2
            blocks.append(Block("bullet", inline(bullet.group(2)), level=depth))
        elif number:
            flush()
            depth = len(number.group(1).replace("\t", "  ")) // 2
            blocks.append(Block("number", inline(number.group(3)), level=depth,
                                marker=f"{number.group(2)}."))
        elif stripped.startswith(">"):
            flush()
            blocks.append(Block("quote", inline(stripped.lstrip("> ").strip())))
        else:
            paragraph.append(line)
        index += 1
    flush()
    return blocks


def _merge(runs: list[Run]) -> list[Run]:
    merged: list[Run] = []
    for run in runs:
        if merged and merged[-1].styles == run.styles:
            merged[-1] = Run(merged[-1].text + run.text, run.styles)
        elif run.text:
            merged.append(run)
    return merged


# Plain one-line text
def plain(text: str) -> str:
    parts = []
    for block in parse(text):
        if block.kind == "graph":
            parts.append("(graph)")
        elif block.kind in ("diagram", "figure"):
            parts.append(f"({block.kind})")
        elif block.kind == "rule":
            continue
        elif block.kind == "bullet":
            parts.append("• " + block.text)
        elif block.kind == "number":
            parts.append(f"{block.marker} {block.text}")
        else:
            parts.append(block.text)
    return " ".join(" ".join(parts).split())


# Needs rich widget
def has_markup(text: str) -> bool:
    return any(block.kind != "paragraph" or any(run.styles for run in block.runs)
               for block in parse(text))


_BACK = {**{v: k for k, v in SUPERSCRIPT.items()}, **{v: k for k, v in SUBSCRIPT.items()}}
_WORDS = {"√": " sqrt ", "π": " pi ", "±": " pm ", "∓": " mp ", "≤": " le ", "≥": " ge ",
          "≠": " ne ", "≈": " approx ", "∞": " infinity ", "°": " degrees ", "→": " to ",
          "×": " times ", "÷": " div ", "·": " times ", "θ": " theta ", "½": " 1 2 ",
          "¼": " 1 4 ", "¾": " 3 4 ", "⅓": " 1 3 ", "⅔": " 2 3 "}


# Keyboard form for matching
def typed_form(text: str) -> str:
    out = []
    for ch in plain(text):
        if ch in _BACK:
            out.append(_BACK[ch])
        else:
            out.append(_WORDS.get(ch, ch))
    return "".join(out)
