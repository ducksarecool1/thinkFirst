# Flashcards, Learn and test modes

import random
import time
import tkinter as tk
from collections.abc import Callable
from typing import Protocol

import customtkinter as ctk

from app import config, settings
from app.mathtext import plain
from app.study_sets import (
    MASTERED, MASTERY_LABELS, QUESTION_TYPES, RATING_LABELS, RATINGS, FlashcardRun,
    ItemProgress, LearnQuestion, LearnRun, QuestionResult, StudyItem, TestQuestion,
    build_test, check_typed, grade_question, next_review_text, rate, test_score, weak_topics,
)
from app.widgets import ui
from app.widgets.markdown import Markdown
from app.widgets.rich_text import FormatBar, RichText
from app.widgets.sketch import Animator, SketchBar, ease_out_expo, mix, sketch

CARD_HEIGHT = 250
PICTURE_CARD_HEIGHT = 400
PICTURE_HEIGHT = 170
FLIP_MS = 360
LEARN_NEXT_MS = 900
TEST_COUNTS = ["5", "10", "15", "20", "30"]
TIMER_CHOICES = ["No timer", "5 min", "10 min", "15 min", "20 min", "30 min", "45 min"]


class SetHost(Protocol):
    can_edit: bool
    ai_available: bool
    studied_today: bool

    def save_progress(self, progress: list[ItemProgress]) -> None: ...
    def record_session(self, mode: str, answered: int, correct: int) -> None: ...
    def edit_item(self, item: StudyItem, term: str, definition: str,
                  done: Callable[[str], None]) -> None: ...
    def ask_grade(self, item_prompt: str, expected: str, accepted: list[str], given: str,
                  done: Callable[[dict | None], None]) -> None: ...
    def ask_explain(self, item_prompt: str, expected: str, given: str,
                    done: Callable[[str], None]) -> None: ...
    def generate_test(self, options: dict, done: Callable[[list[TestQuestion] | None], None]) -> None: ...
    def finish_test(self, questions: list[TestQuestion], results: list[QuestionResult],
                    options: dict, started: float) -> None: ...
    def open_mode(self, mode: str) -> None: ...


def progress_bar(master, height: int = 10) -> SketchBar:
    bar = SketchBar(master, height=height)
    bar.set(0)
    return bar


def pop(label: ctk.CTkLabel, text: str, color: str) -> None:
    label.configure(text=text, text_color=color)
    if not settings.current.animations:
        return
    base = config.FONT_BODY[1]

    def step(t: float) -> None:
        size = round(base + 6 * (1 - t))
        label.configure(font=(config.FONT_SANS_BOLD, size, "bold"))

    Animator.of(label).tween(420, step, ease_out_expo, key=(id(label), "pop"))


# Three-part mastery bar
class MasteryBar(SketchBar):

    def __init__(self, master, height: int = 12) -> None:
        super().__init__(master, height=height)
        self.counts = (0, 0, 0)

    def set(self, new: int, familiar: int, mastered: int) -> None:
        self.counts = (new, familiar, mastered)
        total = new + familiar + mastered
        if not total:
            self.set_parts([])
            return
        self.set_parts([(mastered / total, config.COLOR_ACCENT),
                        (familiar / total, mix(config.COLOR_ACCENT, config.COLOR_BG, 0.55))])


class FlipCard(ctk.CTkFrame):

    def __init__(self, master, on_click: Callable[[], None], on_star: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent", height=CARD_HEIGHT)
        self.pack_propagate(False)
        self.face = ctk.CTkFrame(self, fg_color=config.COLOR_SURFACE_ALT,
                                 corner_radius=config.RADIUS_CARD, border_width=0,
                                 border_color=config.COLOR_BORDER, cursor="hand2")
        sketch(self.face, width=1.6, strokes=2, hover=True, hover_color=config.COLOR_PURPLE)
        self.face.place(relx=0.5, rely=0, anchor="n", relwidth=1, relheight=1)
        top = ctk.CTkFrame(self.face, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(12, 0))
        self.side_label = ctk.CTkLabel(top, text="", font=config.FONT_SMALL,
                                       text_color=config.COLOR_TEXT_MUTED, anchor="w")
        self.side_label.pack(side="left")
        self.star_btn = ctk.CTkButton(
            top, text="☆", width=34, height=30, font=(config.FONT_SANS, 20),
            fg_color="transparent", hover_color=config.COLOR_HOVER,
            text_color=config.COLOR_TEXT_MUTED, command=on_star, corner_radius=10,
        )
        self.star_btn.pack(side="right")
        self.text = Markdown(self.face, font=config.FONT_HEADING, justify="center",
                             picture_height=PICTURE_HEIGHT)
        self.text.pack(expand=True, fill="x", padx=28)
        self.text.bind_click(on_click)
        self.hint = ctk.CTkLabel(self.face, text="", font=config.FONT_SMALL,
                                 text_color=config.COLOR_TEXT_MUTED)
        self.hint.pack(pady=(0, 12))
        for widget in (self.face, self.side_label, self.hint):
            widget.bind("<Button-1>", lambda _e: on_click(), add="+")
        self._turning = False

    def show(self, side: str, text: str, color: str, hint: str, starred: bool) -> None:
        self.side_label.configure(text=side)
        self.text.configure(text=text, text_color=color)
        self.hint.configure(text=hint)
        self.set_star(starred)
        self.configure(height=PICTURE_CARD_HEIGHT if self.text.has_pictures() else CARD_HEIGHT)

    def set_star(self, starred: bool) -> None:
        self.star_btn.configure(text="★" if starred else "☆",
                                text_color=config.COLOR_ACCENT if starred
                                else config.COLOR_TEXT_MUTED)

    def turn(self, swap: Callable[[], None]) -> None:
        if not settings.current.animations or self._turning:
            swap()
            return
        self._turning = True
        swapped = False

        def step(t: float) -> None:
            nonlocal swapped
            # Narrow then widen
            width = abs(1 - 2 * t)
            if t >= 0.5 and not swapped:
                swapped = True
                swap()
            self.face.place_configure(relwidth=max(0.02, width))

        def done() -> None:
            self._turning = False
            self.face.place_configure(relwidth=1)

        Animator.of(self).tween(FLIP_MS, step, lambda t: t, key=(id(self), "flip"), done=done)


class SetFlashcards(ctk.CTkFrame):
    def __init__(self, master, items: list[StudyItem], progress: dict[str, ItemProgress],
                 host: SetHost) -> None:
        super().__init__(master, fg_color="transparent")
        self.items = items
        self.progress = progress
        self.host = host
        self.run: FlashcardRun | None = None
        self._logged = (0, 0)  # Rated and remembered already sent
        self.editing = False

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x")
        self.count_label = ui.split_label(top)
        self.count_label.pack(side="left")
        self.shuffle_btn = ui.link_button(top, "Shuffle", self.shuffle)
        self.shuffle_btn.pack(side="right")
        self.restart_btn = ui.link_button(top, "Start over", self.restart)
        self.restart_btn.pack(side="right", padx=(0, 6))
        self.starred_var = tk.BooleanVar(value=False)
        self.starred_box = ui.checkbox(top, "Starred only", self.starred_var)
        self.starred_box.configure(command=self.restart)
        self.starred_box.pack(side="right", padx=12)

        self.card = FlipCard(self, self.flip, self.toggle_star)
        self.card.pack(fill="both", expand=True, pady=(10, 8))

        # Build editors on first edit
        self.editor = ctk.CTkFrame(self, fg_color="transparent")
        self.term_box = None

        self.controls = ctk.CTkFrame(self, fg_color="transparent")
        self.controls.pack(fill="x")
        self.prev_btn = ui.secondary_button(self.controls, "←", lambda: self.move(-1), width=48)
        self.prev_btn.pack(side="left")
        self.flip_btn = ui.primary_button(self.controls, "Flip  (space)", self.flip, width=130)
        self.flip_btn.pack(side="left", padx=8)
        self.next_btn = ui.secondary_button(self.controls, "→", lambda: self.move(1), width=48)
        self.next_btn.pack(side="left")
        self.edit_btn = ui.link_button(self.controls, "Edit card", self._open_editor)
        self.rating_row = ctk.CTkFrame(self.controls, fg_color="transparent")
        self.rating_buttons: dict[str, ctk.CTkButton] = {}
        for number, rating in enumerate(RATINGS, start=1):
            maker = ui.primary_button if rating == "good" else ui.secondary_button
            button = maker(self.rating_row, "", lambda r=rating: self.rate(r), width=92,
                           height=54)
            button.pack(side="left", padx=3)
            self.rating_buttons[rating] = button

        self.bar = progress_bar(self, 8)
        self.status_label = ui.body_label(self, muted=True, font=config.FONT_SMALL)
        self.keys_label = ui.split_label(
            self, "Space flips  |  ← → move  |  1-4 rate  |  S stars",
            font=config.FONT_SMALL)
        self._pack_footer()

        self.done_panel = ctk.CTkFrame(self, fg_color="transparent")
        self.done_title = ui.heading_label(self.done_panel, "")
        self.done_title.pack(anchor="w")
        self.done_text = ui.body_label(self.done_panel, muted=True, wraplength=520)
        self.done_text.pack(anchor="w", pady=(2, 10))
        done_buttons = ctk.CTkFrame(self.done_panel, fg_color="transparent")
        done_buttons.pack(anchor="w")
        ui.primary_button(done_buttons, "Go again", self.restart, width=110).pack(side="left")
        ui.secondary_button(done_buttons, "Learn these", lambda: host.open_mode("learn"),
                            width=120).pack(side="left", padx=8)
        self.restart()
        ui.on_cramped(self, 290, self._squeeze)

    # Footer packs bottom up
    def _pack_footer(self) -> None:
        self.keys_label.pack(side="bottom", anchor="w")
        self.status_label.pack(side="bottom", anchor="w")
        self.bar.pack(side="bottom", fill="x", pady=(14, 2))

    # Buttons outrank the footer
    def _squeeze(self, tight: bool) -> None:
        if tight:
            for widget in (self.bar, self.status_label, self.keys_label):
                widget.pack_forget()
        else:
            self.card.pack_forget()
            self.controls.pack_forget()
            self._pack_footer()
        self._show()

    def restart(self) -> None:
        self._log_session()
        self._logged = (0, 0)
        self.run = FlashcardRun(self.items, self.progress, self.starred_var.get())
        self._close_editor()
        self._show()

    def shuffle(self) -> None:
        if self.run is not None:
            self.run.shuffle()
            self._show()

    def _log_session(self) -> None:
        if self.run is None or self.run.rated == self._logged[0]:
            return
        answered, right = (self.run.rated - self._logged[0], self.run.remembered - self._logged[1])
        self._logged = (self.run.rated, self.run.remembered)
        self.host.record_session("flashcards", answered, right)

    # Log session on leave
    def leave(self) -> None:
        self._log_session()

    def flip(self) -> None:
        if self.run is None or self.run.current is None or self.editing:
            return
        self.card.turn(lambda: (self.run.flip(), self._show()))

    def move(self, delta: int) -> None:
        if self.run is not None and not self.editing:
            self.run.move(delta)
            self._show()

    def toggle_star(self) -> None:
        if self.run is None or self.run.current is None:
            return
        item = self.run.current
        starred = self.run.toggle_star(item)
        self.card.set_star(starred)
        self.host.save_progress([self.progress[item.id]])

    def rate(self, rating: str) -> None:
        if self.run is None or self.run.current is None or not self.run.flipped:
            return
        item = self.run.current
        self.run.rate(rating)
        self.host.save_progress([self.progress[item.id]])
        if rating == "again":
            self.card.face._sketch.kick(0.8)
        # First card counts the day
        if not self.host.studied_today:
            self._log_session()
        self._show()

    def handle_key(self, key: str) -> bool:
        if self.editing:
            return False
        if key == "space":
            self.flip()
        elif key == "Left":
            self.move(-1)
        elif key == "Right":
            self.move(1)
        elif key in ("1", "2", "3", "4"):
            self.rate(RATINGS[int(key) - 1])
        elif key.lower() == "s":
            self.toggle_star()
        else:
            return False
        return True

    def _build_editor(self) -> None:
        fields = ctk.CTkFrame(self.editor, fg_color="transparent")
        self.term_box = RichText(fields, 100)
        self.definition_box = RichText(fields, 100)
        # Packed first, never cut off
        edit_buttons = ctk.CTkFrame(self.editor, fg_color="transparent")
        edit_buttons.pack(fill="x", side="bottom", pady=(8, 0))
        FormatBar(self.editor, [self.term_box, self.definition_box], headings=False).pack(
            fill="x")
        fields.pack(fill="x")
        for column, (label, box) in enumerate((("Term", self.term_box),
                                               ("Definition", self.definition_box))):
            fields.columnconfigure(column, weight=1, uniform="side")
            ui.body_label(fields, label, muted=True, font=config.FONT_SMALL).grid(
                row=0, column=column, sticky="w")
            box.grid(row=1, column=column, sticky="ew", padx=(0, 0 if column else 12))
        self.save_edit_btn = ui.primary_button(edit_buttons, "Save card", self._save_edit,
                                               width=110)
        self.save_edit_btn.pack(side="right")
        ui.secondary_button(edit_buttons, "Cancel", self._cancel_edit, width=90).pack(
            side="right", padx=8)
        self.edit_error = ui.error_label(edit_buttons, font=config.FONT_SMALL)
        self.edit_error.pack(side="left")

    def _open_editor(self) -> None:
        if self.run is None or self.run.current is None or not self.host.can_edit:
            return
        if self.term_box is None:
            self._build_editor()
        item = self.run.current
        self.editing = True
        for box, text in ((self.term_box, item.term), (self.definition_box, item.definition)):
            box.delete("1.0", "end")
            box.insert("1.0", text)
        self.edit_error.configure(text="")
        self.card.pack_forget()
        self.controls.pack_forget()
        self.editor.pack(fill="x", pady=(10, 8), after=self.count_label.master)
        self.term_box.focus_set()

    def _close_editor(self) -> None:
        self.editing = False
        self.editor.pack_forget()

    def _cancel_edit(self) -> None:
        self._close_editor()
        self._show()

    def _save_edit(self) -> None:
        if self.run is None or self.run.current is None:
            return
        item = self.run.current
        term = self.term_box.get("1.0", "end-1c").strip()
        definition = self.definition_box.get("1.0", "end-1c").strip()
        ui.set_enabled(self.save_edit_btn, False)

        def done(problem: str) -> None:
            ui.set_enabled(self.save_edit_btn, True)
            if problem:
                self.edit_error.configure(text=problem)
                return
            self._close_editor()
            self._show()

        self.host.edit_item(item, term, definition, done)

    def _show(self) -> None:
        run = self.run
        assert run is not None
        total = len(run.order) + run.remembered
        self.bar.set(run.remembered / total if total else 0)
        done = run.finished
        for widget in (self.card, self.controls, self.done_panel, self.editor):
            widget.pack_forget()
        if self.editing:
            self.editor.pack(fill="x", pady=(10, 8), after=self.count_label.master)
        if done:
            self.count_label.configure(text="")
            if not self.items:
                title, text = "No cards yet", "Add a term to this set to start studying it."
            elif self.starred_var.get() and run.rated == 0 and not run.order:
                title, text = "No starred cards", ("Star a card (S, or the star in its corner) "
                                                   "to study it here.")
            else:
                title = "Pass done"
                text = (f"You remembered {run.remembered} card"
                        f"{'' if run.remembered == 1 else 's'}. The ones you rated Again or Hard "
                        "will come back sooner. Learn will quiz you on them.")
            self.done_title.configure(text=title)
            self.done_text.configure(text=text)
            self.done_panel.pack(fill="x", pady=(16, 6), after=self.count_label.master)
            self.status_label.configure(text="")
            return
        if not self.editing:
            # Packed first, card shrinks instead
            self.controls.pack(side="bottom", fill="x")
            self.card.pack(fill="both", expand=True, pady=(10, 8))
        item = run.current
        assert item is not None
        p = self.progress.get(item.id) or ItemProgress(item.id, item.set_id)
        self.count_label.configure(text=f"Card {run.position + 1} of {len(run.order)}"
                                        f"  |  {MASTERY_LABELS[p.mastery]}")
        if run.flipped:
            self.card.show("Definition", item.definition, config.COLOR_ACCENT_SOFT,
                           "How well did you know it?", p.starred)
        else:
            self.card.show("Term", item.term, config.COLOR_TEXT, "Click or press space to flip",
                           p.starred)
        self.rating_row.pack_forget()
        self.flip_btn.pack_forget()
        self.edit_btn.pack_forget()
        if run.flipped:
            for rating, button in self.rating_buttons.items():
                preview = rate(_copy(p), rating)
                button.configure(text=f"{RATING_LABELS[rating]}\n{_short(preview)}")
            self.rating_row.pack(side="left", padx=12, after=self.prev_btn)
        else:
            self.flip_btn.pack(side="left", padx=8, after=self.prev_btn)
        if self.host.can_edit:
            self.edit_btn.pack(side="right")
        self.status_label.configure(text=next_review_text(p))


def _copy(p: ItemProgress) -> ItemProgress:
    return ItemProgress(**{k: getattr(p, k) for k in p.__dataclass_fields__})


def _short(p: ItemProgress) -> str:
    text = next_review_text(p)
    return text.replace("Again in ", "").replace("Due now", "now")


class SetLearn(ctk.CTkFrame):
    def __init__(self, master, items: list[StudyItem], progress: dict[str, ItemProgress],
                 host: SetHost, seed: int | None = None) -> None:
        super().__init__(master, fg_color="transparent")
        self.items = items
        self.progress = progress
        self.host = host
        self.run = LearnRun(items, progress, seed)
        self.question: LearnQuestion | None = None
        self.pending_typed: tuple[LearnQuestion, str] | None = None
        self._next_after: str | None = None
        self._answered = self._right = 0
        self._ask_id = 0

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x")
        self.round_label = ui.body_label(head, muted=True)
        self.round_label.pack(side="left")
        self.counts_label = ui.split_label(head, font=config.FONT_SMALL)
        self.counts_label.pack(side="right")
        self.bar = MasteryBar(self)
        self.bar.pack(fill="x", pady=(6, 4))
        legend = self.legend = ctk.CTkFrame(self, fg_color="transparent")
        legend.pack(anchor="w")
        for text, color in (("● Mastered", config.COLOR_ACCENT),
                            ("● Familiar", mix(config.COLOR_ACCENT, config.COLOR_BG, 0.55)),
                            ("● New", config.COLOR_BORDER)):
            ctk.CTkLabel(legend, text=text, font=config.FONT_SMALL, text_color=color).pack(
                side="left", padx=(0, 14))

        self.box = ctk.CTkFrame(self, fg_color="transparent", corner_radius=config.RADIUS_CARD,
                                border_width=0, border_color=config.COLOR_BORDER)
        sketch(self.box, width=1.4)
        self.box.pack(fill="both", expand=True, pady=(10, 0))
        ui.on_cramped(self, 300, self._squeeze)
        self.inner = ui.scrollable(self.box)
        self.inner.pack(fill="both", expand=True, padx=12, pady=10)
        self.kind_label = ui.SplitLabel(self.inner, text="", font=config.FONT_SMALL,
                                       text_color=config.COLOR_TEXT_MUTED)
        self.kind_label.pack(anchor="w", padx=22, pady=(14, 0))
        self.prompt = Markdown(self.inner, font=config.FONT_HEADING, picture_height=PICTURE_HEIGHT)
        self.prompt.pack(anchor="w", fill="x", padx=22, pady=(4, 6))
        self.statement = Markdown(self.inner, font=(config.FONT_SANS, 17),
                                  color=config.COLOR_ACCENT_SOFT, picture_height=PICTURE_HEIGHT)
        self.answer_area = ctk.CTkFrame(self.inner, fg_color="transparent")
        self.answer_area.pack(fill="x", padx=22, pady=(6, 0))
        self.verdict = ctk.CTkLabel(self.inner, text="", font=config.FONT_BODY, anchor="w")
        self.verdict.pack(anchor="w", padx=22, pady=(10, 0))
        self.why = Markdown(self.inner, font=config.FONT_BODY, color=config.COLOR_TEXT_MUTED)
        self.actions = ctk.CTkFrame(self.inner, fg_color="transparent")
        self.continue_btn = ui.primary_button(self.actions, "Continue  (Enter)", self.advance,
                                              width=150)
        self.continue_btn.pack(side="left")
        self.override_btn = ui.link_button(self.actions, "I was right", self._override)
        self.choice_buttons: list[ctk.CTkButton] = []
        self.typed_var = tk.StringVar()
        self.typed_entry: ctk.CTkEntry | None = None
        self.advance()

    # Room for the question first
    def _squeeze(self, tight: bool) -> None:
        if tight:
            self.legend.pack_forget()
        else:
            self.legend.pack(anchor="w", after=self.bar)

    def leave(self) -> None:
        self._log_session()

    def _log_session(self) -> None:
        if self._answered:
            self.host.record_session("learn", self._answered, self._right)
            self._answered = self._right = 0

    def _clear(self) -> None:
        if self._next_after is not None:
            self.after_cancel(self._next_after)
            self._next_after = None
        for child in self.answer_area.winfo_children():
            child.destroy()
        self.choice_buttons = []
        self.typed_entry = None
        self.statement.pack_forget()
        self.verdict.configure(text="")
        self.why.pack_forget()
        self.actions.pack_forget()
        self.override_btn.pack_forget()
        self.pending_typed = None
        self._ask_id += 1  # Drop stale explanation

    def _show_counts(self) -> None:
        new, familiar, mastered = self.run.counts()
        self.bar.set(new, familiar, mastered)
        total = len(self.items)
        self.counts_label.configure(
            text=f"{familiar} familiar  |  {mastered} of {total} mastered")
        self.round_label.configure(
            text=f"Round {self.run.round_number}" if self.run.round_number else "")

    def advance(self) -> None:
        if self.pending_typed is not None:
            question, given = self.pending_typed
            self.pending_typed = None
            self._apply(question, False, given)
        self._clear()
        self._show_counts()
        if not self.items:
            self.kind_label.configure(text="")
            self.prompt.configure(text="Add some terms to this set to learn them.")
            return
        if self.run.finished:
            self.leave()
            self.kind_label.configure(text="All mastered")
            self.prompt.configure(text="You've mastered every term in this set.")
            row = ctk.CTkFrame(self.answer_area, fg_color="transparent")
            row.pack(anchor="w")
            ui.primary_button(row, "Take a practice test", lambda: self.host.open_mode("test"),
                              width=170).pack(side="left")
            ui.secondary_button(row, "Start over", self.restart, width=110).pack(side="left",
                                                                                 padx=8)
            return
        if self.run.round_done:
            if self.run.round_number:
                self._round_summary()
                return
            self.run.start_round()
            self._show_counts()
        self.question = self.run.next_question()
        if self.question is None:
            return
        q = self.question
        self.prompt.configure(text=q.prompt)
        if q.kind == "mc":
            self.kind_label.configure(text="Pick the definition  |  keys 1-4")
            for number, choice in enumerate(q.choices, start=1):
                button = ui.secondary_button(self.answer_area, f"{number}   {plain(choice)}",
                                             lambda c=choice: self.pick(c), anchor="w")
                button._choice = choice
                button.pack(fill="x", pady=3)
                self.choice_buttons.append(button)
        elif q.kind == "tf":
            self.kind_label.configure(text="True or false?  |  keys T and F")
            self.statement.configure(text=q.statement)
            self.statement.pack(anchor="w", fill="x", padx=22, pady=(0, 6),
                                before=self.answer_area)
            row = ctk.CTkFrame(self.answer_area, fg_color="transparent")
            row.pack(anchor="w")
            for label, value in (("True", True), ("False", False)):
                button = ui.secondary_button(row, label, lambda v=value: self.pick_tf(v),
                                             width=110)
                button._choice = value
                button.pack(side="left", padx=(0, 8))
                self.choice_buttons.append(button)
        else:
            self.kind_label.configure(text="Type the definition")
            self.typed_var.set("")
            self.typed_entry = ui.entry(self.answer_area, self.typed_var)
            self.typed_entry.pack(fill="x")
            self.typed_entry.bind("<Return>", lambda _e: self.submit_typed(), add="+")
            row = ctk.CTkFrame(self.answer_area, fg_color="transparent")
            row.pack(fill="x", pady=(8, 0))
            self.check_btn = ui.primary_button(row, "Check", self.submit_typed, width=90)
            self.check_btn.pack(side="left")
            ui.link_button(row, "I don't know", lambda: self.submit_typed(give_up=True)).pack(
                side="left", padx=10)
            self.typed_entry.focus_set()

    def _round_summary(self) -> None:
        run = self.run
        self.kind_label.configure(text=f"Round {run.round_number} done")
        self.prompt.configure(
            text=f"**{run.round_right} of {run.round_answered}** right, "
                 f"{run.round_level_ups} step{'' if run.round_level_ups == 1 else 's'} up.")
        for index in run.round_items:
            item = self.items[index]
            level = run.level(index)
            row = ctk.CTkFrame(self.answer_area, fg_color="transparent")
            row.pack(fill="x", pady=1)
            color = config.COLOR_ACCENT if level >= MASTERED else (
                config.COLOR_ACCENT_SOFT if level else config.COLOR_TEXT_MUTED)
            ctk.CTkLabel(row, text=MASTERY_LABELS[level], width=96, anchor="w",
                         font=config.FONT_SMALL, text_color=color).pack(side="left")
            ctk.CTkLabel(row, text=plain(item.term), anchor="w", font=config.FONT_BODY,
                         text_color=config.COLOR_TEXT).pack(side="left")
        self.leave()
        self.actions.pack(anchor="w", padx=22, pady=(14, 14))
        self.continue_btn.configure(text="Next round  (Enter)", command=self._next_round)

    def _next_round(self) -> None:
        self.continue_btn.configure(text="Continue  (Enter)", command=self.advance)
        self.run.start_round()
        self.advance()

    def restart(self) -> None:
        for item in self.items:
            p = self.progress.get(item.id)
            if p is not None:
                p.mastery = 0
        self.host.save_progress([self.progress[i.id] for i in self.items if i.id in self.progress])
        self.run.queue = []
        self.run.round_number = 0
        self.advance()

    def pick(self, choice: str) -> None:
        q = self.question
        if q is None or q.kind != "mc" or self.actions.winfo_manager():
            return
        right = choice == q.answer
        for button in self.choice_buttons:
            value = button._choice
            if value == q.answer:
                ui.mark_choice(button, True)
            elif value == choice:
                ui.mark_choice(button, False)
                button._sketch.kick(1.0)
            ui.set_enabled(button, False)
        self._apply(q, right, choice)

    def pick_tf(self, value: bool) -> None:
        q = self.question
        if q is None or q.kind != "tf" or self.actions.winfo_manager():
            return
        right = value == q.statement_true
        for button in self.choice_buttons:
            if button._choice == q.statement_true:
                ui.mark_choice(button, True)
            elif button._choice == value:
                ui.mark_choice(button, False)
            ui.set_enabled(button, False)
        given = q.statement if value else f"not: {q.statement}"
        self._apply(q, right, given)

    def submit_typed(self, give_up: bool = False) -> None:
        q = self.question
        if q is None or q.kind != "typed" or self.typed_entry is None:
            return
        if str(self.typed_entry.cget("state")) == "disabled":
            return
        given = "" if give_up else self.typed_var.get()
        item = self.items[q.index]
        verdict = check_typed(given, item.definition, item.answers)
        self.typed_entry.configure(state="disabled")
        ui.set_enabled(self.check_btn, False)
        if verdict in ("right", "typo"):
            self._apply(q, True, given, note="Right, watch the spelling." if verdict == "typo" else "")
            return
        if verdict == "blank" or not self.host.ai_available:
            self._typed_wrong(q, given, item.explanation)
            return
        # Ask engine on unsure
        self.verdict.configure(text="Checking your answer…", text_color=config.COLOR_TEXT_MUTED)
        ask = self._ask_id

        def judged(result: dict | None) -> None:
            if ask != self._ask_id:
                return
            if result is not None and result.get("correct"):
                self._apply(q, True, given, note="Right, in other words.")
            else:
                why = (result or {}).get("explanation") or item.explanation
                self._typed_wrong(q, given, why, checked=result is not None)

        self.host.ask_grade(item.term, item.definition, item.answers, given, judged)

    # Hold wrong answer for overrule
    def _typed_wrong(self, q: LearnQuestion, given: str, why: str, checked: bool = True) -> None:
        self.pending_typed = (q, given)
        answer = plain(self.items[q.index].definition)
        self.verdict.configure(text=f"✗ Not quite. The answer: {answer}",
                               text_color=config.COLOR_ERROR)
        self.box._sketch.kick(0.7)
        self._show_why(why or ("" if checked else "Couldn't double-check this one."))
        self.actions.pack(anchor="w", padx=22, pady=(10, 14))
        if given.strip():
            self.override_btn.pack(side="left", padx=12)
        self.continue_btn.focus_set()

    def _override(self) -> None:
        if self.pending_typed is None:
            return
        question, given = self.pending_typed
        self.pending_typed = None
        self.actions.pack_forget()
        self.override_btn.pack_forget()
        self.why.pack_forget()
        self._apply(question, True, given, note="Counted as right.")

    def _apply(self, q: LearnQuestion, right: bool, given: str, note: str = "") -> None:
        outcome = self.run.answer(q, right)
        item = self.items[q.index]
        self.host.save_progress([self.progress[item.id]])
        self._answered += 1
        self._right += 1 if right else 0
        if not self.host.studied_today:
            self._log_session()
        self._show_counts()
        if right:
            text = "✓ " + (note or "Right!")
            if outcome.mastered_now:
                text += "  Mastered!"
            elif outcome.leveled_up:
                text += f"  Now {MASTERY_LABELS[outcome.after].lower()}."
            pop(self.verdict, text, config.COLOR_ACCENT)
            self.box._sketch.kick(0.4)
            if q.kind != "typed" or not self.pending_typed:
                self._next_after = self.after(LEARN_NEXT_MS + (500 if outcome.mastered_now else 0),
                                              self.advance)
            return
        if q.kind == "typed":
            return  # Answer already shown
        self.verdict.configure(text="✗ Not quite. You'll see this one again.",
                               text_color=config.COLOR_ERROR)
        self._show_why(item.explanation)
        self.actions.pack(anchor="w", padx=22, pady=(10, 14))
        self.continue_btn.focus_set()
        if self.host.ai_available:
            ask = self._ask_id

            def explained(text: str) -> None:
                if ask == self._ask_id and text:
                    self._show_why(text)

            self.host.ask_explain(f"{item.term}" + (f"\n{q.statement}" if q.kind == "tf" else ""),
                                  item.definition, given, explained)

    def _show_why(self, text: str) -> None:
        if not text:
            self.why.pack_forget()
            return
        self.why.configure(text=f"**Why:** {text}")
        self.why.pack(anchor="w", fill="x", padx=22, pady=(4, 0), before=self.actions
                      if self.actions.winfo_manager() else None)

    def handle_key(self, key: str) -> bool:
        q = self.question
        if key == "Return" and self.actions.winfo_manager():
            self.continue_btn.invoke()
            return True
        if q is None:
            return False
        if q.kind == "mc" and key in ("1", "2", "3", "4"):
            index = int(key) - 1
            if index < len(self.choice_buttons):
                self.pick(self.choice_buttons[index]._choice)
                return True
        if q.kind == "tf" and key.lower() in ("t", "f"):
            self.pick_tf(key.lower() == "t")
            return True
        return False


class SetTest(ctk.CTkFrame):
    def __init__(self, master, items: list[StudyItem], progress: dict[str, ItemProgress],
                 host: SetHost, last_score: float | None = None) -> None:
        super().__init__(master, fg_color="transparent")
        self.items = items
        self.progress = progress
        self.host = host
        self.last_score = last_score
        self.questions: list[TestQuestion] = []
        self.results: list[QuestionResult] = []
        self.options: dict = {}
        self.started = 0.0
        self.deadline: float | None = None
        self._tick_after: str | None = None
        self.inputs: list = []
        self.pending = 0
        self._saved: list | None = None

        self.setup = ui.scrollable(self)
        self.taking = ctk.CTkFrame(self, fg_color="transparent")
        self.results_view = ctk.CTkFrame(self, fg_color="transparent")
        self._build_setup()
        self._build_taking()
        self._build_results()
        self.show_setup()

    def _build_setup(self) -> None:
        s = self.setup
        ui.heading_label(s, "Practice test").pack(anchor="w")
        self.setup_note = ui.body_label(s, muted=True, wraplength=560)
        self.setup_note.pack(anchor="w", pady=(0, 10))
        grid = ctk.CTkFrame(s, fg_color="transparent")
        grid.pack(anchor="w")
        ui.body_label(grid, "Questions").grid(row=0, column=0, sticky="w", padx=(0, 14), pady=4)
        self.count_var = tk.StringVar(value="10")
        ui.option_menu(grid, self.count_var, TEST_COUNTS).grid(row=0, column=1, sticky="w")
        ui.body_label(grid, "Timer").grid(row=1, column=0, sticky="w", padx=(0, 14), pady=4)
        self.timer_var = tk.StringVar(value=TIMER_CHOICES[0])
        ui.option_menu(grid, self.timer_var, TIMER_CHOICES).grid(row=1, column=1, sticky="w")
        ui.body_label(grid, "Types").grid(row=2, column=0, sticky="nw", padx=(0, 14), pady=4)
        types = ctk.CTkFrame(grid, fg_color="transparent")
        types.grid(row=2, column=1, sticky="w", pady=4)
        self.type_vars = {key: tk.BooleanVar(value=key in ("mc", "tf", "short"))
                          for key in QUESTION_TYPES}
        for n, (key, label) in enumerate(QUESTION_TYPES.items()):
            ui.checkbox(types, label, self.type_vars[key]).grid(row=n // 3, column=n % 3,
                                                                sticky="w", padx=(0, 14), pady=2)
        ui.body_label(grid, "Questions from").grid(row=3, column=0, sticky="w", padx=(0, 14),
                                                   pady=4)
        self.source_var = tk.StringVar(value="ai" if self.host.ai_available else "terms")
        sources = ctk.CTkFrame(grid, fg_color="transparent")
        sources.grid(row=3, column=1, sticky="w")
        self.ai_radio = ui.radio(sources, "Fresh questions by AI", "ai", self.source_var)
        self.ai_radio.pack(side="left", padx=(0, 14))
        ui.radio(sources, "This set's terms (instant)", "terms", self.source_var).pack(side="left")
        if not self.host.ai_available:
            ui.set_enabled(self.ai_radio, False)
        row = ctk.CTkFrame(s, fg_color="transparent")
        row.pack(anchor="w", pady=(14, 0))
        self.start_btn = ui.primary_button(row, "Start test", self.start, width=130)
        self.start_btn.pack(side="left")
        self.setup_error = ui.error_label(row, font=config.FONT_SMALL)
        self.setup_error.pack(side="left", padx=12)

    def show_setup(self, message: str = "") -> None:
        self._stop_timer()
        for frame in (self.taking, self.results_view):
            frame.pack_forget()
        self.setup.pack(fill="both", expand=True)
        note = f"{len(self.items)} terms in this set."
        if self.last_score is not None:
            note += f" Your last test: {self.last_score:.0f}%."
        self.setup_note.configure(text=note)
        self.setup_error.configure(text=message)

    def chosen_options(self, weak: list[str] | None = None,
                       focus_ids: set[str] | None = None) -> dict:
        types = [k for k, v in self.type_vars.items() if v.get()]
        timer = self.timer_var.get()
        return {
            "count": int(self.count_var.get()),
            "types": types,
            "minutes": int(timer.split()[0]) if timer[0].isdigit() else 0,
            "source": self.source_var.get(),
            "weak_topics": weak or [],
            "focus_ids": sorted(focus_ids or []),
        }

    def start(self, options: dict | None = None) -> None:
        options = options or self.chosen_options()
        if not options["types"]:
            self.setup_error.configure(text="Pick at least one type of question.")
            return
        if len(self.items) < 2:
            self.setup_error.configure(text="A test needs at least two terms in the set.")
            return
        self.options = options
        if options["source"] == "ai" and self.host.ai_available:
            def made(questions: list[TestQuestion] | None) -> None:
                if questions:
                    self.begin(questions)
                else:
                    # Fall back to terms
                    self.options = {**options, "source": "terms"}
                    self.begin(self._local(self.options))

            self.host.generate_test(options, made)
            return
        self.begin(self._local(options))

    def _local(self, options: dict) -> list[TestQuestion]:
        return build_test(self.items, options["count"], options["types"],
                          focus_item_ids=set(options.get("focus_ids") or []))

    def _build_taking(self) -> None:
        t = self.taking
        top = ctk.CTkFrame(t, fg_color="transparent")
        top.pack(fill="x", pady=(0, 6))
        self.progress_label = ui.body_label(top, muted=True)
        self.progress_label.pack(side="left")
        self.submit_btn = ui.primary_button(top, "Submit test", self.submit, width=130)
        self.submit_btn.pack(side="right")
        self.timer_label = ctk.CTkLabel(top, text="", font=(config.FONT_SANS_BOLD, 16, "bold"),
                                        text_color=config.COLOR_ACCENT_SOFT)
        self.timer_label.pack(side="right", padx=14)
        self.question_list = ui.scrollable(t)
        self.question_list.pack(fill="both", expand=True)

    def begin(self, questions: list[TestQuestion]) -> None:
        self.questions = questions
        self.results = []
        for child in self.question_list.winfo_children():
            child.destroy()
        self.inputs = []
        for number, q in enumerate(questions, start=1):
            self.inputs.append(self._question_block(number, q))
        for frame in (self.setup, self.results_view):
            frame.pack_forget()
        self.taking.pack(fill="both", expand=True)
        self.question_list._parent_canvas.yview_moveto(0)
        self.started = time.monotonic()
        minutes = self.options.get("minutes") or 0
        self.deadline = self.started + minutes * 60 if minutes else None
        self.progress_label.configure(text=f"{len(questions)} questions")
        self._tick()
        self.app_status(f"Practice test started: {len(questions)} questions")

    def app_status(self, text: str) -> None:
        try:
            self.winfo_toplevel().set_status(text)
        except AttributeError:
            pass

    def _question_block(self, number: int, q: TestQuestion):
        block = ctk.CTkFrame(self.question_list, fg_color="transparent")
        block.pack(fill="x", pady=(0, 16), padx=(0, 8))
        ctk.CTkLabel(block, text=f"{number}.  {QUESTION_TYPES[q.type]}", font=config.FONT_SMALL,
                     text_color=config.COLOR_TEXT_MUTED, anchor="w").pack(anchor="w")
        Markdown(block, q.prompt, picture_height=PICTURE_HEIGHT + 40).pack(anchor="w", fill="x")
        holder = ctk.CTkFrame(block, fg_color="transparent")
        holder.pack(fill="x", padx=(16, 0), pady=(4, 0))
        if q.type == "mc":
            var = tk.IntVar(value=-1)
            for index, choice in enumerate(q.choices):
                ui.radio(holder, plain(choice), index, var).pack(anchor="w", pady=2)
            return var
        if q.type == "tf":
            var = tk.StringVar(value="")
            row = ctk.CTkFrame(holder, fg_color="transparent")
            row.pack(anchor="w")
            ui.radio(row, "True", "true", var).pack(side="left", padx=(0, 16))
            ui.radio(row, "False", "false", var).pack(side="left")
            return var
        if q.type == "matching":
            rights = [b for _a, b in q.pairs]
            random.shuffle(rights)
            menus = {}
            for left, _right in q.pairs:
                row = ctk.CTkFrame(holder, fg_color="transparent")
                row.pack(fill="x", pady=2)
                ctk.CTkLabel(row, text=plain(left), font=config.FONT_BODY, width=180, anchor="w",
                             text_color=config.COLOR_TEXT, wraplength=180,
                             justify="left").pack(side="left")
                var = tk.StringVar(value="Pick one")
                menu = ui.option_menu(row, var, [plain(r) for r in rights])
                menu.pack(side="left", fill="x", expand=True)
                menus[left] = (var, {plain(r): r for r in rights})
            return menus
        if q.type == "short":
            var = tk.StringVar()
            ui.entry(holder, var).pack(fill="x")
            return var
        box = ui.textbox(holder, 90)
        box.pack(fill="x")
        return box

    def _response(self, q: TestQuestion, widget):
        if q.type == "mc":
            value = widget.get()
            return value if value >= 0 else None
        if q.type == "tf":
            value = widget.get()
            return None if not value else value == "true"
        if q.type == "matching":
            return {left: lookup.get(var.get()) for left, (var, lookup) in widget.items()
                    if var.get() in lookup}
        if q.type == "short":
            return widget.get()
        return widget.get("1.0", "end-1c")

    def _tick(self) -> None:
        self._tick_after = None
        if self.deadline is None:
            self.timer_label.configure(text="")
            return
        left = self.deadline - time.monotonic()
        if left <= 0:
            self.timer_label.configure(text="Time's up")
            self.submit()
            return
        minutes, seconds = divmod(int(left), 60)
        self.timer_label.configure(
            text=f"{minutes}:{seconds:02d} left",
            text_color=config.COLOR_ERROR if left < 60 else config.COLOR_ACCENT_SOFT)
        self._tick_after = self.after(250, self._tick)

    def _stop_timer(self) -> None:
        if self._tick_after is not None:
            self.after_cancel(self._tick_after)
            self._tick_after = None
        self.deadline = None

    def submit(self) -> None:
        if not self.questions or not self.taking.winfo_manager():
            return
        self._stop_timer()
        self.results = [grade_question(q, self._response(q, w))
                        for q, w in zip(self.questions, self.inputs)]
        self.pending = sum(1 for r in self.results if r.pending)
        for r in self.results:
            if not r.pending:
                continue
            if not self.host.ai_available:
                # No engine, mark wrong
                r.credit = 0.0
                r.feedback = "Couldn't check this one automatically. Compare it with the answer."
                self.pending -= 1
                continue
            self._judge(r)
        self.show_results()

    def _judge(self, result: QuestionResult) -> None:
        q = result.question

        def judged(verdict: dict | None) -> None:
            if verdict is None:
                result.credit = 0.0
                result.feedback = "Couldn't check this one. Compare it with the model answer."
            else:
                result.credit = 1.0 if verdict.get("correct") else 0.0
                result.feedback = verdict.get("explanation") or ""
            self.pending -= 1
            if self.results_view.winfo_manager():
                self.show_results()

        self.host.ask_grade(q.prompt, q.answer_text, q.accepted, str(result.response or ""),
                            judged)

    def _build_results(self) -> None:
        r = self.results_view
        head = ctk.CTkFrame(r, fg_color="transparent")
        head.pack(fill="x")
        self.score_label = ctk.CTkLabel(head, text="", font=config.FONT_DISPLAY,
                                        text_color=config.COLOR_ACCENT)
        self.score_label.pack(side="left")
        summary = ctk.CTkFrame(head, fg_color="transparent")
        summary.pack(side="left", padx=16)
        self.summary_label = ui.body_label(summary, "", wraplength=360)
        self.summary_label.pack(anchor="w")
        self.weak_label = ui.body_label(summary, "", muted=True, wraplength=360,
                                        font=config.FONT_SMALL)
        self.weak_label.pack(anchor="w")
        buttons = ctk.CTkFrame(r, fg_color="transparent")
        buttons.pack(fill="x", pady=(8, 8))
        self.weak_btn = ui.primary_button(buttons, "Generate a new test on my weak areas",
                                          self.weak_test, width=290)
        self.weak_btn.pack(side="left")
        ui.secondary_button(buttons, "Retake this test", lambda: self.begin(self.questions),
                            width=140).pack(side="left", padx=8)
        ui.link_button(buttons, "New test", lambda: self.show_setup()).pack(side="left")
        self.breakdown = ctk.CTkFrame(r, fg_color="transparent")
        self.breakdown.pack(fill="x")
        self.review = ui.scrollable(r)
        self.review.pack(fill="both", expand=True, pady=(8, 0))

    def show_results(self) -> None:
        for frame in (self.setup, self.taking):
            frame.pack_forget()
        self.results_view.pack(fill="both", expand=True)
        percent, right, total = test_score(self.results)
        if self.pending:
            self.score_label.configure(text="…", text_color=config.COLOR_TEXT_MUTED)
            self.summary_label.configure(
                text=f"Checking {self.pending} written answer{'' if self.pending == 1 else 's'}…")
        else:
            self.score_label.configure(
                text=f"{percent:.0f}%",
                text_color=config.COLOR_ACCENT if percent >= 80 else (
                    config.COLOR_ACCENT_SOFT if percent >= 60 else config.COLOR_ERROR))
            self.summary_label.configure(text=f"{right} of {total} fully right."
                                         + (" Nice work." if percent >= 90 else ""))
        weak = weak_topics(self.results) if not self.pending else []
        for child in self.breakdown.winfo_children():
            child.destroy()
        if weak:
            self.weak_label.configure(text="Weak areas: " + ", ".join(t for t, _r, _a in weak[:4]))
            for topic, got, asked in weak[:5]:
                row = ctk.CTkFrame(self.breakdown, fg_color="transparent")
                row.pack(fill="x", pady=1)
                ctk.CTkLabel(row, text=plain(topic), width=200, anchor="w", font=config.FONT_SMALL,
                             text_color=config.COLOR_TEXT).pack(side="left")
                bar = progress_bar(row, 8)
                bar.configure(progress_color=config.COLOR_ERROR, width=180)
                bar.set(got / asked if asked else 0)
                bar.pack(side="left", padx=8)
                ctk.CTkLabel(row, text=f"{got}/{asked}", font=config.FONT_SMALL,
                             text_color=config.COLOR_TEXT_MUTED).pack(side="left")
        else:
            self.weak_label.configure(text="" if self.pending else "No weak areas this time.")
        ui.set_enabled(self.weak_btn, bool(weak) and not self.pending)
        self._fill_review()
        # Save once all judged
        if not self.pending and self.results and self._saved is not self.results:
            self._saved = self.results
            self.last_score = percent
            self.host.finish_test(self.questions, self.results, self.options, self.started)

    def _fill_review(self) -> None:
        for child in self.review.winfo_children():
            child.destroy()
        for number, result in enumerate(self.results, start=1):
            q = result.question
            block = ctk.CTkFrame(self.review, fg_color="transparent")
            block.pack(fill="x", pady=(0, 12), padx=(0, 8))
            if result.pending:
                mark, color = "…", config.COLOR_TEXT_MUTED
            elif result.right:
                mark, color = "✓", config.COLOR_ACCENT
            elif (result.credit or 0) > 0:
                mark, color = "½", config.COLOR_ACCENT_SOFT
            else:
                mark, color = "✗", config.COLOR_ERROR
            top = ctk.CTkFrame(block, fg_color="transparent")
            top.pack(fill="x")
            ctk.CTkLabel(top, text=f"{mark}  {number}.", font=(config.FONT_SANS_BOLD, 15, "bold"),
                         text_color=color).pack(side="left")
            ctk.CTkLabel(top, text=QUESTION_TYPES[q.type], font=config.FONT_SMALL,
                         text_color=config.COLOR_TEXT_MUTED).pack(side="left", padx=8)
            Markdown(block, q.prompt, picture_height=PICTURE_HEIGHT).pack(anchor="w", fill="x")
            yours = self._response_text(q, result.response)
            Markdown(block, f"**Your answer:** {yours}", font=config.FONT_SMALL,
                     color=color).pack(anchor="w", fill="x", padx=(16, 0))
            if not result.right:
                Markdown(block, f"**Answer:** {q.answer_text_for_review()}", font=config.FONT_SMALL,
                         color=config.COLOR_TEXT).pack(anchor="w", fill="x", padx=(16, 0))
            why = result.feedback or q.explanation
            if result.pending:
                why = "Checking…"
            if why:
                Markdown(block, why, font=config.FONT_SMALL, color=config.COLOR_TEXT_MUTED).pack(
                    anchor="w", fill="x", padx=(16, 0))

    @staticmethod
    def _response_text(q: TestQuestion, response) -> str:
        if response is None or response == "" or response == {}:
            return "(left blank)"
        if q.type == "mc":
            return q.choices[response] if isinstance(response, int) and 0 <= response < len(
                q.choices) else "(left blank)"
        if q.type == "tf":
            return "True" if response else "False"
        if q.type == "matching":
            return "; ".join(f"{a} → {b}" for a, b in response.items())
        return str(response)

    def weak_test(self) -> None:
        weak = [topic for topic, _r, _a in weak_topics(self.results)]
        focus = {r.question.item_id for r in self.results if not r.right and r.question.item_id}
        if not weak:
            return
        options = {**self.options, "weak_topics": weak, "focus_ids": sorted(focus),
                   "source": "ai" if self.host.ai_available else "terms"}
        self.start(options)

    def leave(self) -> None:
        self._stop_timer()

    def handle_key(self, key: str) -> bool:
        return False
