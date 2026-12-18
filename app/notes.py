"""Sticky notes: plain notes and checklists, with colours, pins, a custom order and reminders

Kept on this computer, one list per username, in config.NOTES_FILE. Nothing here touches
widgets, so the board and the reminder clock share it
"""

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime

from app import config

MAX_NOTE_TITLE = 120
MAX_NOTE_BODY = 5000
MAX_ITEMS = 60

# dark sticky-note colours, so white text stays readable on every one
NOTE_COLORS = {
    "default": "#2a302f",
    "coral": "#5c2b29",
    "peach": "#614a19",
    "sand": "#635d19",
    "mint": "#345920",
    "sage": "#16504b",
    "fog": "#2d555e",
    "storm": "#1e3a5f",
    "dusk": "#42275e",
    "blossom": "#5b2245",
    "clay": "#442f19",
}


@dataclass
class ChecklistItem:
    text: str
    done: bool = False


@dataclass
class Note:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    title: str = ""
    body: str = ""
    checklist: bool = False
    items: list[ChecklistItem] = field(default_factory=list)
    color: str = "default"
    pinned: bool = False
    remind_at: str = ""  # ISO time with offset, or "" for none
    reminded: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> "Note":
        note = cls(
            id=str(data.get("id") or uuid.uuid4().hex[:12]),
            title=str(data.get("title") or "")[:MAX_NOTE_TITLE],
            body=str(data.get("body") or "")[:MAX_NOTE_BODY],
            checklist=bool(data.get("checklist")),
            color=data.get("color") if data.get("color") in NOTE_COLORS else "default",
            pinned=bool(data.get("pinned")),
            remind_at=str(data.get("remind_at") or ""),
            reminded=bool(data.get("reminded")),
        )
        for item in data.get("items") or []:
            if isinstance(item, dict) and str(item.get("text", "")).strip():
                note.items.append(ChecklistItem(str(item["text"]), bool(item.get("done"))))
        return note

    @property
    def reminder(self) -> datetime | None:
        if not self.remind_at:
            return None
        try:
            when = datetime.fromisoformat(self.remind_at)
        except ValueError:
            return None
        return when if when.tzinfo else when.astimezone()

    def set_reminder(self, when: datetime | None) -> None:
        self.remind_at = when.astimezone().isoformat(timespec="minutes") if when else ""
        self.reminded = False

    @property
    def label(self) -> str:
        """What a reminder pop-up calls the note"""
        if self.title.strip():
            return self.title.strip()
        if self.checklist and self.items:
            return self.items[0].text
        first = self.body.strip().splitlines()[0] if self.body.strip() else ""
        return first[:60] or "A note"

    def to_text(self) -> str:
        """Checklists as plain text, for turning a list back into a note"""
        return "\n".join(item.text for item in self.items)

    def make_checklist(self, on: bool) -> None:
        if on and not self.checklist:
            self.items = [ChecklistItem(line.strip()) for line in self.body.splitlines()
                          if line.strip()][:MAX_ITEMS]
            self.body = ""
        elif not on and self.checklist:
            self.body = self.to_text()
            self.items = []
        self.checklist = on

    def is_empty(self) -> bool:
        return not (self.title.strip() or self.body.strip() or self.items)


def ordered(notes: list[Note]) -> list[Note]:
    """Pinned notes first; otherwise the order the user dragged them into"""
    return [n for n in notes if n.pinned] + [n for n in notes if not n.pinned]


def move(notes: list[Note], note_id: str, before_id: str | None) -> list[Note]:
    """Take a note out and put it back in front of another one (or at the end)"""
    moving = next((n for n in notes if n.id == note_id), None)
    if moving is None or note_id == before_id:
        return notes
    rest = [n for n in notes if n.id != note_id]
    target = next((i for i, n in enumerate(rest) if n.id == before_id), len(rest))
    return rest[:target] + [moving] + rest[target:]


def due_reminders(notes: list[Note], now: datetime | None = None) -> list[Note]:
    now = now or datetime.now().astimezone()
    return [n for n in notes if not n.reminded and n.reminder is not None and n.reminder <= now]


def upcoming_reminders(notes: list[Note], now: datetime | None = None) -> list[Note]:
    now = now or datetime.now().astimezone()
    found = [n for n in notes if not n.reminded and n.reminder is not None and n.reminder > now]
    return sorted(found, key=lambda n: n.reminder)


def format_reminder(when: datetime, now: datetime | None = None) -> str:
    now = now or datetime.now().astimezone()
    local = when.astimezone()
    hour = local.strftime("%I:%M %p").lstrip("0")
    days = (local.date() - now.date()).days
    if days == 0:
        return f"Today {hour}"
    if days == 1:
        return f"Tomorrow {hour}"
    return f"{local:%b} {local.day}, {hour}"


def _read_all() -> dict:
    try:
        data = json.loads(config.NOTES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load(user: str) -> list[Note]:
    data = _read_all()
    if user in data and isinstance(data[user], list):
        return [Note.from_dict(n) for n in data[user] if isinstance(n, dict)]
    return _from_old_notes_box(user)


def _from_old_notes_box(user: str) -> list[Note]:
    # the study screen used to have one plain notes box. Its text becomes the first note
    try:
        old = json.loads(config.STUDY_NOTES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    text = old.get(user) if isinstance(old, dict) else None
    if isinstance(text, str) and text.strip():
        return [Note(title="Notes", body=text[:MAX_NOTE_BODY])]
    return []


def save(user: str, notes: list[Note]) -> bool:
    if not user:
        return False
    data = _read_all()
    data[user] = [asdict(n) for n in notes]
    try:
        config.NOTES_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.NOTES_FILE.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        return False
    return True


class NotesStore:
    """The signed-in user's notes, held once for the whole app so the board and the reminder
    clock never save over each other's changes"""

    def __init__(self) -> None:
        self.user = ""
        self.notes: list[Note] = []
        self.listeners: list = []  # called with no arguments after a change from outside

    def use(self, user: str) -> None:
        if user != self.user:
            self.user = user
            self.notes = load(user) if user else []

    def save(self) -> bool:
        return save(self.user, self.notes)

    def changed_elsewhere(self) -> None:
        for listener in list(self.listeners):
            listener()

    def find(self, note_id: str) -> Note | None:
        return next((n for n in self.notes if n.id == note_id), None)
