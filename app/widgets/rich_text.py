# Rich text editor, saves Markdown

import re
import time
import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from app import config
from app.mathtext import has_markup, symbols
from app.richtext import (
    LISTS, MAX_DEPTH, RULE_TEXT, STYLES, Line, Span, from_markdown, list_numbers, to_markdown,
)
from app.widgets import ui
from app.widgets.sketch import font_for, sketch

MATH_FAMILY = "Cambria"
CODE_FAMILY = "Consolas"
HEADING_SCALE = {"h1": 1.7, "h2": 1.4, "h3": 1.18}
KIND_NAMES = {"text": "Normal text", "h1": "Title", "h2": "Heading", "h3": "Subheading",
              "quote": "Quote"}
UNDO_LIMIT = 80
TYPING_GAP_S = 1.2  # Pause before new undo step
# Line start shortcuts, then space
SHORTCUTS = {"#": "h1", "##": "h2", "###": "h3", "-": "bullet", "*": "bullet", "•": "bullet",
             "1.": "number", "1)": "number", ">": "quote"}


class RichText(ctk.CTkTextbox):

    def __init__(self, master, height: int = 200, font: tuple = config.FONT_BODY,
                 on_change: Callable[[], None] | None = None, justify: str = "left",
                 hint: str = "", padding: int = 0, **kwargs) -> None:
        kwargs.setdefault("fg_color", config.COLOR_SURFACE)
        super().__init__(master, height=height, font=font, border_color=config.COLOR_BORDER,
                         border_width=ui.FIELD_INSET, corner_radius=config.RADIUS_FIELD,
                         text_color=config.COLOR_TEXT, wrap="word", **kwargs)
        sketch(self, width=1.4, focus_color=config.COLOR_ACCENT, focus_widget=self._textbox)
        self.on_change = on_change
        self.on_move: list[Callable[[], None]] = []  # Toolbars listening
        self.keys: dict[str, Callable[[], None]] = {}  # Host key overrides
        self._font_spec = font
        self._justify = justify
        self._sources: dict[str, tuple[str, str]] = {}  # Math tag, shown and written
        self._typing: frozenset | None = None  # Style for the next letter
        self._tail: tuple = ("text", 0, "")  # Kind of empty last line
        self._undo: list[tuple] = []
        self._redo: list[tuple] = []
        self._typed_at = 0.0
        self._clip: tuple[str, list[Line]] = ("", [])
        self._blocks = 0

        t = self.text = self._textbox
        t.configure(undo=False, spacing1=1, spacing3=4, padx=padding, pady=padding // 2,
                    insertwidth=2, tabs=("24",))
        t.tag_configure("underline", underline=True)
        t.tag_configure("strike", overstrike=True)
        t.tag_configure("marker", foreground=config.COLOR_ACCENT)
        self.hint = ctk.CTkLabel(self, text=hint, font=font, height=1, justify=justify,
                                 text_color=config.COLOR_TEXT_MUTED, cursor="xterm",
                                 fg_color=kwargs["fg_color"])
        self.hint.bind("<Button-1>", lambda _e: self.focus_set())

        t.bind("<Key>", self._on_key)
        t.bind("<<Paste>>", lambda _e: self._paste())
        t.bind("<<Copy>>", lambda _e: self._remember())
        t.bind("<<Cut>>", lambda _e: self._cut())
        for name in ("<<Undo>>", "<<Redo>>"):
            t.bind(name, lambda _e, n=name: self._stop(self.undo if "Un" in n else self.redo))
        for keys, action in (("b", lambda: self.toggle("bold")),
                             ("i", lambda: self.toggle("italic")),
                             ("u", lambda: self.toggle("underline")),
                             ("z", self.undo), ("y", self.redo),
                             ("a", lambda: t.tag_add("sel", "1.0", "end-1c"))):
            for key in (keys, keys.upper()):
                t.bind(f"<Control-{key}>", lambda _e, run=action: self._stop(run))
        for keys, action in (("Key-7", lambda: self.set_block("number")),
                             ("ampersand", lambda: self.set_block("number")),
                             ("Key-8", lambda: self.set_block("bullet")),
                             ("asterisk", lambda: self.set_block("bullet")),
                             ("X", lambda: self.toggle("strike"))):
            t.bind(f"<Control-Shift-{keys}>", lambda _e, run=action: self._stop(run))
        for event in ("<KeyRelease>", "<ButtonRelease-1>", "<<Selection>>", "<FocusIn>"):
            t.bind(event, lambda _e: self._moved(), add="+")
        t.bind("<Button-1>", lambda _e: self._forget_typing(), add="+")
        self._show_hint()

    @staticmethod
    def _stop(run: Callable[[], None]) -> str:
        run()
        return "break"

    # Textbox calls, in Markdown

    def get(self, _start="1.0", _end=None) -> str:
        return to_markdown(self.lines())

    def insert(self, _index, text: str, tags=None) -> None:
        self.insert_lines(from_markdown(text))

    def delete(self, _start="1.0", _end=None) -> None:
        self.set_markdown("")

    def set_markdown(self, text: str) -> None:
        self.set_lines(from_markdown(text))
        self._undo, self._redo = [], []

    def set_lines(self, lines: list[Line]) -> None:
        self._render(lines)
        self.text.mark_set("insert", "end-1c")
        self._changed()

    def plain_text(self) -> str:
        return "\n".join(line.text for line in self.lines()).strip()

    def lines(self, start: str = "1.0", end: str = "end-1c") -> list[Line]:
        t = self.text
        start, end = t.index(start), t.index(end)
        active = set(t.tag_names(start)) if t.compare(start, "<", end) else set()
        first = int(start.split(".")[0])
        lines = [self._line_for(first)]
        for key, value, _index in t.dump(start, end, text=True, tag=True):
            if key == "tagon":
                active.add(value)
            elif key == "tagoff":
                active.discard(value)
            elif "marker" not in active:
                for part, piece in enumerate(value.split("\n")):
                    if part:
                        first += 1
                        lines.append(self._line_for(first))
                    if piece:
                        source = next((n for n in active if n.startswith("math:")), "")
                        lines[-1].spans.append(Span(
                            piece, frozenset(s for s in STYLES if s in active), source))
            else:
                first += value.count("\n")
        for line in lines:
            line.spans = [self._with_source(span) for span in line.spans]
        return lines

    # Edited math keeps what's shown
    def _with_source(self, span: Span) -> Span:
        if not span.source:
            return span
        shown, written = self._sources.get(span.source, ("", ""))
        return Span(span.text, span.styles,
                    written if shown == span.text else f"${span.text.strip()}$")

    def _line_for(self, number: int) -> Line:
        kind, level, language = self.kind_at(number)
        return Line(kind, level, [], language)

    def kind_at(self, number: int) -> tuple:
        t = self.text
        if t.compare(f"{number}.0", ">=", "end-1c"):
            return self._tail
        name = next((n for n in t.tag_names(f"{number}.0") if n.startswith("k:")), "")
        if not name:
            return "text", 0, ""
        _k, kind, level, language = name.split(":", 3)
        return kind, int(level), language

    def _kind_tag(self, kind: str, level: int, language: str) -> str:
        name = f"k:{kind}:{level}:{language}"
        t = self.text
        if name in t.tag_names():
            return name
        options: dict = {"justify": self._justify}
        s = self._apply_widget_scaling(1)
        if kind in LISTS:
            indent = (8 + 24 * level) * s
            options |= {"lmargin1": indent, "lmargin2": indent + 24 * s, "justify": "left",
                        "tabs": (f"{indent + 24 * s:.0f}",)}
        elif kind in HEADING_SCALE:
            options |= {"spacing1": 10 * s, "spacing3": 6 * s}
        elif kind == "quote":
            options |= {"lmargin1": 22 * s, "lmargin2": 22 * s,
                        "foreground": config.COLOR_ACCENT_SOFT}
        elif kind == "pre":
            options |= {"background": config.COLOR_SURFACE_ALT, "lmargin1": 14 * s,
                        "lmargin2": 14 * s, "spacing1": 0, "spacing3": 0, "justify": "left"}
        elif kind == "rule":
            options |= {"foreground": config.COLOR_BORDER, "justify": "center"}
        t.tag_configure(name, **options)
        t.tag_lower(name)
        return name

    # One tag per real font
    def _font_tag(self, kind: str, styles: frozenset, math: bool) -> str:
        bold, italic = "bold" in styles or kind in HEADING_SCALE, "italic" in styles
        family = "code" if "code" in styles or kind == "pre" else "math" if math else "base"
        scale = HEADING_SCALE.get(kind, 1)
        name = f"f:{family}:{scale}:{bold:d}{italic:d}"
        t = self.text
        if name not in t.tag_names():
            base, size = self._font_spec[0], round(self._font_spec[1] * scale)
            if family != "base":
                spec = [CODE_FAMILY if family == "code" else MATH_FAMILY,
                        size - 1 if family == "code" else size + 1]
            else:
                hand = base == config.FONT_HANDWRITTEN
                spec = [base if hand or not (bold or italic) else
                        config.FONT_SANS_BOLD if bold else config.FONT_SANS_ITALIC, size]
                italic = italic and (hand or bold)
            spec += [word for word, on in (("bold", bold), ("italic", italic)) if on]
            t.tag_configure(name, font=font_for(self, tuple(spec)))
            if family == "code":
                t.tag_configure(name, background=config.COLOR_SURFACE_ALT,
                                foreground=config.COLOR_ACCENT_SOFT)
        return name

    def _tags(self, kind: tuple, span: Span) -> tuple:
        tags = [self._kind_tag(*kind), self._font_tag(kind[0], span.styles, bool(span.source)),
                *sorted(span.styles)]
        if span.source:
            name = span.source if span.source.startswith("math:") else f"math:{len(self._sources)}"
            self._sources.setdefault(name, (span.text, span.source))
            tags.append(name)
        return tuple(tags)

    def _put_spans(self, kind: tuple, spans: list[Span]) -> None:
        for span in spans:
            self.text.insert("insert", span.text, self._tags(kind, span))

    def _render(self, lines: list[Line]) -> None:
        t = self.text
        t.delete("1.0", "end")
        t.mark_set("insert", "1.0")
        self._sources = {}
        self._typing = None
        self._blocks = max([self._blocks, *(ln.level for ln in lines if ln.kind == "pre")])
        numbers = list_numbers(lines)
        for index, line in enumerate(lines):
            kind = (line.kind, line.level, line.language)
            if index:
                previous = lines[index - 1]
                t.insert("insert", "\n", (self._kind_tag(previous.kind, previous.level,
                                                         previous.language),))
            self._put_marker(kind, numbers.get(index, 0))
            self._put_spans(kind, line.spans)
        last = lines[-1] if lines else Line()
        self._tail = (last.kind, last.level, last.language)

    def _put_marker(self, kind: tuple, number: int, at: str = "insert") -> None:
        if kind[0] in LISTS:
            mark = f"{number or 1}.\t" if kind[0] == "number" else (
                "•\t" if kind[1] % 2 == 0 else "◦\t")
            self.text.insert(at, mark, (self._kind_tag(*kind),
                                        self._font_tag("text", frozenset(), False), "marker"))

    def _row(self, index: str = "insert") -> int:
        return int(self.text.index(index).split(".")[0])

    # First column after the bullet
    def _start(self, row: int) -> str:
        found = self.text.tag_nextrange("marker", f"{row}.0", f"{row}.end")
        return found[1] if found and found[0] == f"{row}.0" else f"{row}.0"

    def _set_kind(self, row: int, kind: str, level: int = 0, language: str = "") -> None:
        t = self.text
        ranges = t.tag_ranges("marker")
        for start, end in reversed(list(zip(ranges[::2], ranges[1::2]))):
            if int(str(start).split(".")[0]) == row:
                t.delete(start, end)
        for name in t.tag_names():
            if name.startswith("k:"):
                t.tag_remove(name, f"{row}.0", f"{row}.end+1c")
        at_start = t.compare("insert", "==", f"{row}.0")
        self._put_marker((kind, level, language), 1, f"{row}.0")
        if at_start:
            t.mark_set("insert", self._start(row))
        t.tag_add(self._kind_tag(kind, level, language), f"{row}.0", f"{row}.end+1c")
        if t.compare(f"{row}.0 lineend", ">=", "end-1c"):
            self._tail = (kind, level, language)
        self._refont(row, kind)

    # Rebuild a line's fonts
    def _refont(self, row: int, kind: str) -> None:
        t = self.text
        start = self._start(row)
        pieces, active = [], set(t.tag_names(start))
        for key, value, index in t.dump(start, f"{row}.end", text=True, tag=True):
            if key == "tagon":
                active.add(value)
            elif key == "tagoff":
                active.discard(value)
            else:
                pieces.append((index, len(value), frozenset(s for s in STYLES if s in active),
                               any(n.startswith("math:") for n in active)))
        for name in t.tag_names():
            if name.startswith("f:"):
                t.tag_remove(name, start, f"{row}.end")
        for index, length, styles, math in pieces:
            t.tag_add(self._font_tag(kind, styles, math), index, f"{index}+{length}c")

    def _renumber(self) -> None:
        t = self.text
        rows = int(t.index("end-1c").split(".")[0])
        kinds = [Line(*self.kind_at(row)[:2]) for row in range(1, rows + 1)]
        for index, number in list_numbers(kinds).items():
            row = index + 1
            start = self._start(row)
            shown = t.get(f"{row}.0", start)
            if shown and shown != f"{number}.\t":
                caret = t.compare("insert", "==", start)
                kind = self.kind_at(row)
                t.delete(f"{row}.0", start)
                self._put_marker(kind, number, f"{row}.0")
                if caret:
                    t.mark_set("insert", self._start(row))

    def _snap(self, typing: bool = False) -> None:
        now = time.monotonic()
        if typing and now - self._typed_at < TYPING_GAP_S and self._undo:
            self._typed_at = now
            return
        self._typed_at = now if typing else 0.0
        self._undo.append((self.lines(), self.text.index("insert")))
        del self._undo[:-UNDO_LIMIT]
        self._redo = []

    def undo(self) -> None:
        self._swap(self._undo, self._redo)

    def redo(self) -> None:
        self._swap(self._redo, self._undo)

    def _swap(self, source: list, other: list) -> None:
        if source:
            other.append((self.lines(), self.text.index("insert")))
            lines, caret = source.pop()
            self._render(lines)
            self.text.mark_set("insert", caret)
            self._typed_at = 0.0
            self._changed()

    def _on_key(self, event) -> str | None:
        key, char, state = event.keysym, event.char, event.state
        shortcut = bool(state & 0x4) and not state & 0x20000  # AltGr still types
        name = f"{'Control-' if state & 0x4 else ''}{key}"
        if name in self.keys:
            self.keys[name]()
            return "break"
        if shortcut or (state & 0x20000 and not state & 0x4):
            return None
        action = {"Return": self.new_line, "KP_Enter": self.new_line,
                  "BackSpace": self.backspace, "Delete": self.delete_next}.get(key)
        if action is not None:
            action()
        elif key in ("Tab", "ISO_Left_Tab"):
            back = key == "ISO_Left_Tab" or bool(state & 0x1)
            if self.kind_at(self._row())[0] not in LISTS:
                (self.text.tk_focusPrev() if back else self.text.tk_focusNext()).focus_set()
                return "break"
            self.indent(-1 if back else 1)
        elif char and char.isprintable():
            self.type_text(char)
        else:
            if key not in ("Shift_L", "Shift_R", "Caps_Lock"):
                self._forget_typing()
            return None
        return "break"

    def _forget_typing(self) -> None:
        self._typing = None
        self._typed_at = 0.0

    def _styles_here(self) -> frozenset:
        if self._typing is not None:
            return self._typing
        t = self.text
        here = t.index("insert")
        start = self._start(self._row())
        at = f"{here}-1c" if t.compare(here, ">", start) else here
        return frozenset(s for s in STYLES if s in t.tag_names(at)) \
            if t.compare(start, "!=", f"{start} lineend") else frozenset()

    def type_text(self, text: str) -> None:
        t = self.text
        self._snap(typing=not t.tag_ranges("sel"))
        styles = self._styles_here()
        self._cut_selection()
        row = self._row()
        if t.compare("insert", "<", self._start(row)):
            t.mark_set("insert", self._start(row))
        if text == " " and self._shortcut(row):
            self._changed()
            return
        self._put_spans(self.kind_at(row), [Span(text, styles)])
        self._changed()

    # Turn typed markers into blocks
    def _shortcut(self, row: int) -> bool:
        t = self.text
        typed = t.get(f"{row}.0", "insert")
        if typed not in SHORTCUTS or self.kind_at(row)[0] != "text":
            return False
        self._typed_at = 0.0
        self._snap()
        t.delete(f"{row}.0", "insert")
        self._set_kind(row, SHORTCUTS[typed])
        self._renumber()
        return True

    def new_line(self) -> None:
        t = self.text
        self._snap()
        self._cut_selection()
        row = self._row()
        kind, level, language = self.kind_at(row)
        start = self._start(row)
        if t.compare("insert", "<", start):
            t.mark_set("insert", start)
        if kind != "text" and t.compare(start, "==", f"{row}.end"):
            # Enter leaves an empty list
            self._set_kind(row, *((kind, level - 1) if kind in LISTS and level else ("text",)))
        else:
            ends = t.compare("insert", "==", f"{row}.end")
            t.insert("insert", "\n", (self._kind_tag(kind, level, language),))
            follow = "text" if kind == "rule" or (kind in HEADING_SCALE and ends) else kind
            self._set_kind(row + 1, follow, level if follow == kind else 0,
                           language if follow == kind else "")
            t.mark_set("insert", self._start(row + 1))
        self._renumber()
        self._changed()

    def backspace(self) -> None:
        t = self.text
        self._snap(typing=not t.tag_ranges("sel"))
        if not self._cut_selection():
            row = self._row()
            kind, level, _language = self.kind_at(row)
            if t.compare("insert", ">", self._start(row)):
                self._remove("insert-1c", "insert")
            elif kind != "text":
                self._set_kind(row, *((kind, level - 1) if kind in LISTS and level
                                      else ("text",)))
            elif row > 1:
                self._remove(f"{row - 1}.end", "insert")
        self._renumber()
        self._changed()

    def delete_next(self) -> None:
        t = self.text
        self._snap(typing=not t.tag_ranges("sel"))
        if not self._cut_selection():
            row = self._row()
            if t.compare("insert", "<", f"{row}.end"):
                self._remove("insert", "insert+1c")
            elif t.compare("insert", "<", "end-1c"):
                self._remove("insert", self._start(row + 1))
        self._renumber()
        self._changed()

    def _cut_selection(self) -> bool:
        ranges = self.text.tag_ranges("sel")
        if not ranges:
            return False
        self._remove(str(ranges[0]), str(ranges[1]))
        return True

    # Delete, mend joined line
    def _remove(self, start: str, end: str) -> None:
        t = self.text
        start, end = t.index(start), t.index(end)
        first, last = self._row(start), self._row(end)
        kind = self.kind_at(first)
        if first != last and t.compare(start, "==", self._start(first)) and (
                t.compare(start, "==", f"{first}.end")):
            kind = self.kind_at(last)  # Empty line gives way
        if t.compare(start, "==", "1.0") and t.compare(end, ">=", "end-1c"):
            kind = ("text", 0, "")
        bullet_hit = t.compare(start, "<", self._start(first))
        t.delete(start, end)
        t.mark_set("insert", start)
        if first != last or bullet_hit \
                or t.compare(f"{first}.end", ">=", "end-1c"):
            self._set_kind(first, *kind)
            if t.compare("insert", "<", self._start(first)):
                t.mark_set("insert", self._start(first))

    def _rows(self) -> range:
        ranges = self.text.tag_ranges("sel")
        if not ranges:
            return range(self._row(), self._row() + 1)
        last = self._row(str(ranges[1]))
        if str(ranges[1]).endswith(".0") and last > self._row(str(ranges[0])):
            last -= 1  # Selection stops before this line
        return range(self._row(str(ranges[0])), last + 1)

    # Selected letters, bullets left out
    def _pieces(self) -> list[tuple[str, str]]:
        t = self.text
        ranges = t.tag_ranges("sel")
        if not ranges:
            return []
        pieces = []
        for row in self._rows():
            start, end = self._start(row), f"{row}.end"
            start = str(ranges[0]) if t.compare(ranges[0], ">", start) else start
            end = str(ranges[1]) if t.compare(ranges[1], "<", end) else end
            if t.compare(start, "<", end):
                pieces.append((t.index(start), t.index(end)))
        return pieces

    def _covered(self, style: str, start: str, end: str) -> bool:
        found = self.text.tag_nextrange(style, start, end)
        if found and self.text.compare(found[0], "==", start):
            return self.text.compare(found[1], ">=", end)
        return style in self.text.tag_names(start) and not found and \
            self.text.compare(self.text.tag_prevrange(style, end)[1], ">=", end)

    def toggle(self, style: str) -> None:
        t = self.text
        pieces = self._pieces()
        if not pieces:
            self._typing = self._styles_here() ^ {style}
            self._moved()
            return
        self._snap()
        on = not all(self._covered(style, start, end) for start, end in pieces)
        for start, end in pieces:
            (t.tag_add if on else t.tag_remove)(style, start, end)
            row = self._row(start)
            self._refont(row, self.kind_at(row)[0])
        self._typing = None
        self._changed()

    def set_block(self, kind: str) -> None:
        self._snap()
        rows = self._rows()
        if all(self.kind_at(row)[0] == kind for row in rows):
            kind = "text"
        for row in rows:
            level = self.kind_at(row)[1] if kind in LISTS and self.kind_at(row)[0] in LISTS else 0
            self._set_kind(row, kind, level)
        self._renumber()
        self._changed()

    def indent(self, step: int) -> None:
        self._snap()
        for row in self._rows():
            kind, level, _language = self.kind_at(row)
            if kind in LISTS:
                self._set_kind(row, kind, max(0, min(MAX_DEPTH, level + step)))
        self._renumber()
        self._changed()

    # Turn x^2 into x²
    def make_math(self) -> None:
        t = self.text
        pieces = self._pieces()
        if pieces:
            start, end = pieces[0]
        else:
            end = t.index("insert")
            before = t.get(self._start(self._row()), end)
            word = re.search(r"\S+$", before)
            if word is None:
                return
            start = t.index(f"{end}-{len(word.group())}c")
        written = t.get(start, end).strip()
        if not written:
            return
        self._snap()
        styles = frozenset(s for s in STYLES if s in t.tag_names(start)) - {"code"}
        t.delete(start, end)
        t.mark_set("insert", start)
        self._put_spans(self.kind_at(self._row()),
                        [Span(symbols(written, math=True), styles, f"${written}$")])
        self._typing = frozenset(styles)
        self._changed()

    def clear_format(self) -> None:
        pieces = self._pieces()
        self._snap()
        for start, end in pieces:
            for style in STYLES:
                self.text.tag_remove(style, start, end)
        for row in self._rows():
            self._set_kind(row, "text")
        self._typing = frozenset()
        self._renumber()
        self._changed()

    # What the toolbar lights up
    def state(self) -> tuple[str, frozenset]:
        pieces = self._pieces()
        styles = frozenset(s for s in STYLES if all(self._covered(s, a, b) for a, b in pieces)) \
            if pieces else self._styles_here()
        return self.kind_at(self._row())[0], styles

    def _remember(self) -> None:
        ranges = self.text.tag_ranges("sel")
        if ranges:
            self._clip = (self.text.get(*ranges), self.lines(str(ranges[0]), str(ranges[1])))

    def _cut(self) -> str:
        ranges = self.text.tag_ranges("sel")
        if ranges:
            self._remember()
            self._snap()
            self.clipboard_clear()
            self.clipboard_append(self._clip[0])
            self._cut_selection()
            self._renumber()
            self._changed()
        return "break"

    def _paste(self) -> str:
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return "break"
        self.insert_text(text)
        return "break"

    # Pasted Markdown arrives formatted
    def insert_text(self, text: str) -> None:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if text == self._clip[0] and text:
            lines = self._clip[1]
        elif has_markup(text):
            lines = from_markdown(text)
        else:
            styles = self._styles_here()
            lines = [Line(spans=[Span(part, styles)] if part else [])
                     for part in text.split("\n")]
        self._snap()
        self._cut_selection()
        self.insert_lines(lines, snap=False)

    def insert_lines(self, lines: list[Line], snap: bool = True) -> None:
        t = self.text
        if snap:
            self._snap()
        if not t.get("1.0", "end-1c"):
            self._render(lines)  # Fast path, empty page
            t.mark_set("insert", "end-1c")
            self._changed()
            return
        # Keep bullets at line start
        if t.compare("insert", "<", self._start(self._row())):
            t.mark_set("insert", self._start(self._row()))
        for index, line in enumerate(lines):
            row = self._row()
            if index:
                t.insert("insert", "\n", (self._kind_tag(*self.kind_at(row)),))
                row += 1
                t.mark_set("insert", f"{row}.0")
            level = line.level + self._blocks if line.kind == "pre" else line.level
            if index or t.compare(self._start(row), "==", f"{row}.end"):
                if index or line.kind != "text":
                    self._set_kind(row, line.kind, level, line.language)
                t.mark_set("insert", self._start(row))
            self._put_spans(self.kind_at(row), line.spans)
        self._renumber()
        self._changed()
        t.see("insert")

    def _show_hint(self) -> None:
        empty = not self.text.get("1.0", "end-1c") and self._tail[0] == "text"
        if empty and self.hint.cget("text"):
            pad = ui.FIELD_INSET + config.RADIUS_FIELD // 2 + 4
            if self._justify == "center":
                self.hint.place(relx=0.5, y=pad + 2, anchor="n")
            else:
                self.hint.place(x=pad + int(str(self.text.cget("padx"))) + 6,
                                y=pad + int(str(self.text.cget("pady"))), anchor="nw")
        else:
            self.hint.place_forget()

    def _changed(self) -> None:
        self._show_hint()
        ui.clear_invalid(self)
        self._moved()
        if self.on_change is not None:
            self.on_change()

    def _moved(self) -> None:
        for listener in self.on_move:
            listener()


class FormatBar(ctk.CTkFrame):
    BUTTONS = (("bold", "B", (config.FONT_SANS_BOLD, 16, "bold")),
               ("italic", "I", (config.FONT_SANS_ITALIC, 16)),
               ("underline", "U", (config.FONT_SANS, 16, "underline")),
               ("strike", "S", (config.FONT_SANS, 16, "overstrike")))

    def __init__(self, master, editors: list[RichText], headings: bool = True) -> None:
        super().__init__(master, fg_color="transparent")
        self.editors = editors
        self.current = editors[0]
        self.buttons: dict[str, ctk.CTkButton] = {}
        self._shown: tuple | None = None
        if headings:
            self.kind_var = tk.StringVar(value=KIND_NAMES["text"])
            self.kind_menu = ui.option_menu(self, self.kind_var, list(KIND_NAMES.values()),
                                            command=self._pick_kind)
            self.kind_menu.pack(side="left", padx=(0, 10))
        for style, label, font in self.BUTTONS:
            self._button(style, label, lambda s=style: self.current.toggle(s), font)
        for kind, label in (("bullet", "•  List"), ("number", "1.  List")):
            self._button(kind, label, lambda k=kind: self.current.set_block(k))
        self._button("math", "x²", lambda: self.current.make_math())
        self._button("clear", "Clear", lambda: self.current.clear_format())
        self._button("redo", "Redo", lambda: self.current.redo())
        self._button("undo", "Undo", lambda: self.current.undo())
        for name in ("redo", "undo"):
            self.buttons[name].pack_configure(side="right")
        for editor in editors:
            editor.on_move.append(lambda e=editor: self._sync(e))
            editor.text.bind("<FocusIn>", lambda _e, e=editor: self._use(e), add="+")
        self._sync(self.current)

    def _button(self, name: str, text: str, command, font=config.FONT_SMALL) -> None:
        button = ctk.CTkButton(
            self, text=text, font=font, height=34, width=36, corner_radius=10,
            fg_color="transparent", hover_color=config.COLOR_BLUE_HOVER,
            text_color=config.COLOR_TEXT, command=lambda: self._run(command))
        button.pack(side="left", padx=(0, 3))
        self.buttons[name] = button

    def _run(self, command) -> None:
        command()
        self.current.focus_set()

    def _pick_kind(self, name: str) -> None:
        kind = next(k for k, label in KIND_NAMES.items() if label == name)
        if self.current.state()[0] != kind:
            self._run(lambda: self.current.set_block(kind))

    def _use(self, editor: RichText) -> None:
        self.current = editor
        self._sync(editor)

    def _sync(self, editor: RichText) -> None:
        if editor is not self.current or not self.winfo_exists():
            return
        shown = editor.state()
        if shown == self._shown:
            return
        self._shown = kind, styles = shown
        if hasattr(self, "kind_var"):
            self.kind_var.set(KIND_NAMES.get(kind, KIND_NAMES["text"]))
        for name, button in self.buttons.items():
            on = name in styles or name == kind
            button.configure(fg_color=config.COLOR_BLUE_LIGHT if on else "transparent",
                             text_color=config.COLOR_ACCENT if on else config.COLOR_TEXT)
