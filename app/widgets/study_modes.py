"""The three ways to work through a study plan: flashcards, a practice test, and Learn

Each one reads the plan's cards or questions, writes what the student did into plan.progress,
and calls on_change so the plan page can save it
"""

import random
import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from app import config
from app.mathtext import plain
from app.study import Learn, LearnQuestion, StudyPlan, grade_test
from app.widgets import ui
from app.widgets.markdown import Markdown
from app.widgets.sketch import sketch

CARD_HEIGHT = 230
# a card with a graph or diagram on it. The picture is kept short so the card still leaves
# room for the buttons under it on a small window
PICTURE_CARD_HEIGHT = 400
PICTURE_HEIGHT = 170
LEARN_NEXT_MS = 900  # a right answer moves on by itself after this long


def _progress_bar(master) -> ctk.CTkProgressBar:
    bar = ctk.CTkProgressBar(master, height=10, corner_radius=5, fg_color=config.COLOR_SURFACE_ALT,
                             progress_color=config.COLOR_ACCENT)
    bar.set(0)
    return bar


class FlashcardDeck(ctk.CTkFrame):
    def __init__(self, master, plan: StudyPlan, on_change: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.plan = plan
        self.on_change = on_change
        self.order = list(range(len(plan.flashcards)))
        self.position = 0
        self.flipped = False

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x")
        self.count_label = ui.body_label(top, muted=True)
        self.count_label.pack(side="left")
        self.shuffle_btn = ui.link_button(top, "Shuffle", self.shuffle)
        self.shuffle_btn.pack(side="right")
        self.only_learning_var = tk.BooleanVar(value=False)
        self.only_learning_box = ui.checkbox(top, "Only cards I'm still learning",
                                             self.only_learning_var)
        self.only_learning_box.configure(command=self._filter)
        self.only_learning_box.pack(side="right", padx=12)

        self.card = ctk.CTkFrame(self, fg_color=config.COLOR_SURFACE_ALT, height=CARD_HEIGHT,
                                 corner_radius=config.RADIUS_CARD, border_width=0,
                                 border_color=config.COLOR_BORDER, cursor="hand2")
        sketch(self.card, width=1.6, strokes=2, hover=True, hover_color=config.COLOR_ACCENT)
        self.card.pack(fill="x", pady=(10, 10))
        self.card.pack_propagate(False)
        self.side_label = ctk.CTkLabel(self.card, text="", font=config.FONT_SMALL,
                                       text_color=config.COLOR_TEXT_MUTED)
        self.side_label.pack(anchor="w", padx=20, pady=(14, 0))
        self.text_label = Markdown(self.card, font=config.FONT_HEADING, justify="center",
                                   picture_height=PICTURE_HEIGHT)
        self.text_label.pack(expand=True, fill="x", padx=24)
        self.text_label.bind_click(self.flip)
        self.hint_label = ctk.CTkLabel(self.card, text="Click the card to flip it",
                                       font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED)
        self.hint_label.pack(pady=(0, 12))
        for widget in (self.card, self.side_label, self.hint_label):
            widget.bind("<Button-1>", lambda _e: self.flip(), add="+")

        controls = ctk.CTkFrame(self, fg_color="transparent")
        controls.pack(fill="x")
        self.prev_btn = ui.secondary_button(controls, "← Back", lambda: self.step(-1), width=90)
        self.prev_btn.pack(side="left")
        self.next_btn = ui.secondary_button(controls, "Next →", lambda: self.step(1), width=90)
        self.next_btn.pack(side="right")
        self.know_btn = ui.primary_button(controls, "✓ I know it", lambda: self.mark(True),
                                          width=120)
        self.know_btn.pack(side="right", padx=8)
        self.learning_btn = ui.secondary_button(controls, "Still learning",
                                                lambda: self.mark(False), width=120)
        self.learning_btn.pack(side="right")
        self.known_bar = _progress_bar(self)
        self.known_bar.pack(fill="x", pady=(14, 2))
        self.known_label = ui.body_label(self, muted=True, font=config.FONT_SMALL)
        self.known_label.pack(anchor="w")
        self._show()

    @property
    def current(self) -> int | None:
        return self.order[self.position] if self.order else None

    def flip(self) -> None:
        if self.current is None:
            return
        self.flipped = not self.flipped
        self.card._sketch.kick(0.6)
        self._show()

    def step(self, delta: int) -> None:
        if self.order:
            self.position = (self.position + delta) % len(self.order)
            self.flipped = False
            self._show()

    def shuffle(self) -> None:
        random.shuffle(self.order)
        self.position = 0
        self.flipped = False
        self._show()

    def mark(self, known: bool) -> None:
        index = self.current
        if index is None:
            return
        self.plan.set_card_known(index, known)
        self.on_change()
        if self.only_learning_var.get() and known:
            self.order.remove(index)
            self.position = min(self.position, max(0, len(self.order) - 1))
            self.flipped = False
            self._show()
        else:
            self.step(1)

    def _filter(self) -> None:
        known = self.plan.known_cards
        everything = list(range(len(self.plan.flashcards)))
        self.order = [i for i in everything if i not in known] if self.only_learning_var.get() \
            else everything
        self.position = 0
        self.flipped = False
        self._show()

    def _show(self) -> None:
        total = len(self.plan.flashcards)
        known = len(self.plan.known_cards)
        self.known_bar.set(known / total if total else 0)
        self.known_label.configure(text=f"{known} of {total} cards known")
        index = self.current
        if index is None:
            self.count_label.configure(text="")
            self.side_label.configure(text="")
            self.text_label.configure(
                text="Every card is marked as known." if total else "No flashcards in this plan.",
                text_color=config.COLOR_TEXT,
            )
            self.hint_label.configure(text="")
            return
        card = self.plan.flashcards[index]
        self.count_label.configure(text=f"Card {self.position + 1} of {len(self.order)}")
        shown = card.back if self.flipped else card.front
        self.side_label.configure(text="Answer" if self.flipped else "Term")
        self.text_label.configure(
            text=shown,
            text_color=config.COLOR_ACCENT_SOFT if self.flipped else config.COLOR_TEXT,
        )
        self.card.configure(height=PICTURE_CARD_HEIGHT if self.text_label.has_pictures()
                            else CARD_HEIGHT)
        mark = "  ·  ✓ known" if index in self.plan.known_cards else ""
        self.hint_label.configure(text=("Click to see the term" if self.flipped
                                        else "Click the card to flip it") + mark)


class PracticeTest(ctk.CTkFrame):
    def __init__(self, master, plan: StudyPlan, on_change: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self.plan = plan
        self.on_change = on_change
        self.answers: dict[int, tk.IntVar] = {}
        self.choice_buttons: dict[int, list[ctk.CTkRadioButton]] = {}
        self.explanations: dict[int, Markdown] = {}
        self.graded = False

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", pady=(0, 6))
        self.score_label = ui.body_label(top, muted=True)
        self.score_label.pack(side="left")
        self.submit_btn = ui.primary_button(top, "Check my answers", self.check, width=150)
        self.submit_btn.pack(side="right")
        self.retake_btn = ui.secondary_button(top, "Retake", self.retake, width=90)

        self.list = ui.scrollable(self)
        self.list.pack(fill="both", expand=True)
        for number, question in enumerate(plan.questions):
            block = ctk.CTkFrame(self.list, fg_color="transparent")
            block.pack(fill="x", pady=(0, 14))
            # bold number rather than "1." so a question isn't read as a numbered list
            Markdown(block, f"**{number + 1}.** {question.question}",
                     picture_height=PICTURE_HEIGHT + 40).pack(anchor="w", fill="x")
            var = tk.IntVar(value=-1)
            self.answers[number] = var
            buttons = []
            for choice_index, choice in enumerate(question.choices):
                button = ui.radio(block, plain(choice), choice_index, var)
                button.pack(anchor="w", padx=(18, 0), pady=2)
                buttons.append(button)
            self.choice_buttons[number] = buttons
            self.explanations[number] = Markdown(block, font=config.FONT_SMALL,
                                                 color=config.COLOR_TEXT_MUTED,
                                                 picture_height=PICTURE_HEIGHT)
        self._show_best()

    def picked(self) -> dict[int, int]:
        return {i: var.get() for i, var in self.answers.items() if var.get() >= 0}

    def check(self) -> tuple[int, float]:
        right, percent = grade_test(self.plan.questions, self.picked())
        self.graded = True
        for number, question in enumerate(self.plan.questions):
            chosen = self.answers[number].get()
            for choice_index, button in enumerate(self.choice_buttons[number]):
                if choice_index == question.answer:
                    color = config.COLOR_ACCENT
                elif choice_index == chosen:
                    color = config.COLOR_ERROR
                else:
                    color = config.COLOR_TEXT_MUTED
                button.configure(text_color=color, state="disabled",
                                 text_color_disabled=color)
            verdict = "✓ Right." if chosen == question.answer else (
                "✗ Left blank." if chosen < 0 else "✗ Not quite.")
            self.explanations[number].configure(
                text=f"{verdict} {question.explanation}".strip(),
                text_color=config.COLOR_ACCENT_SOFT if chosen == question.answer
                else config.COLOR_ERROR,
            )
            self.explanations[number].pack(anchor="w", fill="x", padx=(18, 0), pady=(2, 0))
        self.plan.record_test(percent)
        self.on_change()
        total = len(self.plan.questions)
        self.score_label.configure(
            text=f"You got {right} of {total} ({percent:.0f}%). Best so far: "
                 f"{self.plan.progress.get('best', 0):.0f}%",
            text_color=config.COLOR_ACCENT if percent >= 80 else config.COLOR_TEXT,
        )
        self.submit_btn.pack_forget()
        self.retake_btn.pack(side="right")
        self.list._parent_canvas.yview_moveto(0)
        return right, percent

    def retake(self) -> None:
        self.graded = False
        for number, var in self.answers.items():
            var.set(-1)
            for button in self.choice_buttons[number]:
                button.configure(state="normal", text_color=config.COLOR_TEXT)
            self.explanations[number].pack_forget()
        self.retake_btn.pack_forget()
        self.submit_btn.pack(side="right")
        self._show_best()

    def _show_best(self) -> None:
        total = len(self.plan.questions)
        best = self.plan.progress.get("best")
        text = f"{total} questions." + (f" Best score {best:.0f}%." if best is not None else
                                        " Answer them all, then check.")
        if not total:
            text = "No practice questions in this plan."
            ui.set_enabled(self.submit_btn, False)
        self.score_label.configure(text=text, text_color=config.COLOR_TEXT_MUTED)


class LearnPanel(ctk.CTkFrame):
    """Quizlet-style Learn: multiple choice first, then type the answer, in rounds of seven"""

    def __init__(self, master, plan: StudyPlan, on_change: Callable[[], None],
                 seed: int | None = None) -> None:
        super().__init__(master, fg_color="transparent")
        self.plan = plan
        self.on_change = on_change
        self.learn = Learn(plan.flashcards, plan.progress.get("learn"), seed)
        self.question: LearnQuestion | None = None
        self._next_after: str | None = None

        self.bar = _progress_bar(self)
        self.bar.pack(fill="x", pady=(4, 2))
        self.progress_label = ui.body_label(self, muted=True, font=config.FONT_SMALL)
        self.progress_label.pack(anchor="w")

        self.box = ctk.CTkFrame(self, fg_color="transparent", corner_radius=config.RADIUS_CARD,
                                border_width=0, border_color=config.COLOR_BORDER)
        sketch(self.box, width=1.4)
        self.box.pack(fill="both", expand=True, pady=(10, 0))
        # scrolls, so a question with a graph in it still shows its answers
        self.inner = ui.scrollable(self.box)
        self.inner.pack(fill="both", expand=True, padx=6, pady=6)
        self.kind_label = ctk.CTkLabel(self.inner, text="", font=config.FONT_SMALL,
                                       text_color=config.COLOR_TEXT_MUTED)
        self.kind_label.pack(anchor="w", padx=22, pady=(14, 0))
        self.prompt_label = Markdown(self.inner, font=config.FONT_HEADING,
                                     picture_height=PICTURE_HEIGHT)
        self.prompt_label.pack(anchor="w", fill="x", padx=22, pady=(4, 10))
        self.answer_area = ctk.CTkFrame(self.inner, fg_color="transparent")
        self.answer_area.pack(fill="x", padx=22)
        self.feedback_label = ctk.CTkLabel(self.inner, text="", font=config.FONT_BODY,
                                           wraplength=560, justify="left")
        self.feedback_label.pack(anchor="w", padx=22, pady=(8, 0))
        self.continue_btn = ui.primary_button(self.inner, "Continue", self.advance, width=110)
        self.choice_buttons: list[ctk.CTkButton] = []
        self.choice_values: dict[ctk.CTkButton, str] = {}  # the card text behind each button
        self.typed_var = tk.StringVar()
        self.typed_entry: ctk.CTkEntry | None = None
        self.advance()

    def _clear_answers(self) -> None:
        for child in self.answer_area.winfo_children():
            child.destroy()
        self.choice_buttons = []
        self.choice_values = {}
        self.typed_entry = None
        self.feedback_label.configure(text="")
        self.continue_btn.pack_forget()

    def _show_progress(self) -> None:
        total = len(self.plan.flashcards)
        self.bar.set(self.learn.learned / total if total else 0)
        self.progress_label.configure(text=f"Learned {self.learn.learned} of {total}")

    def advance(self) -> None:
        if self._next_after is not None:
            self.after_cancel(self._next_after)
            self._next_after = None
        self._clear_answers()
        self._show_progress()
        if not self.plan.flashcards:
            self.kind_label.configure(text="")
            self.prompt_label.configure(text="No cards to learn in this plan.")
            return
        if self.learn.finished:
            self.kind_label.configure(text="All done")
            self.prompt_label.configure(text="You've learned every card. Nice work.")
            ui.secondary_button(self.answer_area, "Start over", self.restart, width=120).pack(
                anchor="w"
            )
            return
        self.question = self.learn.next_question()
        if self.question is None:
            if self.learn.round_size:
                self.kind_label.configure(text="Round done")
                self.prompt_label.configure(
                    text=f"{self.learn.round_right} right this round. "
                         f"{len(self.plan.flashcards) - self.learn.learned} cards to go."
                )
                ui.primary_button(self.answer_area, "Next round", self._new_round,
                                  width=120).pack(anchor="w")
                self.learn.round_size = 0
                return
            self.learn.start_round()
            self.advance()
            return
        q = self.question
        self.prompt_label.configure(text=q.prompt)
        if q.written:
            self.kind_label.configure(text="Type the answer")
            self.typed_var.set("")
            self.typed_entry = ui.entry(self.answer_area, self.typed_var)
            self.typed_entry.pack(fill="x")
            self.typed_entry.bind("<Return>", lambda _e: self.submit_typed(), add="+")
            row = ctk.CTkFrame(self.answer_area, fg_color="transparent")
            row.pack(fill="x", pady=(8, 0))
            ui.primary_button(row, "Check", self.submit_typed, width=90).pack(side="left")
            ui.link_button(row, "I don't know", lambda: self.answer("")).pack(side="left",
                                                                               padx=10)
            self.typed_entry.focus_set()
        else:
            self.kind_label.configure(text="Pick the answer")
            for choice in q.choices:
                button = ui.secondary_button(self.answer_area, plain(choice),
                                             lambda c=choice: self.answer(c), anchor="w")
                button.pack(fill="x", pady=3)
                self.choice_buttons.append(button)
                self.choice_values[button] = choice

    def _new_round(self) -> None:
        self.learn.start_round()
        self.advance()

    def restart(self) -> None:
        self.learn.reset()
        self._save()
        self.learn.start_round()
        self.advance()

    def submit_typed(self) -> None:
        self.answer(self.typed_var.get())

    def answer(self, given: str) -> bool:
        q = self.question
        if q is None:
            return False
        right = self.learn.answer(q, given)
        self.question = None
        self._save()
        for button in self.choice_buttons:
            text = self.choice_values.get(button, button.cget("text"))
            if text == q.answer:
                button.configure(border_color=config.COLOR_ACCENT,
                                 text_color=config.COLOR_ACCENT)
            elif text == given:
                button.configure(border_color=config.COLOR_ERROR, text_color=config.COLOR_ERROR)
            ui.set_enabled(button, False)
        if self.typed_entry is not None:
            self.typed_entry.configure(state="disabled")
        if right:
            self.feedback_label.configure(text="✓ Right!", text_color=config.COLOR_ACCENT)
            self._next_after = self.after(LEARN_NEXT_MS, self.advance)
        else:
            self.feedback_label.configure(
                text=f"✗ Not quite. The answer is: {plain(q.answer)}\nYou'll see this one again.",
                text_color=config.COLOR_ERROR,
            )
            self.continue_btn.pack(anchor="w", padx=22, pady=(8, 14))
        self._show_progress()
        return right

    def _save(self) -> None:
        self.plan.progress["learn"] = self.learn.saved_levels()
        self.on_change()
