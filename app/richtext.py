# Rich text as Markdown

import re
from dataclasses import dataclass, field

from app.mathtext import BULLET, FENCE, HEADING, INLINE, NUMBER, RULE, symbols

STYLES = ("bold", "italic", "underline", "strike", "code")
LISTS = ("bullet", "number")
MAX_DEPTH = 3
RULE_TEXT = "―" * 12


@dataclass(frozen=True)
class Span:
    text: str
    styles: frozenset = frozenset()
    source: str = ""  # Math as first written


@dataclass
class Line:
    kind: str = "text"  # Block kind, text to rule
    level: int = 0  # List depth or block number
    spans: list[Span] = field(default_factory=list)
    language: str = ""  # Code block label

    @property
    def text(self) -> str:
        return "".join(span.text for span in self.spans)


def _spans(text: str, styles: frozenset = frozenset()) -> list[Span]:
    spans: list[Span] = []
    position = 0
    for match in INLINE.finditer(text):
        if match.start() > position:
            spans.append(Span(text[position:match.start()], styles))
        found = match.groupdict()
        math = found["math"] if found["math"] is not None else found["math2"]
        if found["code"]:
            spans.append(Span(found["code_text"], styles | {"code"}))
        elif math is not None:
            spans.append(Span(symbols(math, math=True), styles, match.group(0)))
        else:
            for group, style in (("bold_text", "bold"), ("em_text", "italic"),
                                 ("em2_text", "italic"), ("em3_text", "italic"),
                                 ("under_text", "underline"), ("strike", "strike")):
                if found[group] is not None:
                    spans.extend(_spans(found[group], styles | {style}))
                    break
        position = match.end()
    if position < len(text):
        spans.append(Span(text[position:], styles))
    return [span for span in spans if span.text]


def from_markdown(text: str) -> list[Line]:
    lines: list[Line] = []
    closer, language, block = "", "", 0
    for raw in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        fence = FENCE.match(raw)
        if closer:
            if raw.strip() == closer:
                closer = ""
            else:
                lines.append(Line("pre", block, [Span(raw)] if raw else [], language))
            continue
        if fence:
            closer, language, block = fence.group(1), fence.group(2).lower(), block + 1
            continue
        stripped = raw.strip()
        heading, bullet, number = HEADING.match(stripped), BULLET.match(raw), NUMBER.match(raw)
        if RULE.match(raw):
            lines.append(Line("rule", spans=[Span(RULE_TEXT)]))
        elif stripped.startswith("$$") and stripped.endswith("$$") and len(stripped) > 4:
            lines.append(Line(spans=[Span(symbols(stripped[2:-2].strip(), math=True),
                                          source=stripped)]))
        elif heading:
            lines.append(Line(f"h{len(heading.group(1))}", spans=_spans(
                heading.group(2).strip().rstrip("#").strip())))
        elif bullet or number:
            found = bullet or number
            depth = len(found.group(1).replace("\t", "  ")) // 2
            lines.append(Line("bullet" if bullet else "number", min(MAX_DEPTH, depth),
                              _spans(found.groups()[-1])))
        elif stripped.startswith(">"):
            lines.append(Line("quote", spans=_spans(stripped.lstrip("> ").strip())))
        else:
            lines.append(Line(spans=_spans(raw)))
    return lines or [Line()]


def _marked(span: Span, before: str, after: str) -> str:
    # Markers can't touch spaces
    core = span.text.strip()
    if not core:
        return span.text
    start = span.text.index(core)
    lead, trail = span.text[:start], span.text[start + len(core):]
    if span.source:
        core = span.source
    elif "code" in span.styles:
        tick = "``" if "`" in core else "`"
        core = f"{tick}{core}{tick}"
    if "strike" in span.styles:
        core = f"~~{core}~~"
    if "italic" in span.styles:
        # Mid-word needs a tag
        inside = "bold" not in span.styles and "underline" not in span.styles and (
            (not lead and re.match(r"[\w_]", before[-1:] or " "))
            or (not trail and re.match(r"[\w_]", after[:1] or " ")))
        core = f"<i>{core}</i>" if inside or "_" in core else f"_{core}_"
    if "bold" in span.styles:
        core = f"**{core}**"
    if "underline" in span.styles:
        core = f"<u>{core}</u>"
    return f"{lead}{core}{trail}"


def spans_markdown(spans: list[Span]) -> str:
    merged: list[Span] = []
    for span in spans:
        last = merged[-1] if merged else None
        if last and last.styles == span.styles and not last.source and not span.source:
            merged[-1] = Span(last.text + span.text, span.styles)
        elif span.text:
            merged.append(span)
    out = []
    for index, span in enumerate(merged):
        before = merged[index - 1].text if index else ""
        after = merged[index + 1].text if index + 1 < len(merged) else ""
        out.append(_marked(span, before, after))
    return "".join(out)


def list_numbers(lines: list[Line]) -> dict[int, int]:
    numbers, counts = {}, {}
    for index, line in enumerate(lines):
        if line.kind not in LISTS:
            counts = {}
            continue
        counts = {depth: n for depth, n in counts.items() if depth <= line.level}
        if line.kind == "number":
            counts[line.level] = numbers[index] = counts.get(line.level, 0) + 1
        else:
            counts.pop(line.level, None)
    return numbers


def to_markdown(lines: list[Line]) -> str:
    numbers = list_numbers(lines)
    out: list[str] = []
    block: tuple | None = None
    for index, line in enumerate(lines):
        here = (line.level, line.language) if line.kind == "pre" else None
        if here != block:
            if block is not None:
                out.append("```")
            if here is not None:
                out.append(f"```{line.language}")
            block = here
        if line.kind == "pre":
            out.append(line.text)
            continue
        body = spans_markdown(line.spans)
        if line.kind == "rule":
            out.append("---" if line.text == RULE_TEXT else body)
        elif not body.strip():
            out.append("")
        elif line.kind == "bullet":
            out.append(f"{'  ' * line.level}- {body}")
        elif line.kind == "number":
            out.append(f"{'  ' * line.level}{numbers[index]}. {body}")
        elif line.kind == "quote":
            out.append(f"> {body}")
        elif line.kind in ("h1", "h2", "h3"):
            out.append(f"{'#' * int(line.kind[1])} {body}")
        else:
            out.append(body)
    if block is not None:
        out.append("```")
    return "\n".join(out).strip("\n")
