import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from app import config, settings
from app.study_sets import MAX_SET_ITEMS, StudyItem, item_problem
from app.widgets import ui
from app.widgets.rich_text import FormatBar, RichText
from app.widgets.sketch import Animator, card_face, ease_out_cubic, sketch

OUT_MS = 170
IN_MS = 260
SWIPE_PX = 110
TILT_GAP = 0.86  # Card share of the stage
CHIP_LIMIT = 9


class CardMaker(ctk.CTkFrame):

    def __init__(self, master, on_change: Callable[[], None] | None = None) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_change = on_change
        self.cards: list[list[str]] = [["", ""]]
        self.index = 0
        self._filling = False
        self._moving = False
        self._grab: int | None = None
        self._pull = 0.0

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", pady=(0, 8))
        self.count_label = ui.split_label(top)
        self.count_label.pack(side="right")

        self.stage = ctk.CTkFrame(self, fg_color="transparent")
        self.stage.pack(fill="both", expand=True)
        # Cards waiting underneath
        self.under = []
        for depth in (2, 1):
            sheet = ctk.CTkFrame(self.stage, fg_color=config.COLOR_BLUE_DEEP if depth == 2
                                 else config.COLOR_BLUE, corner_radius=config.RADIUS_CARD)
            sketch(sheet, width=1.2)
            sheet.place(relx=0.5, rely=0.02 + 0.035 * depth, anchor="n",
                        relwidth=TILT_GAP - 0.04 * depth, relheight=0.9)
            self.under.append(sheet)
        face = self.face = ctk.CTkFrame(self.stage, fg_color=config.COLOR_BLUE_MID,
                                        corner_radius=config.RADIUS_CARD)
        card_face(face)
        sketch(face, width=1.8, strokes=2, color=config.COLOR_ACCENT)
        self._place(0)

        head = ctk.CTkFrame(face, fg_color="transparent", cursor="sb_h_double_arrow")
        head.pack(fill="x", padx=22, pady=(12, 0))
        term_label = ui.body_label(head, "Term", font=config.FONT_CARD_TITLE)
        term_label.pack(side="left")
        self.delete_btn = ui.link_button(head, "Delete card", self.delete_card,
                                         font=config.FONT_SMALL)
        self.delete_btn.configure(text_color=config.COLOR_TEXT_MUTED)
        self.delete_btn.pack(side="right")
        look = {"font": (config.FONT_SANS, 20), "fg_color": config.COLOR_BLUE_DEEP}
        self.term_box = RichText(face, 88, on_change=self._typed, hint="Front of the card", **look)
        self.term_box.pack(fill="x", padx=22, pady=(4, 6))
        middle = ctk.CTkFrame(face, fg_color="transparent", cursor="sb_h_double_arrow")
        middle.pack(fill="x", padx=22)
        definition_label = ui.body_label(middle, "Definition", font=config.FONT_CARD_TITLE)
        definition_label.pack(side="left")
        self.definition_box = RichText(face, 110, on_change=self._typed,
                                       hint="Back of the card", **look)
        self.definition_box.pack(fill="both", expand=True, padx=22, pady=(4, 20))
        self.format_bar = FormatBar(top, [self.term_box, self.definition_box], headings=False)
        self.format_bar.pack(side="left")
        for name in ("undo", "redo"):
            self.format_bar.buttons[name].pack_forget()
            self.format_bar.buttons[name].pack(side="left", padx=(0, 3))

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(fill="x", pady=(8, 0))
        self.prev_btn = ui.secondary_button(bottom, "←", lambda: self.swipe(-1), width=52)
        self.prev_btn.pack(side="left")
        self.next_btn = ui.secondary_button(bottom, "Next card  →", lambda: self.swipe(1),
                                            width=140)
        self.next_btn.pack(side="right")
        self.strip = ctk.CTkFrame(bottom, fg_color="transparent")
        self.strip.pack()
        self.chips: list[ctk.CTkButton] = []
        self.note = ui.split_label(self, "Tab moves on  |  Drag the card's edge or press "
                                         "Alt + → to swipe", font=config.FONT_SMALL)
        self.note.pack(pady=(4, 0))

        # Drag anywhere but the text
        for widget in (face, head, middle, term_label, definition_label):
            widget.bind("<ButtonPress-1>", self._grab_card, add="+")
            widget.bind("<B1-Motion>", self._drag_card, add="+")
            widget.bind("<ButtonRelease-1>", self._drop_card, add="+")
        for box in (self.term_box, self.definition_box):
            box.text.bind("<Alt-Right>", lambda _e: self._key(1))
            box.text.bind("<Alt-Left>", lambda _e: self._key(-1))
            box.text.bind("<Shift-MouseWheel>", self._wheel)
            box.keys["Control-Return"] = lambda: self.swipe(1)
        self.term_box.keys["Return"] = self.definition_box.focus_set
        self.term_box.keys["Tab"] = self.definition_box.focus_set
        self.definition_box.keys["Tab"] = lambda: self.swipe(1)
        face.bind("<Shift-MouseWheel>", self._wheel, add="+")
        self._show()

    def reset(self) -> None:
        self.cards, self.index = [["", ""]], 0
        self._show()

    @property
    def filled(self) -> list[list[str]]:
        return [card for card in self.cards if any(side.strip() for side in card)]

    # Plain terms for study modes
    def items(self) -> list[StudyItem]:
        return [StudyItem(term.strip(), definition.strip()) for term, definition in self.filled]

    # First unsavable card
    def problem(self) -> str:
        if not self.filled:
            self.jump(0)
            ui.mark_invalid(self.term_box)
            return "Type at least one card first."
        for index, (term, definition) in enumerate(self.cards):
            if not (term.strip() or definition.strip()):
                continue
            wrong = item_problem(term, definition)
            if wrong:
                self.jump(index)
                bad_term = not term.strip() or "the term under" in wrong
                ui.mark_invalid(self.term_box if bad_term else self.definition_box)
                return f"Card {index + 1}: {wrong[0].lower()}{wrong[1:]}"
        return ""

    def delete_card(self) -> None:
        if self._moving:
            return
        del self.cards[self.index]
        if not self.cards:
            self.cards = [["", ""]]
        self.index = min(self.index, len(self.cards) - 1)
        self._show()
        self._changed()

    def jump(self, index: int) -> None:
        if index != self.index and not self._moving:
            self._change(index)

    # Next card, blank at end
    def swipe(self, step: int) -> None:
        if self._moving:
            return
        target = self.index + step
        if target < 0:
            self._slide_back()
            return
        if target >= len(self.cards):
            blank = next((i for i, card in enumerate(self.cards)
                          if not any(side.strip() for side in card)), None)
            if blank is not None or len(self.cards) >= MAX_SET_ITEMS:
                if blank is not None and blank != self.index:
                    self._change(blank)
                    return
                self._slide_back()
                self.face._sketch.kick(0.8)
                self.term_box.focus_set()
                return
            self.cards.append(["", ""])
        self._change(target)

    def _change(self, target: int) -> None:
        side = 1 if target > self.index else -1

        def swap() -> None:
            self.index = target
            self._show()

        if not settings.current.animations or not self.winfo_viewable():
            swap()
            self._place(0)
            self.term_box.focus_set()
            return
        self._moving = True
        start = self._pull
        animator = Animator.of(self)

        def leave(t: float) -> None:
            self._place(start + (-1.15 * side - start) * t)

        def arrive() -> None:
            swap()
            # Raise new card from pile
            animator.tween(IN_MS, lambda t: self._place(0, 1 - t), ease_out_cubic,
                           key=(id(self), "swipe"), done=landed)

        def landed() -> None:
            self._moving = False
            self._place(0)
            self.term_box.focus_set()

        animator.tween(OUT_MS, leave, lambda t: t * t, key=(id(self), "swipe"), done=arrive)

    def _place(self, across: float, sunk: float = 0.0) -> None:
        self._pull = across
        self.face.place(relx=0.5 + across, rely=0.02 + 0.07 * sunk, anchor="n",
                        relwidth=TILT_GAP, relheight=0.9)

    def _slide_back(self) -> None:
        start = self._pull
        Animator.of(self).tween(IN_MS, lambda t: self._place(start * (1 - t)), ease_out_cubic,
                                key=(id(self), "swipe"))

    def _grab_card(self, event) -> None:
        if not self._moving:
            self._grab = event.x_root

    def _drag_card(self, event) -> None:
        if self._grab is not None and not self._moving:
            self._place((event.x_root - self._grab) / max(1, self.stage.winfo_width()))

    def _drop_card(self, event) -> None:
        if self._grab is None or self._moving:
            return
        moved = event.x_root - self._grab
        self._grab = None
        if abs(moved) < self._apply_widget_scaling(SWIPE_PX):
            self._slide_back()
        else:
            self.swipe(1 if moved < 0 else -1)

    def _wheel(self, event) -> str:
        if not self._moving:
            self.swipe(-1 if event.delta > 0 else 1)
        return "break"

    def _key(self, step: int) -> str:
        self.swipe(step)
        return "break"

    def _typed(self) -> None:
        if self._filling:
            return
        self.cards[self.index] = [self.term_box.get(), self.definition_box.get()]
        self._show_strip()
        self._changed()

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    def _show(self) -> None:
        self._filling = True
        term, definition = self.cards[self.index]
        self.term_box.set_markdown(term)
        self.definition_box.set_markdown(definition)
        self._filling = False
        self._show_strip()

    def _show_strip(self) -> None:
        total = len(self.cards)
        ready = len(self.filled)
        self.count_label.configure(text=f"Card {self.index + 1} of {total}  |  {ready} written")
        ui.set_enabled(self.prev_btn, self.index > 0)
        first = max(0, min(self.index - CHIP_LIMIT // 2, total - CHIP_LIMIT))
        shown = range(first, min(total, first + CHIP_LIMIT))
        while len(self.chips) < len(shown):
            chip = ctk.CTkButton(self.strip, text="", width=34, height=34, corner_radius=12,
                                 font=(config.FONT_SANS_BOLD, 14, "bold"), border_width=0)
            self.chips.append(chip)
        for place, chip in enumerate(self.chips):
            if place >= len(shown):
                chip.pack_forget()
                continue
            index = shown[place]
            on = index == self.index
            done = all(side.strip() for side in self.cards[index])
            chip.configure(
                text=str(index + 1), command=lambda i=index: self.jump(i),
                fg_color=config.COLOR_BLUE_HOVER if on else config.COLOR_BLUE_DEEP,
                hover_color=config.COLOR_BLUE_HOVER,
                text_color=config.COLOR_ACCENT if done else config.COLOR_TEXT_MUTED)
            chip.pack(side="left", padx=3)
