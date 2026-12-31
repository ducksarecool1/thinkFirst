import tkinter as tk
from collections.abc import Callable
from datetime import date, datetime, time, timedelta

import customtkinter as ctk

from app import config
from app.notes import (
    MAX_ITEMS, MAX_NOTE_BODY, MAX_NOTE_TITLE, NOTE_COLORS, ChecklistItem, Note, NotesStore,
    format_reminder, move, ordered,
)
from app.widgets import ui
from app.widgets.calendar import MonthCalendar
from app.widgets.sketch import mix, sketch, sketch_toggle

CARD_WIDTH = 236
CARD_GAP = 12
SAVE_MS = 400


def _flat_entry(master, color: str, font=config.FONT_BODY, **kwargs) -> ctk.CTkEntry:
    kwargs.setdefault("text_color", config.COLOR_TEXT)
    return ctk.CTkEntry(master, fg_color=color, border_width=0, font=font, corner_radius=6,
                        height=28, placeholder_text_color=config.COLOR_TEXT_MUTED, **kwargs)


def _small_link(master, text: str, command, **kwargs) -> ctk.CTkButton:
    kwargs.setdefault("text_color", config.COLOR_TEXT_MUTED)
    return ctk.CTkButton(master, text=text, command=command, fg_color="transparent",
                         hover_color=config.COLOR_HOVER, font=config.FONT_SMALL, width=10,
                         height=24, corner_radius=8, **kwargs)


class NoteCard(ctk.CTkFrame):
    def __init__(self, board: "NotesBoard", master, note: Note) -> None:
        self.board = board
        self.note = note
        color = NOTE_COLORS[note.color]
        super().__init__(master, fg_color=color, corner_radius=16, width=CARD_WIDTH,
                         border_width=0, border_color=mix(color, config.COLOR_LINE, 0.35))
        sketch(self, width=1.3, hover=True, hover_color=config.COLOR_PURPLE)
        self.color = color
        inner_pad = 12

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=inner_pad, pady=(10, 0))
        self.grip = ctk.CTkLabel(top, text="⠿", font=(config.FONT_SANS, 18), width=18,
                                 text_color=config.COLOR_TEXT_MUTED, cursor="fleur")
        self.grip.pack(side="left")
        for event, handler in (("<ButtonPress-1>", board.start_drag),
                               ("<B1-Motion>", board.drag_motion),
                               ("<ButtonRelease-1>", board.end_drag)):
            self.grip.bind(event, lambda e, h=handler: h(self, e))
        self.pin_btn = _small_link(
            top, "★ Pinned" if note.pinned else "☆ Pin", self._toggle_pin,
            text_color=config.COLOR_ACCENT if note.pinned else config.COLOR_TEXT_MUTED,
        )
        self.pin_btn.pack(side="right")

        # CTk hides the placeholder when a textvariable is set
        self.title_entry = _flat_entry(self, color, font=(config.FONT_SANS_BOLD, 15, "bold"),
                                       placeholder_text="Title")
        if note.title:
            self.title_entry.insert(0, note.title)
        self.title_entry.pack(fill="x", padx=inner_pad - 4, pady=(2, 0))
        self.title_entry.bind("<KeyRelease>", lambda _e: self._title_changed(), add="+")

        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.pack(fill="x", padx=inner_pad - 4)
        if note.checklist:
            self._build_checklist()
        else:
            self.body_box = ctk.CTkTextbox(
                self.content, height=self._body_height(), fg_color=color, border_width=0,
                text_color=config.COLOR_TEXT, font=config.FONT_BODY, wrap="word",
                corner_radius=6, activate_scrollbars=False,
            )
            self.body_box.insert("1.0", note.body)
            self.body_box.pack(fill="x")
            self.body_box.bind("<KeyRelease>", lambda _e: self._body_changed(), add="+")

        self.reminder_row = ctk.CTkFrame(self, fg_color="transparent")
        if note.reminder is not None:
            self.reminder_row.pack(fill="x", padx=inner_pad, pady=(4, 0))
            done = note.reminded
            chip = _small_link(
                self.reminder_row, f"Reminder: {format_reminder(note.reminder)}",
                lambda: board.edit_reminder(note),
                text_color=config.COLOR_TEXT_MUTED if done else config.COLOR_ACCENT_SOFT,
            )
            chip.pack(side="left")
            _small_link(self.reminder_row, "✕", lambda: board.set_reminder(note.id, None)).pack(
                side="left"
            )

        self.palette = ctk.CTkFrame(self, fg_color="transparent")
        for name, swatch in NOTE_COLORS.items():
            dot = ctk.CTkButton(
                self.palette, text="", width=16, height=16, corner_radius=8, fg_color=swatch,
                hover_color=mix(swatch, config.COLOR_LINE, 0.3),
                border_width=2 if name == note.color else 1,
                border_color=config.COLOR_ACCENT if name == note.color else config.COLOR_BORDER,
                command=lambda n=name: board.set_color(note.id, n),
            )
            dot.pack(side="left", padx=1)

        tools = self.tools = ctk.CTkFrame(self, fg_color="transparent")
        tools.pack(fill="x", padx=inner_pad - 6, pady=(2, 8))
        self.remind_btn = _small_link(tools, "Remind", lambda: board.edit_reminder(note))
        self.remind_btn.pack(side="left")
        self.color_btn = _small_link(tools, "Colour", self._toggle_palette)
        self.color_btn.pack(side="left")
        self.kind_btn = _small_link(tools, "Make text" if note.checklist else "Make list",
                                    lambda: board.make_checklist(note.id, not note.checklist))
        self.kind_btn.pack(side="left")
        self.delete_btn = _small_link(tools, "Delete", lambda: board.delete(note.id),
                                      text_color=config.COLOR_ERROR)
        self.delete_btn.pack(side="right")

    def _body_height(self) -> int:
        # Estimate wrapped lines
        lines = sum(max(1, -(-len(line) // 24)) for line in self.note.body.split("\n"))
        return max(3, min(14, lines + 1)) * 20

    def _build_checklist(self) -> None:
        self.item_vars: list[tk.BooleanVar] = []
        todo = [i for i, item in enumerate(self.note.items) if not item.done]
        done = [i for i, item in enumerate(self.note.items) if item.done]
        for index in todo:
            self._item_row(index)
        self.new_item = _flat_entry(self.content, self.color, placeholder_text="+ List item")
        self.new_item.pack(fill="x", pady=(2, 2))
        self.new_item.bind("<Return>", lambda _e: self._add_item(), add="+")
        if done:
            ctk.CTkLabel(self.content, text=f"{len(done)} done", font=config.FONT_SMALL,
                         text_color=config.COLOR_TEXT_MUTED, height=18).pack(anchor="w",
                                                                              pady=(4, 0))
            for index in done:
                self._item_row(index)

    def _item_row(self, index: int) -> None:
        item = self.note.items[index]
        row = ctk.CTkFrame(self.content, fg_color="transparent")
        row.pack(fill="x")
        var = tk.BooleanVar(value=item.done)
        box = ctk.CTkCheckBox(
            row, text="", variable=var, width=22, checkbox_width=18, checkbox_height=18,
            corner_radius=5, border_width=2, fg_color=config.COLOR_ACCENT,
            hover_color=config.COLOR_ACCENT_SOFT, border_color=config.COLOR_TEXT_MUTED,
            checkmark_color=config.COLOR_ON_ACCENT,
            command=lambda: self.board.check_item(self.note.id, index, var.get()),
        )
        sketch_toggle(box)
        box.pack(side="left")
        text_var = tk.StringVar(value=item.text)
        entry = _flat_entry(row, self.color, textvariable=text_var,
                            text_color=config.COLOR_TEXT_MUTED if item.done else config.COLOR_TEXT)
        entry.pack(side="left", fill="x", expand=True)
        text_var.trace_add("write", lambda *_: self._item_text_changed(index, text_var.get()))
        _small_link(row, "✕", lambda: self.board.remove_item(self.note.id, index)).pack(
            side="right"
        )
        self.item_vars.append(var)

    def _add_item(self) -> None:
        text = self.new_item.get().strip()
        if text:
            self.board.add_item(self.note.id, text)

    def _item_text_changed(self, index: int, text: str) -> None:
        if index < len(self.note.items):
            self.note.items[index].text = text
            self.board.queue_save()

    def _title_changed(self) -> None:
        self.note.title = self.title_entry.get()[:MAX_NOTE_TITLE]
        self.board.queue_save()

    def _body_changed(self) -> None:
        self.note.body = self.body_box.get("1.0", "end-1c")[:MAX_NOTE_BODY]
        wanted = self._body_height()
        if int(self.body_box.cget("height")) != wanted:
            self.body_box.configure(height=wanted)
        self.board.queue_save()

    def _toggle_pin(self) -> None:
        self.board.set_pinned(self.note.id, not self.note.pinned)

    def _toggle_palette(self) -> None:
        if self.palette.winfo_manager():
            self.palette.pack_forget()
        else:
            self.palette.pack(fill="x", padx=10, pady=(4, 0), before=self.tools)

    def set_drop_target(self, on: bool) -> None:
        self.configure(border_color=config.COLOR_ACCENT if on
                       else mix(self.color, config.COLOR_LINE, 0.35))


class ReminderDialog(ctk.CTkToplevel):

    def __init__(self, master, note: Note, on_pick: Callable[[datetime | None], None]) -> None:
        super().__init__(master, fg_color=config.COLOR_BG)
        self.title("Reminder")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        self.on_pick = on_pick
        current = note.reminder or (datetime.now().astimezone() + timedelta(hours=1))

        ui.heading_label(self, f"Remind me about {note.label[:40]}").pack(
            anchor="w", padx=18, pady=(12, 4)
        )
        quick = ctk.CTkFrame(self, fg_color="transparent")
        quick.pack(anchor="w", padx=14)
        now = datetime.now().astimezone()
        tomorrow = datetime.combine(date.today() + timedelta(days=1), time(9, 0)).astimezone()
        for text, when in (("In an hour", now + timedelta(hours=1)),
                           ("Tonight 8 PM", datetime.combine(date.today(), time(20, 0)).astimezone()),
                           ("Tomorrow 9 AM", tomorrow),
                           ("Next week", tomorrow + timedelta(days=6))):
            if when > now:
                ui.secondary_button(quick, text, lambda w=when: self._pick(w), width=10,
                                    height=30).pack(side="left", padx=4, pady=4)

        self.calendar = MonthCalendar(self, cell_size=34, title_font=config.FONT_CARD_TITLE)
        self.calendar.pack(padx=18, pady=(8, 4))
        self.calendar.select(current.date())
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(4, 4))
        ui.body_label(row, "Time").pack(side="left", padx=(0, 8))
        self.time_var = tk.StringVar(value=current.strftime("%H:%M"))
        self.time_entry = ui.entry(row, self.time_var, width=90)
        self.time_entry.pack(side="left")
        ui.body_label(row, "24-hour, like 17:30", muted=True, font=config.FONT_SMALL).pack(
            side="left", padx=8
        )
        self.error_label = ui.error_label(self, font=config.FONT_SMALL)
        self.error_label.pack(anchor="w", padx=18)
        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(fill="x", padx=18, pady=(6, 16))
        ui.primary_button(buttons, "Save", self._save, width=90).pack(side="right")
        ui.secondary_button(buttons, "Cancel", self.destroy, width=90).pack(side="right", padx=8)
        if note.reminder is not None:
            ui.link_button(buttons, "Remove reminder", lambda: self._pick(None)).pack(side="left")
        self.after(50, self.grab_set)

    def _save(self) -> None:
        from app.assignments import parse_due_time

        at = parse_due_time(self.time_var.get())
        day = self.calendar.selected
        if at is None or day is None:
            self.error_label.configure(text="Pick a day and type a time like 17:30.")
            return
        when = datetime.combine(day, at).astimezone()
        if when <= datetime.now().astimezone():
            self.error_label.configure(text="Pick a time that hasn't happened yet.")
            return
        self._pick(when)

    def _pick(self, when: datetime | None) -> None:
        self.on_pick(when)
        self.destroy()


TEMPLATES = {
    "Homework list": ("Homework", "storm", ("Write down what's due", "Do the hardest one first",
                                            "Pack it for tomorrow")),
    "Test checklist": ("Before the test", "sage", (
        "List what it covers", "Go through my flashcards", "Take a practice test",
        "Redo what I missed")),
    "Ask in class": ("Questions to ask", "dusk", ()),
}


class NotesBoard(ctk.CTkFrame):
    def __init__(self, master, store: NotesStore, on_saved: Callable[[], None] | None = None,
                 ) -> None:
        super().__init__(master, fg_color="transparent")
        self.store = store
        self.on_saved = on_saved
        self.cards: dict[str, NoteCard] = {}
        self._save_after: str | None = None
        self._columns = 0
        self._drag: NoteCard | None = None
        self._target: NoteCard | None = None
        self._after_target = False

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 8))
        self.new_note_btn = ui.primary_button(bar, "New note", lambda: self.add(False), width=110)
        self.new_note_btn.pack(side="left")
        self.new_list_btn = ui.secondary_button(bar, "New checklist", lambda: self.add(True),
                                                width=130)
        self.new_list_btn.pack(side="left", padx=8)
        self.status_label = ui.body_label(bar, muted=True, font=config.FONT_SMALL)
        self.status_label.pack(side="right")
        ui.body_label(bar, "Drag ⠿ to rearrange", muted=True, font=config.FONT_SMALL).pack(
            side="right", padx=12
        )

        self.grid_area = ui.scrollable(self)
        self.grid_area.pack(fill="both", expand=True)
        self.fill = ui.fill_under(self.grid_area, "note", "Start from a template", [
            (name, lambda n=name: self.add_template(n)) for name in TEMPLATES])
        self.empty = ui.EmptyState(self, config.ASSIGNMENT_ICON_FILE)
        self.empty.set_text("No notes yet. Add a note or a checklist, set reminders, and drag "
                            "notes to reorder them.")
        self.bind("<Configure>", lambda _e: self._maybe_relayout(), add="+")
        store.listeners.append(self._outside_change)

    def destroy(self) -> None:
        if self._outside_change in self.store.listeners:
            self.store.listeners.remove(self._outside_change)
        super().destroy()

    def _outside_change(self) -> None:
        try:
            if self.winfo_exists():
                self.render()
        except tk.TclError:
            pass

    def _column_count(self) -> int:
        width = self.grid_area.winfo_width() or self.winfo_width()
        return max(1, int((width - 20) // (CARD_WIDTH + CARD_GAP))) if width > 50 else 3

    def _maybe_relayout(self) -> None:
        if self._column_count() != self._columns and self.cards:
            self._place_cards()

    def render(self) -> None:
        for card in self.cards.values():
            card.destroy()
        self.cards = {}
        notes = ordered(self.store.notes)
        if not notes:
            self.grid_area._parent_frame.pack_forget()
            self.empty.pack(expand=True, pady=(0, 48))
            return
        self.empty.pack_forget()
        self.grid_area._parent_frame.pack(fill="both", expand=True)
        for note in notes:
            self.cards[note.id] = NoteCard(self, self.grid_area, note)
        self._place_cards()

    def _place_cards(self) -> None:
        self._columns = self._column_count()
        for index, note in enumerate(ordered(self.store.notes)):
            card = self.cards.get(note.id)
            if card is None:
                continue
            row, column = divmod(index, self._columns)
            card.grid(row=row, column=column, padx=(0, CARD_GAP), pady=(0, CARD_GAP), sticky="n")

    def queue_save(self) -> None:
        if self._save_after is not None:
            self.after_cancel(self._save_after)
        self.status_label.configure(text="")
        self._save_after = self.after(SAVE_MS, self.save_now)

    def save_now(self) -> None:
        if self._save_after is not None:
            self.after_cancel(self._save_after)
        self._save_after = None
        ok = self.store.save()
        self.status_label.configure(text="Saved" if ok else "Couldn't save notes")
        if self.on_saved:
            self.on_saved()

    def _changed(self) -> None:
        self.render()
        self.save_now()

    def add(self, checklist: bool) -> Note:
        note = Note(checklist=checklist)
        pinned = sum(1 for n in self.store.notes if n.pinned)
        notes = ordered(self.store.notes)
        self.store.notes = notes[:pinned] + [note] + notes[pinned:]
        self._changed()
        card = self.cards.get(note.id)
        if card is not None:
            card.title_entry.focus_set()
        return note

    def add_template(self, name: str) -> Note:
        title, color, items = TEMPLATES[name]
        note = self.add(True)
        note.title, note.color = title, color
        note.items = [ChecklistItem(text) for text in items]
        self._changed()
        return note

    def delete(self, note_id: str) -> None:
        self.store.notes = [n for n in self.store.notes if n.id != note_id]
        self._changed()

    def set_pinned(self, note_id: str, pinned: bool) -> None:
        note = self.store.find(note_id)
        if note is not None:
            note.pinned = pinned
            self.store.notes = ordered(self.store.notes)
            self._changed()

    def set_color(self, note_id: str, color: str) -> None:
        note = self.store.find(note_id)
        if note is not None and color in NOTE_COLORS:
            note.color = color
            self._changed()

    def make_checklist(self, note_id: str, on: bool) -> None:
        note = self.store.find(note_id)
        if note is not None:
            note.make_checklist(on)
            self._changed()

    def add_item(self, note_id: str, text: str) -> None:
        note = self.store.find(note_id)
        if note is None or len(note.items) >= MAX_ITEMS:
            return
        note.items.append(ChecklistItem(text))
        self._changed()
        card = self.cards.get(note_id)
        if card is not None:
            card.new_item.focus_set()

    def check_item(self, note_id: str, index: int, done: bool) -> None:
        note = self.store.find(note_id)
        if note is not None and index < len(note.items):
            note.items[index].done = done
            self._changed()

    def remove_item(self, note_id: str, index: int) -> None:
        note = self.store.find(note_id)
        if note is not None and index < len(note.items):
            del note.items[index]
            self._changed()

    def edit_reminder(self, note: Note) -> None:
        ReminderDialog(self, note, lambda when: self.set_reminder(note.id, when))

    def set_reminder(self, note_id: str, when: datetime | None) -> None:
        note = self.store.find(note_id)
        if note is not None:
            note.set_reminder(when)
            self._changed()

    def _card_at(self, x_root: int, y_root: int) -> NoteCard | None:
        widget = self.winfo_containing(x_root, y_root)
        while widget is not None and not isinstance(widget, NoteCard):
            widget = getattr(widget, "master", None)
        return widget

    def start_drag(self, card: NoteCard, _event=None) -> None:
        self._drag = card
        self._target = None
        card.configure(fg_color=mix(card.color, config.COLOR_BG, 0.45))

    def drag_motion(self, card: NoteCard, event) -> None:
        if self._drag is None:
            return
        target = self._card_at(event.x_root, event.y_root)
        if target is self._drag:
            target = None
        if target is not self._target:
            if self._target is not None and self._target.winfo_exists():
                self._target.set_drop_target(False)
            if target is not None:
                target.set_drop_target(True)
            self._target = target
        if target is not None:
            middle = target.winfo_rootx() + target.winfo_width() / 2
            self._after_target = event.x_root > middle

    def end_drag(self, card: NoteCard, _event=None) -> None:
        dragged, target = self._drag, self._target
        self._drag = self._target = None
        if dragged is None:
            return
        if target is None:
            dragged.configure(fg_color=dragged.color)
            return
        self.drop(dragged.note.id, target.note.id, self._after_target)

    # Drop note before another
    def drop(self, note_id: str, target_id: str, after: bool = False) -> None:
        moving, target = self.store.find(note_id), self.store.find(target_id)
        if moving is None or target is None or moving is target:
            return
        moving.pinned = target.pinned
        notes = ordered(self.store.notes)
        before_id = target_id
        if after:
            index = next(i for i, n in enumerate(notes) if n.id == target_id)
            later = [n for n in notes[index + 1:] if n.id != note_id]
            before_id = later[0].id if later and later[0].pinned == target.pinned else None
            if before_id is None and target.pinned:
                # After last pinned
                rest = [n for n in notes if not n.pinned and n.id != note_id]
                before_id = rest[0].id if rest else None
        self.store.notes = ordered(move(notes, note_id, before_id))
        self._changed()
