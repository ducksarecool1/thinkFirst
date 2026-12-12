"""A spreadsheet-style gradebook: names down the side, assignments across the top

Six plain canvases share one grid so the header row and the name column stay put while the scores
scroll under them, the way Infinite Campus and Schoology lay theirs out. Each canvas scrolls with
Tk's own xview/yview and they are kept in step through the shared scrollbars, so only what moved
gets repainted. Editable cells open a small entry in place; Enter saves and drops to the next row.
"""

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass, field

import customtkinter as ctk

from app import config
from app.widgets.sketch import Squiggle, background_of, font_for, mix, scaling

HEAD_HEIGHT = 60
ROW_HEIGHT = 40
CELL_PAD = 10
GRID_COLOR = mix(config.COLOR_BORDER, config.COLOR_BG, 0.5)
STRONG_FILL = config.COLOR_SURFACE_ALT
RULE_COLOR = mix(config.COLOR_LINE, config.COLOR_BORDER, 0.55)

TONES = {
    "": config.COLOR_TEXT,
    "muted": config.COLOR_TEXT_MUTED,
    "accent": config.COLOR_ACCENT,
    "soft": config.COLOR_ACCENT_SOFT,
    "error": config.COLOR_ERROR,
}

HEAD_FONT = (config.FONT_SANS_BOLD, 12, "bold")
DETAIL_FONT = (config.FONT_SANS, 11)
CELL_FONT = (config.FONT_SANS, 14)
STRONG_FONT = (config.FONT_SANS_BOLD, 14, "bold")
BADGE_FONT = (config.FONT_SANS_BOLD, 9, "bold")
CORNER_FONT = (config.FONT_HANDWRITTEN, 20)


@dataclass
class Column:
    title: str
    detail: str = ""
    key: object = None
    width: int = 96
    strong: bool = False


@dataclass
class Cell:
    text: str = ""
    tone: str = ""
    badge: str = ""
    key: object = None
    edit_text: str = ""


@dataclass
class Row:
    title: str
    cells: list[Cell] = field(default_factory=list)
    detail: str = ""
    key: object = None


def fit(font, text: str, width: float) -> str:
    """Cut text to the width with an ellipsis"""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


class Gradebook(ctk.CTkFrame):
    def __init__(
        self,
        master,
        corner: str = "Student",
        side_width: int = 190,
        on_edit: Callable[[object, str], "Cell | str"] | None = None,
        on_column: Callable[[object], None] | None = None,
        on_row: Callable[[object], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=0)
        self.scale = scaling(self)
        self.corner_text = corner
        self.side_width = side_width
        self.on_edit = on_edit
        self.on_column = on_column
        self.on_row = on_row
        self.columns: list[Column] = []
        self.rows: list[Row] = []
        self.footer: Row | None = None
        self._xs: list[float] = []
        self._cells: list[list[tuple[int, int]]] = []
        self._foot_cells: list[tuple[int, int]] = []
        self._side_titles: list[int] = []
        self._head_titles: list[int] = []
        self._hover_row: int | None = None
        self._hover_col: int | None = None
        self.editor: ctk.CTkEntry | None = None
        self.editing: tuple[int, int] | None = None
        self._edit_var: tk.StringVar | None = None
        self._closing = False

        bg = background_of(self)
        self.bg = bg

        def canvas(**size) -> tk.Canvas:
            return tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, **size)

        self.row_h = ROW_HEIGHT * self.scale
        self.head_h = HEAD_HEIGHT * self.scale
        side_px = side_width * self.scale
        self.corner = canvas(width=side_px, height=self.head_h)
        self.head = canvas(width=1, height=self.head_h)
        self.side = canvas(width=side_px, height=1)
        self.body = canvas(width=1, height=1)
        self.foot_corner = canvas(width=side_px, height=self.row_h)
        self.foot = canvas(width=1, height=self.row_h)
        for each in (self.head, self.body, self.foot):
            each.configure(xscrollincrement=round(32 * self.scale))
        for each in (self.side, self.body):
            each.configure(yscrollincrement=round(self.row_h))

        self.head_rule = Squiggle(self, width=None, color=RULE_COLOR, thickness=1.8, wave=1.1,
                                  hook=False, height=8)
        self.foot_rule = Squiggle(self, width=None, color=RULE_COLOR, thickness=1.8, wave=1.1,
                                  hook=False, height=8)
        bar = {"button_color": config.COLOR_SCROLLBAR, "button_hover_color": config.COLOR_ACCENT,
               "fg_color": "transparent"}
        self.vbar = ctk.CTkScrollbar(self, orientation="vertical", command=self._yview, **bar)
        self.hbar = ctk.CTkScrollbar(self, orientation="horizontal", command=self._xview, **bar)

        self.corner.grid(row=0, column=0, sticky="nsew")
        self.head.grid(row=0, column=1, sticky="nsew")
        self.head_rule.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.side.grid(row=2, column=0, sticky="nsew")
        self.body.grid(row=2, column=1, sticky="nsew")
        self.vbar.grid(row=2, column=2, sticky="ns")
        self.foot_rule.grid(row=3, column=0, columnspan=2, sticky="ew")
        self.foot_corner.grid(row=4, column=0, sticky="nsew")
        self.foot.grid(row=4, column=1, sticky="nsew")
        self.hbar.grid(row=5, column=1, sticky="ew")
        self.columnconfigure(1, weight=1)
        self.rowconfigure(2, weight=1)

        for each in (self.head, self.side, self.body, self.foot, self.corner, self.foot_corner):
            each.bind("<MouseWheel>", self._wheel)
            each.bind("<Shift-MouseWheel>", lambda e: self._wheel(e, horizontal=True))
        self.body.bind("<Configure>", lambda _e: self._sync_bars(), add="+")
        self.body.bind("<Motion>", self._body_motion)
        self.side.bind("<Motion>", self._side_motion)
        self.head.bind("<Motion>", self._head_motion)
        for each in (self.body, self.side):
            each.bind("<Leave>", lambda _e: self._set_hover(None, None))
        self.head.bind("<Leave>", lambda _e: self._set_head_hover(None))
        self.body.bind("<Button-1>", self._body_click)
        self.side.bind("<Button-1>", self._side_click)
        self.head.bind("<Button-1>", self._head_click)

    def font(self, spec: tuple):
        return font_for(self, spec)

    def set_data(self, columns: list[Column], rows: list[Row], footer: Row | None = None) -> None:
        """Show a table. Same rows and columns as before keeps the scroll position and any
        open editor and only changes the text"""
        same = (
            self._xs
            and [c.key for c in columns] == [c.key for c in self.columns]
            and [c.title for c in columns] == [c.title for c in self.columns]
            and [r.key for r in rows] == [r.key for r in self.rows]
            and (footer is None) == (self.footer is None)
        )
        self.columns, self.rows, self.footer = columns, rows, footer
        if same:
            self._refresh_values()
        else:
            self._render()

    def cell_at(self, row: int, column: int) -> Cell:
        return self.rows[row].cells[column]

    def cell_text(self, row: int, column: int) -> str:
        return self.body.itemcget(self._cells[row][column][0], "text")

    def footer_text(self, column: int) -> str:
        return self.foot.itemcget(self._foot_cells[column][0], "text")

    def _render(self) -> None:
        self.close_editor()
        for each in (self.corner, self.head, self.side, self.body, self.foot, self.foot_corner):
            each.delete("all")
        self._hover_row = self._hover_col = None
        scale = self.scale
        self._xs = []
        x = 0.0
        for column in self.columns:
            self._xs.append(x)
            x += column.width * scale
        content_w = max(x, 1)
        content_h = max(len(self.rows) * self.row_h, 1)
        side_w = self.side_width * scale
        pad = CELL_PAD * scale

        self.corner.create_text(
            pad, self.head_h - 8 * scale, text=self.corner_text, anchor="sw",
            font=self.font(CORNER_FONT), fill=config.COLOR_TEXT,
        )

        self._head_titles = []
        for index, column in enumerate(self.columns):
            x0, width = self._xs[index], column.width * scale
            if column.strong:
                self.head.create_rectangle(x0, 0, x0 + width, self.head_h, fill=STRONG_FILL, width=0)
                self.body.create_rectangle(x0, 0, x0 + width, content_h, fill=STRONG_FILL, width=0)
                self.foot.create_rectangle(x0, 0, x0 + width, self.row_h, fill=STRONG_FILL, width=0)
            title_font = self.font(HEAD_FONT)
            self._head_titles.append(self.head.create_text(
                x0 + width / 2, self.head_h / 2 - 7 * scale,
                text=fit(title_font, column.title, width - pad), font=title_font,
                fill=config.COLOR_TEXT,
            ))
            detail_font = self.font(DETAIL_FONT)
            self.head.create_text(
                x0 + width / 2, self.head_h / 2 + 11 * scale,
                text=fit(detail_font, column.detail, width - pad), font=detail_font,
                fill=config.COLOR_TEXT_MUTED,
            )
            if index:
                for canvas, height in ((self.head, self.head_h), (self.body, content_h),
                                       (self.foot, self.row_h)):
                    canvas.create_line(x0, 4 * scale if canvas is self.head else 0, x0, height,
                                       fill=GRID_COLOR)

        self._side_titles = []
        self._cells = []
        for r, row in enumerate(self.rows):
            y0 = r * self.row_h
            middle = y0 + self.row_h / 2
            self.side.create_rectangle(0, y0, side_w, y0 + self.row_h, fill="", width=0,
                                       tags=(f"row{r}",))
            self.body.create_rectangle(0, y0, content_w, y0 + self.row_h, fill="", width=0,
                                       tags=(f"row{r}",))
            detail_font = self.font(DETAIL_FONT)
            detail_w = detail_font.measure(row.detail) + pad if row.detail else 0
            if row.detail:
                self.side.create_text(side_w - pad, middle, text=row.detail, anchor="e",
                                      font=detail_font, fill=config.COLOR_TEXT_MUTED)
            title_font = self.font(config.FONT_BODY)
            self._side_titles.append(self.side.create_text(
                pad, middle, text=fit(title_font, row.title, side_w - 2 * pad - detail_w),
                anchor="w", font=title_font, fill=config.COLOR_TEXT,
            ))
            self._cells.append([
                self._draw_cell(self.body, index, middle, cell)
                for index, cell in enumerate(row.cells[: len(self.columns)])
            ])
            for canvas, width in ((self.side, side_w), (self.body, content_w)):
                canvas.create_line(0, y0 + self.row_h, width, y0 + self.row_h, fill=GRID_COLOR)

        self._foot_cells = []
        if self.footer is not None:
            self.foot_corner.create_text(
                pad, self.row_h / 2, text=self.footer.title, anchor="w",
                font=self.font(config.FONT_BODY), fill=config.COLOR_TEXT_MUTED,
            )
            self._foot_cells = [
                self._draw_cell(self.foot, index, self.row_h / 2, cell)
                for index, cell in enumerate(self.footer.cells[: len(self.columns)])
            ]
            for widget in (self.foot_rule, self.foot_corner, self.foot):
                widget.grid()
        else:
            for widget in (self.foot_rule, self.foot_corner, self.foot):
                widget.grid_remove()

        self._hover_box = self.body.create_rectangle(
            0, 0, 0, 0, outline=config.COLOR_ACCENT, width=1.6 * scale, state="hidden"
        )
        self.head.configure(scrollregion=(0, 0, content_w, self.head_h))
        self.body.configure(scrollregion=(0, 0, content_w, content_h))
        self.side.configure(scrollregion=(0, 0, side_w, content_h))
        self.foot.configure(scrollregion=(0, 0, content_w, self.row_h))
        self._sync_bars()
        self.after_idle(self._sync_bars)  # again once Tk has laid the canvases out for real

    def _draw_cell(self, canvas: tk.Canvas, index: int, middle: float, cell: Cell) -> tuple[int, int]:
        column = self.columns[index]
        x0, width = self._xs[index], column.width * self.scale
        font = self.font(STRONG_FONT if column.strong else CELL_FONT)
        text = canvas.create_text(
            x0 + width / 2, middle, text=fit(font, cell.text, width - CELL_PAD * self.scale),
            font=font, fill=TONES.get(cell.tone, config.COLOR_TEXT),
        )
        badge = canvas.create_text(
            x0 + width - 7 * self.scale, middle - self.row_h / 2 + 6 * self.scale,
            text=cell.badge, anchor="ne", font=self.font(BADGE_FONT), fill=config.COLOR_ERROR,
        )
        return text, badge

    def _refresh_values(self) -> None:
        for r, row in enumerate(self.rows):
            for index, cell in enumerate(row.cells[: len(self.columns)]):
                self._update_cell(self.body, self._cells[r][index], index, cell)
        if self.footer is not None:
            for index, cell in enumerate(self.footer.cells[: len(self.columns)]):
                self._update_cell(self.foot, self._foot_cells[index], index, cell)

    def _update_cell(self, canvas: tk.Canvas, items: tuple[int, int], index: int, cell: Cell) -> None:
        column = self.columns[index]
        font = self.font(STRONG_FONT if column.strong else CELL_FONT)
        text, badge = items
        canvas.itemconfigure(
            text, text=fit(font, cell.text, column.width * self.scale - CELL_PAD * self.scale),
            fill=TONES.get(cell.tone, config.COLOR_TEXT),
        )
        canvas.itemconfigure(badge, text=cell.badge)

    def _xview(self, *args) -> None:
        for canvas in (self.head, self.body, self.foot):
            canvas.xview(*args)
        self._sync_bars()

    def _yview(self, *args) -> None:
        for canvas in (self.side, self.body):
            canvas.yview(*args)
        self._sync_bars()

    def _sync_bars(self) -> None:
        for bar, (first, last) in ((self.hbar, self.body.xview()), (self.vbar, self.body.yview())):
            bar.set(first, last)
            if first <= 0.001 and last >= 0.999:
                bar.grid_remove()
            else:
                bar.grid()

    def _wheel(self, event, horizontal: bool = False) -> str:
        # Windows hands out wheel deltas in multiples of 120
        steps = -1 if event.delta > 0 else 1
        steps *= max(1, abs(event.delta) // 120)
        (self._xview if horizontal else self._yview)("scroll", steps, "units")
        return "break"

    def _locate(self, canvas: tk.Canvas, event) -> tuple[int | None, int | None]:
        x, y = canvas.canvasx(event.x), canvas.canvasy(event.y)
        row = int(y // self.row_h) if y >= 0 else None
        if row is not None and row >= len(self.rows):
            row = None
        column = None
        for index, left in enumerate(self._xs):
            if left <= x < left + self.columns[index].width * self.scale:
                column = index
                break
        return row, column

    def _editable(self, row: int | None, column: int | None) -> bool:
        if row is None or column is None or self.on_edit is None:
            return False
        cells = self.rows[row].cells
        return column < len(cells) and cells[column].key is not None

    def _set_hover(self, row: int | None, column: int | None) -> None:
        if row != self._hover_row:
            for canvas in (self.side, self.body):
                if self._hover_row is not None:
                    canvas.itemconfigure(f"row{self._hover_row}", fill="")
                if row is not None:
                    canvas.itemconfigure(f"row{row}", fill=config.COLOR_HOVER)
            self._hover_row = row
        self._hover_col = column
        if not self._xs:
            return
        if self._editable(row, column):
            x0 = self._xs[column]
            y0 = row * self.row_h
            inset = 3 * self.scale
            self.body.coords(self._hover_box, x0 + inset, y0 + inset,
                             x0 + self.columns[column].width * self.scale - inset,
                             y0 + self.row_h - inset)
            self.body.itemconfigure(self._hover_box, state="normal")
            self.body.tag_raise(self._hover_box)
            self.body.configure(cursor="xterm")
        else:
            self.body.itemconfigure(self._hover_box, state="hidden")
            clickable = row is not None and self.on_row is not None and self.rows[row].key is not None
            self.body.configure(cursor="hand2" if clickable else "")

    def _body_motion(self, event) -> None:
        self._set_hover(*self._locate(self.body, event))

    def _side_motion(self, event) -> None:
        row = self._row_at(self.side, event)
        self._set_hover(row, None)
        clickable = row is not None and self.on_row is not None and self.rows[row].key is not None
        self.side.configure(cursor="hand2" if clickable else "")

    def _row_at(self, canvas: tk.Canvas, event) -> int | None:
        y = canvas.canvasy(event.y)
        row = int(y // self.row_h) if y >= 0 else None
        return row if row is not None and row < len(self.rows) else None

    def _head_motion(self, event) -> None:
        _, column = self._locate(self.head, event)
        self._set_head_hover(column)

    def _set_head_hover(self, column: int | None) -> None:
        clickable = (
            column is not None and self.on_column is not None
            and self.columns[column].key is not None
        )
        for index, item in enumerate(self._head_titles):
            hot = clickable and index == column
            self.head.itemconfigure(item, fill=config.COLOR_ACCENT if hot else config.COLOR_TEXT)
        self.head.configure(cursor="hand2" if clickable else "")

    def _body_click(self, event) -> None:
        row, column = self._locate(self.body, event)
        if self._editable(row, column):
            self.begin_edit(row, column)
        elif row is not None and self.on_row is not None and self.rows[row].key is not None:
            self.on_row(self.rows[row].key)

    def _side_click(self, event) -> None:
        row = self._row_at(self.side, event)
        if row is not None and self.on_row is not None and self.rows[row].key is not None:
            self.on_row(self.rows[row].key)

    def _head_click(self, event) -> None:
        _, column = self._locate(self.head, event)
        if column is not None and self.on_column is not None and self.columns[column].key is not None:
            self.on_column(self.columns[column].key)

    def begin_edit(self, row: int, column: int) -> bool:
        """Open an entry over a cell. False if the cell cannot be edited"""
        if self.editing is not None and not self.commit_edit():
            return False
        if not self._editable(row, column):
            return False
        cell = self.rows[row].cells[column]
        width = self.columns[column].width
        self._edit_var = tk.StringVar(value=cell.edit_text)
        # CTk scales width and height itself, so these stay unscaled. The canvas coords below don't
        editor = ctk.CTkEntry(
            self.body, textvariable=self._edit_var, width=width - 10, height=ROW_HEIGHT - 8,
            justify="center", font=CELL_FONT, fg_color=config.COLOR_SURFACE,
            border_color=config.COLOR_ACCENT, border_width=2, corner_radius=8,
            text_color=config.COLOR_TEXT,
        )
        x0 = self._xs[column]
        self.body.create_window(
            x0 + width * self.scale / 2, row * self.row_h + self.row_h / 2, window=editor,
            tags=("editor",),
        )
        self.editor = editor
        self.editing = (row, column)
        editor.bind("<Return>", lambda _e: self._commit_and_move(1, 0))
        editor.bind("<Down>", lambda _e: self._commit_and_move(1, 0))
        editor.bind("<Up>", lambda _e: self._commit_and_move(-1, 0))
        editor.bind("<Tab>", lambda _e: self._commit_and_move(0, 1))
        editor.bind("<Shift-Tab>", lambda _e: self._commit_and_move(0, -1))
        editor.bind("<Escape>", lambda _e: self.close_editor() or "break")
        # destroying the editor fires FocusOut as well. _closing stops that from committing twice
        editor.bind("<FocusOut>", lambda _e: self._closing or self.commit_edit())
        editor.focus_set()
        editor._entry.select_range(0, "end")
        editor._entry.icursor("end")
        self._show_cell(row, column)
        return True

    def commit_edit(self) -> bool:
        """Save what is typed. False, with the entry left open in pink, if it was refused"""
        if self.editing is None or self._edit_var is None:
            return True
        row, column = self.editing
        cell = self.rows[row].cells[column]
        text = self._edit_var.get().strip()
        if text == cell.edit_text.strip():
            self.close_editor()
            return True
        result = self.on_edit(cell.key, text) if self.on_edit else None
        if isinstance(result, str):
            if self.editor is not None:
                self.editor.configure(border_color=config.COLOR_ERROR)
            return False
        if isinstance(result, Cell):
            self.rows[row].cells[column] = result
            self._update_cell(self.body, self._cells[row][column], column, result)
        self.close_editor()
        return True

    def close_editor(self) -> None:
        if self.editor is None:
            return
        self._closing = True
        editor, self.editor = self.editor, None
        self.editing = None
        self.body.delete("editor")
        editor.destroy()
        self._closing = False

    def _commit_and_move(self, down: int, right: int) -> str:
        if self.editing is None:
            return "break"
        row, column = self.editing
        if not self.commit_edit():
            return "break"
        row, column = row + down, column + right
        while 0 <= row < len(self.rows) and 0 <= column < len(self.columns):
            if self.begin_edit(row, column):
                break
            row, column = row + down, column + right
        return "break"

    def _show_cell(self, row: int, column: int) -> None:
        """Scroll so a cell is fully in view"""
        content_w = self._xs[-1] + self.columns[-1].width * self.scale if self._xs else 1
        content_h = max(len(self.rows) * self.row_h, 1)
        left, right = self._xs[column], self._xs[column] + self.columns[column].width * self.scale
        view_left = self.body.canvasx(0)
        view_w = self.body.winfo_width()
        if left < view_left:
            self._xview("moveto", left / content_w)
        elif right > view_left + view_w and view_w > 1:
            self._xview("moveto", (right - view_w) / content_w)
        top, bottom = row * self.row_h, (row + 1) * self.row_h
        view_top = self.body.canvasy(0)
        view_h = self.body.winfo_height()
        if top < view_top:
            self._yview("moveto", top / content_h)
        elif bottom > view_top + view_h and view_h > 1:
            self._yview("moveto", (bottom - view_h) / content_h)
