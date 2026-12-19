# Study set rules, no widgets

import random
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.assignments import parse_timestamp
from app.study import answer_matches, normalize

MAX_SET_TITLE_LENGTH = 100
MAX_DESCRIPTION_LENGTH = 2000
MAX_TERM_LENGTH = 2000
MAX_DEFINITION_LENGTH = 4000
MAX_SOURCE_CHARS = 60_000
MAX_TOPIC_PROMPT_LENGTH = 500
MAX_ASSIGNMENT_TITLE_LENGTH = 100

MODES = {"flashcards": "Flashcards", "learn": "Learn", "test": "Practice test"}
DIFFICULTIES = {"intro": "Intro", "standard": "Standard", "challenging": "Challenging"}
QUESTION_TYPES = {
    "mc": "Multiple choice", "tf": "True / false", "matching": "Matching",
    "short": "Short answer", "written": "Written",
}
SOURCE_KINDS = {"notes": "Notes", "file": "File", "topic": "Topic", "manual": "Typed by hand"}

# Learn levels per term
MASTERY_LABELS = ("New", "Recognised", "Familiar", "Mastered")
MASTERED = 3
LEARN_ROUND = 7
LEARN_CHOICES = 4
REQUEUE_GAP = 2  # Turns before a miss returns

RATINGS = ("again", "hard", "good", "easy")
RATING_LABELS = {"again": "Again", "hard": "Hard", "good": "Good", "easy": "Easy"}
MIN_EASE, MAX_EASE = 1.3, 5.0
AGAIN_MINUTES = 1
HARD_FIRST_DAYS = 0.25  # About six hours

ASSIGNMENT_STATUSES = {
    "not_started": "Not started", "in_progress": "In progress", "complete": "Complete",
    "overdue": "Overdue",
}
WEAK_TOPIC_BELOW = 0.8  # Weak-topic score cutoff


def _clean_list(values, limit: int = 12) -> list[str]:
    return [str(v).strip() for v in (values or []) if str(v).strip()][:limit]


def _ts(value) -> datetime | None:
    return parse_timestamp(value) if value else None


@dataclass
class StudyItem:
    term: str
    definition: str
    id: str = ""
    set_id: str = ""
    position: int = 0
    answers: list[str] = field(default_factory=list)
    distractors: list[str] = field(default_factory=list)
    explanation: str = ""
    topic: str = ""
    source_ref: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "StudyItem":
        return cls(
            term=str(row.get("term") or "").strip(),
            definition=str(row.get("definition") or "").strip(),
            id=str(row["id"]) if row.get("id") is not None else "",
            set_id=str(row["set_id"]) if row.get("set_id") is not None else "",
            position=int(row.get("position") or 0),
            answers=_clean_list(row.get("answers")),
            distractors=_clean_list(row.get("distractors"), 8),
            explanation=str(row.get("explanation") or "").strip(),
            topic=str(row.get("topic") or "").strip(),
            source_ref=str(row.get("source_ref") or "").strip(),
        )

    def to_row(self, set_id: str, position: int) -> dict:
        return {
            "set_id": int(set_id) if str(set_id).isdigit() else set_id,
            "position": position,
            "term": self.term[:MAX_TERM_LENGTH],
            "definition": self.definition[:MAX_DEFINITION_LENGTH],
            "answers": self.answers[:12],
            "distractors": self.distractors[:8],
            "explanation": self.explanation[:4000],
            "topic": self.topic[:120],
            "source_ref": self.source_ref[:300],
        }

    # Weak-area group
    @property
    def label(self) -> str:
        return self.topic or self.term


def item_problem(term: str, definition: str) -> str:
    if not term.strip():
        return "Write the term (the front of the card)."
    if not definition.strip():
        return "Write the definition (the back of the card)."
    if len(term) > MAX_TERM_LENGTH:
        return f"Keep the term under {MAX_TERM_LENGTH} characters."
    if len(definition) > MAX_DEFINITION_LENGTH:
        return f"Keep the definition under {MAX_DEFINITION_LENGTH} characters."
    return ""


# Clean engine items
def items_from_engine(result: dict) -> list[StudyItem]:
    found, seen = [], set()
    for raw in (result or {}).get("items") or []:
        if not isinstance(raw, dict):
            continue
        item = StudyItem.from_row({k: v for k, v in raw.items() if k not in ("id", "set_id")})
        key = item.term.lower()
        if item_problem(item.term, item.definition) or key in seen:
            continue
        seen.add(key)
        item.distractors = [d for d in item.distractors if d != item.definition]
        found.append(item)
    return found


@dataclass
class StudySet:
    title: str
    id: str = ""
    owner_id: str = ""
    description: str = ""
    language: str = ""
    source_kind: str = "manual"
    source_name: str = ""
    item_count: int = 0
    course_ids: list[str] = field(default_factory=list)
    updated_at: datetime | None = None
    created_at: datetime | None = None

    @classmethod
    def from_row(cls, row: dict) -> "StudySet":
        counts = row.get("study_items") or []
        count = counts[0].get("count", 0) if counts and isinstance(counts[0], dict) else 0
        return cls(
            title=str(row["title"]),
            id=str(row["id"]),
            owner_id=str(row.get("owner_id") or ""),
            description=str(row.get("description") or ""),
            language=str(row.get("language") or ""),
            source_kind=str(row.get("source_kind") or "manual"),
            source_name=str(row.get("source_name") or ""),
            item_count=int(count or 0),
            course_ids=[str(r["course_id"]) for r in row.get("study_set_courses") or []
                        if isinstance(r, dict) and r.get("course_id") is not None],
            updated_at=_ts(row.get("updated_at")),
            created_at=_ts(row.get("created_at")),
        )

    def to_row(self) -> dict:
        return {
            "title": self.title.strip()[:MAX_SET_TITLE_LENGTH],
            "description": self.description[:MAX_DESCRIPTION_LENGTH],
            "language": self.language[:40],
            "source_kind": self.source_kind,
            "source_name": self.source_name[:200],
        }

    def owned_by(self, user_id: str) -> bool:
        return bool(user_id) and self.owner_id == user_id

    def source_text(self) -> str:
        kind = SOURCE_KINDS.get(self.source_kind, "")
        if self.source_kind == "file" and self.source_name:
            return f"From {self.source_name}"
        if self.source_kind == "topic" and self.source_name:
            return f"Topic: {self.source_name}"
        return f"From your {kind.lower()}" if self.source_kind == "notes" else kind


# Validate new set form
def set_form_problem(title: str, source_kind: str, source_text: str) -> str:
    if len(title) > MAX_SET_TITLE_LENGTH:
        return f"Keep the title under {MAX_SET_TITLE_LENGTH} characters."
    if source_kind == "topic":
        if not source_text.strip():
            return "Type a topic, like Photosynthesis, 9th grade level."
        if len(source_text) > MAX_TOPIC_PROMPT_LENGTH:
            return f"Keep the topic under {MAX_TOPIC_PROMPT_LENGTH} characters."
        return ""
    if source_kind == "file" and not source_text.strip():
        return "Choose a file first: .md, .txt, .pdf or .docx."
    if len(source_text.strip()) < 40:
        return "Paste a bit more: a paragraph or two of notes is enough to work from."
    return ""


# Pick fallback set title
def default_title(source_kind: str, source_text: str, source_name: str) -> str:
    if source_kind == "file" and source_name:
        stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", source_name)
        return re.sub(r"[_-]+", " ", stem).strip()[:MAX_SET_TITLE_LENGTH] or "My study set"
    if source_kind == "topic":
        return source_text.strip().split(",")[0][:MAX_SET_TITLE_LENGTH] or "My study set"
    for line in source_text.splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line[:60]
    return "My study set"


# Progress and spaced repetition

@dataclass
class ItemProgress:
    item_id: str
    set_id: str = ""
    mastery: int = 0
    starred: bool = False
    ease: float = 2.5
    interval_days: float = 0.0
    due_at: datetime | None = None
    reps: int = 0
    lapses: int = 0
    correct: int = 0
    wrong: int = 0
    last_seen: datetime | None = None
    user_id: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "ItemProgress":
        return cls(
            item_id=str(row["item_id"]),
            set_id=str(row.get("set_id") or ""),
            mastery=max(0, min(MASTERED, int(row.get("mastery") or 0))),
            starred=bool(row.get("starred")),
            ease=float(row.get("ease") or 2.5),
            interval_days=float(row.get("interval_days") or 0),
            due_at=_ts(row.get("due_at")),
            reps=int(row.get("reps") or 0),
            lapses=int(row.get("lapses") or 0),
            correct=int(row.get("correct") or 0),
            wrong=int(row.get("wrong") or 0),
            last_seen=_ts(row.get("last_seen")),
            user_id=str(row.get("user_id") or ""),
        )

    def to_row(self, user_id: str) -> dict:
        def number(value: str):
            return int(value) if str(value).isdigit() else value

        return {
            "user_id": user_id,
            "item_id": number(self.item_id),
            "set_id": number(self.set_id),
            "mastery": self.mastery,
            "starred": self.starred,
            "ease": round(max(MIN_EASE, min(MAX_EASE, self.ease)), 3),
            "interval_days": round(max(0.0, min(3650.0, self.interval_days)), 4),
            "due_at": self.due_at.isoformat() if self.due_at else None,
            "reps": self.reps,
            "lapses": self.lapses,
            "correct": self.correct,
            "wrong": self.wrong,
            "last_seen": self.last_seen.isoformat() if self.last_seen else None,
        }

    def is_due(self, now: datetime) -> bool:
        return self.due_at is not None and self.due_at <= now

    def seen(self, now: datetime) -> None:
        self.last_seen = now


def now_utc() -> datetime:
    return datetime.now().astimezone()


# Schedule next review, SM-2
def rate(progress: ItemProgress, rating: str, now: datetime | None = None) -> ItemProgress:
    if rating not in RATINGS:
        raise ValueError(f"unknown rating {rating!r}")
    now = now or now_utc()
    p = progress
    first = p.reps == 0
    if rating == "again":
        p.lapses += 1 if not first else 0
        p.reps = 0
        p.interval_days = 0.0
        p.ease = max(MIN_EASE, p.ease - 0.2)
        p.due_at = now + timedelta(minutes=AGAIN_MINUTES)
        p.wrong += 1
    else:
        if rating == "hard":
            p.interval_days = HARD_FIRST_DAYS if first else max(HARD_FIRST_DAYS, p.interval_days * 1.2)
            p.ease = max(MIN_EASE, p.ease - 0.15)
        elif rating == "good":
            if first:
                p.interval_days = 1.0
            elif p.reps == 1:
                p.interval_days = 3.0
            else:
                p.interval_days = max(1.0, p.interval_days * p.ease)
        else:
            p.interval_days = 3.0 if first else max(2.0, p.interval_days * p.ease * 1.3)
            p.ease = min(MAX_EASE, p.ease + 0.15)
        p.reps += 1
        p.correct += 1
        p.due_at = now + timedelta(days=p.interval_days)
        # Recall counts as recognised
        p.mastery = max(p.mastery, 1)
    p.last_seen = now
    return p


def next_review_text(progress: ItemProgress, now: datetime | None = None) -> str:
    if progress.due_at is None:
        return "Not reviewed yet"
    left = progress.due_at - (now or now_utc())
    if left.total_seconds() <= 60:
        return "Due now"
    if left < timedelta(hours=1):
        return f"Again in {max(1, round(left.total_seconds() / 60))} min"
    if left < timedelta(days=1):
        return f"Again in {round(left.total_seconds() / 3600)} h"
    days = round(left.total_seconds() / 86400)
    return f"Again in {days} day{'' if days == 1 else 's'}"


# Order cards for review
def review_order(
    items: list[StudyItem], progress: dict[str, ItemProgress], now: datetime,
    starred_only: bool = False,
) -> list[int]:
    def key(index: int):
        p = progress.get(items[index].id)
        if p is None or p.due_at is None:
            return (1, 0.0, index)
        if p.due_at <= now:
            return (0, (p.due_at - now).total_seconds(), index)
        return (2, (p.due_at - now).total_seconds(), index)

    chosen = [
        i for i, item in enumerate(items)
        if not starred_only or (progress.get(item.id) and progress[item.id].starred)
    ]
    return sorted(chosen, key=key)


# Flashcard pass
class FlashcardRun:

    def __init__(self, items: list[StudyItem], progress: dict[str, ItemProgress],
                 starred_only: bool = False, now: datetime | None = None) -> None:
        self.items = items
        self.progress = progress
        self.starred_only = starred_only
        self.order = review_order(items, progress, now or now_utc(), starred_only)
        self.position = 0
        self.flipped = False
        self.rated = 0
        self.remembered = 0
        self.finished = not self.order

    @property
    def current(self) -> StudyItem | None:
        if self.finished or not self.order:
            return None
        return self.items[self.order[self.position]]

    def progress_for(self, item: StudyItem) -> ItemProgress:
        if item.id not in self.progress:
            self.progress[item.id] = ItemProgress(item.id, item.set_id)
        return self.progress[item.id]

    def move(self, delta: int) -> None:
        if self.order and not self.finished:
            self.position = max(0, min(len(self.order) - 1, self.position + delta))
            self.flipped = False

    def flip(self) -> None:
        if self.current is not None:
            self.flipped = not self.flipped

    def shuffle(self, rng: random.Random | None = None) -> None:
        (rng or random).shuffle(self.order)
        self.position = 0
        self.flipped = False
        self.finished = not self.order

    def toggle_star(self, item: StudyItem | None = None) -> bool:
        item = item or self.current
        if item is None:
            return False
        p = self.progress_for(item)
        p.starred = not p.starred
        return p.starred

    def rate(self, rating: str, now: datetime | None = None) -> ItemProgress | None:
        item = self.current
        if item is None:
            return None
        p = rate(self.progress_for(item), rating, now)
        self.rated += 1
        if rating in ("good", "easy"):
            self.remembered += 1
        index = self.order.pop(self.position)
        if rating == "again":
            self.order.insert(min(len(self.order), self.position + 3), index)
        elif rating == "hard":
            self.order.append(index)
        # End pass or wrap round
        if self.position >= len(self.order):
            self.position = 0
        self.finished = not self.order
        self.flipped = False
        return p


# Learn mode

@dataclass
class LearnQuestion:
    index: int  # Index into LearnRun.items
    kind: str  # "mc", "tf" or "typed"
    prompt: str
    answer: str
    choices: list[str] = field(default_factory=list)
    statement: str = ""  # True or false statement
    statement_true: bool = True


@dataclass
class LearnOutcome:
    right: bool
    before: int
    after: int

    @property
    def leveled_up(self) -> bool:
        return self.after > self.before

    @property
    def mastered_now(self) -> bool:
        return self.after == MASTERED and self.before < MASTERED


# Learn rounds and levels
class LearnRun:

    def __init__(self, items: list[StudyItem], progress: dict[str, ItemProgress],
                 seed: int | None = None) -> None:
        self.items = items
        self.progress = progress
        self.rng = random.Random(seed)
        self.queue: list[int] = []
        self.round_number = 0
        self.round_answered = 0
        self.round_right = 0
        self.round_level_ups = 0
        self.round_items: list[int] = []

    def level(self, index: int) -> int:
        p = self.progress.get(self.items[index].id)
        return p.mastery if p else 0

    # New, familiar, mastered counts
    def counts(self) -> tuple[int, int, int]:
        levels = [self.level(i) for i in range(len(self.items))]
        mastered = sum(1 for lv in levels if lv >= MASTERED)
        new = sum(1 for lv in levels if lv == 0)
        return new, len(levels) - new - mastered, mastered

    @property
    def finished(self) -> bool:
        return bool(self.items) and all(self.level(i) >= MASTERED for i in range(len(self.items)))

    def start_round(self) -> None:
        left = [i for i in range(len(self.items)) if self.level(i) < MASTERED]
        # Partway-up terms first
        left.sort(key=lambda i: (-self.level(i), self.rng.random()))
        self.queue = left[:LEARN_ROUND]
        self.round_items = list(self.queue)
        self.round_number += 1
        self.round_answered = self.round_right = self.round_level_ups = 0

    @property
    def round_done(self) -> bool:
        return not self.queue

    def _wrong_answers(self, item: StudyItem, count: int) -> list[str]:
        own = [d for d in item.distractors if normalize(d) != normalize(item.definition)]
        others = list(dict.fromkeys(
            other.definition for other in self.items
            if other is not item and normalize(other.definition) != normalize(item.definition)
        ))
        self.rng.shuffle(others)
        pool = list(dict.fromkeys(own + others))
        return pool[:count]

    def next_question(self) -> LearnQuestion | None:
        if not self.queue:
            return None
        index = self.queue[0]
        item = self.items[index]
        level = self.level(index)
        wrong = self._wrong_answers(item, LEARN_CHOICES - 1)
        if level == 0 or (level == 1 and not wrong):
            choices = wrong + [item.definition]
            self.rng.shuffle(choices)
            return LearnQuestion(index, "mc", item.term, item.definition, choices)
        if level == 1:
            true = self.rng.random() < 0.5
            shown = item.definition if true else wrong[0]
            return LearnQuestion(index, "tf", item.term, item.definition, statement=shown,
                                 statement_true=true)
        return LearnQuestion(index, "typed", item.term, item.definition)

    def answer(self, question: LearnQuestion, right: bool,
               now: datetime | None = None) -> LearnOutcome:
        item = self.items[question.index]
        p = self.progress.get(item.id)
        if p is None:
            p = self.progress[item.id] = ItemProgress(item.id, item.set_id)
        before = p.mastery
        if self.queue and self.queue[0] == question.index:
            self.queue.pop(0)
        if right:
            p.mastery = min(MASTERED, p.mastery + 1)
            p.correct += 1
            if p.mastery < MASTERED:
                # Requeue for next level
                self.queue.insert(min(len(self.queue), REQUEUE_GAP + 1), question.index)
        else:
            p.mastery = max(0, p.mastery - 1)
            p.wrong += 1
            self.queue.insert(min(len(self.queue), REQUEUE_GAP), question.index)
        p.seen(now or now_utc())
        self.round_answered += 1
        self.round_right += 1 if right else 0
        outcome = LearnOutcome(right, before, p.mastery)
        self.round_level_ups += 1 if outcome.leveled_up else 0
        return outcome


# Compare typed answer
def check_typed(given: str, expected: str, accepted: list[str] | None = None) -> str:
    if not given.strip():
        return "blank"
    targets = [expected, *(accepted or [])]
    typed = normalize(given)
    if any(typed == normalize(t) for t in targets if t):
        return "right"
    if any(answer_matches(given, t) for t in targets if t):
        return "typo"
    return "unsure"


# Practice tests

@dataclass
class TestQuestion:
    type: str
    prompt: str
    choices: list[str] = field(default_factory=list)
    answer_index: int = 0
    answer_bool: bool = False
    answer_text: str = ""
    pairs: list[tuple[str, str]] = field(default_factory=list)
    explanation: str = ""
    topic: str = ""
    item_id: str = ""
    accepted: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: dict) -> "TestQuestion | None":
        if not isinstance(raw, dict) or raw.get("type") not in QUESTION_TYPES:
            return None
        prompt = str(raw.get("prompt") or "").strip()
        if not prompt:
            return None
        pairs = []
        for pair in raw.get("pairs") or []:
            if isinstance(pair, dict):
                left, right = str(pair.get("left") or ""), str(pair.get("right") or "")
            elif isinstance(pair, (list, tuple)) and len(pair) == 2:
                left, right = str(pair[0]), str(pair[1])
            else:
                continue
            if left.strip() and right.strip():
                pairs.append((left.strip(), right.strip()))
        item_id = raw.get("item_id")
        q = cls(
            type=raw["type"], prompt=prompt, choices=_clean_list(raw.get("choices"), 6),
            answer_index=int(raw.get("answer_index") or 0),
            answer_bool=bool(raw.get("answer_bool")),
            answer_text=str(raw.get("answer_text") or "").strip(),
            pairs=pairs, explanation=str(raw.get("explanation") or "").strip(),
            topic=str(raw.get("topic") or "").strip(),
            item_id=str(item_id) if item_id not in (None, 0, "0", "") else "",
            accepted=_clean_list(raw.get("accepted")),
        )
        if q.type == "mc" and not (len(q.choices) >= 2 and 0 <= q.answer_index < len(q.choices)):
            return None
        if q.type == "matching" and len(q.pairs) < 2:
            return None
        if q.type in ("short", "written") and not q.answer_text:
            return None
        return q

    def to_dict(self) -> dict:
        return {
            "type": self.type, "prompt": self.prompt, "choices": self.choices,
            "answer_index": self.answer_index, "answer_bool": self.answer_bool,
            "answer_text": self.answer_text,
            "pairs": [{"left": a, "right": b} for a, b in self.pairs],
            "explanation": self.explanation, "topic": self.topic,
            "item_id": int(self.item_id) if self.item_id.isdigit() else 0,
            "accepted": self.accepted,
        }

    def answer_text_for_review(self) -> str:
        if self.type == "mc":
            return self.choices[self.answer_index]
        if self.type == "tf":
            return "True" if self.answer_bool else "False"
        if self.type == "matching":
            return "; ".join(f"{a} → {b}" for a, b in self.pairs)
        return self.answer_text


def questions_from_engine(result: dict) -> list[TestQuestion]:
    found = []
    for raw in (result or {}).get("questions") or []:
        q = TestQuestion.from_dict(raw)
        if q is not None:
            found.append(q)
    return found


# Build test from terms
def build_test(
    items: list[StudyItem], count: int, types: list[str], rng: random.Random | None = None,
    focus_item_ids: set[str] | None = None,
) -> list[TestQuestion]:
    rng = rng or random.Random()
    types = [t for t in types if t in QUESTION_TYPES] or ["mc"]
    usable = [i for i in items if i.term and i.definition]
    if not usable:
        return []
    focus = [i for i in usable if focus_item_ids and i.id in focus_item_ids]
    rest = [i for i in usable if i not in focus]
    rng.shuffle(focus)
    rng.shuffle(rest)
    pool = focus + rest
    if focus:
        # Weight weak terms double
        pool = focus + focus + rest

    def take() -> StudyItem:
        nonlocal pool
        if not pool:
            pool = focus + rest if focus else list(usable)
            rng.shuffle(pool)
        return pool.pop(0)

    def wrong_for(item: StudyItem, n: int) -> list[str]:
        own = [d for d in item.distractors if normalize(d) != normalize(item.definition)]
        others = [o.definition for o in usable
                  if o is not item and normalize(o.definition) != normalize(item.definition)]
        rng.shuffle(others)
        return list(dict.fromkeys(own + others))[:n]

    questions: list[TestQuestion] = []
    for n in range(count):
        kind = types[n % len(types)]
        if kind == "matching" and len(usable) < 3:
            kind = "mc"
        if kind == "matching":
            chosen = []
            for _ in range(min(4, len(usable))):
                picked = take()
                if all(picked is not c for c in chosen):
                    chosen.append(picked)
            # Top up with unused terms
            for extra in usable:
                if len(chosen) >= min(4, len(usable)):
                    break
                if all(extra is not c for c in chosen):
                    chosen.append(extra)
            questions.append(TestQuestion(
                "matching", "Match each term to its meaning.",
                pairs=[(i.term, i.definition) for i in chosen],
                topic=chosen[0].label, item_id=chosen[0].id,
                explanation="",
            ))
            continue
        item = take()
        if kind == "mc":
            wrong = wrong_for(item, LEARN_CHOICES - 1)
            if not wrong:
                kind = "short"
            else:
                choices = wrong + [item.definition]
                rng.shuffle(choices)
                questions.append(TestQuestion(
                    "mc", item.term, choices=choices, answer_index=choices.index(item.definition),
                    explanation=item.explanation, topic=item.label, item_id=item.id,
                ))
                continue
        if kind == "tf":
            wrong = wrong_for(item, 1)
            true = not wrong or rng.random() < 0.5
            shown = item.definition if true else wrong[0]
            questions.append(TestQuestion(
                "tf", f"**{item.term}**: {shown}", answer_bool=true,
                explanation=item.explanation or f"{item.term}: {item.definition}",
                topic=item.label, item_id=item.id,
            ))
            continue
        if kind == "written":
            questions.append(TestQuestion(
                "written", f"Explain in your own words: **{item.term}**",
                answer_text=item.definition if not item.explanation
                else f"{item.definition}. {item.explanation}",
                explanation=item.explanation, topic=item.label, item_id=item.id,
            ))
            continue
        questions.append(TestQuestion(
            "short", item.term, answer_text=item.definition, accepted=list(item.answers),
            explanation=item.explanation, topic=item.label, item_id=item.id,
        ))
    return questions


@dataclass
class QuestionResult:
    question: TestQuestion
    response: object = None
    # Share right, 0 to 1
    credit: float | None = 0.0
    feedback: str = ""

    @property
    def right(self) -> bool:
        return self.credit is not None and self.credit >= 0.999

    # Awaiting engine grade
    @property
    def pending(self) -> bool:
        return self.credit is None


# Grade without engine
def grade_question(q: TestQuestion, response) -> QuestionResult:
    if q.type == "mc":
        return QuestionResult(q, response, 1.0 if response == q.answer_index else 0.0)
    if q.type == "tf":
        return QuestionResult(q, response, 1.0 if response is q.answer_bool else 0.0)
    if q.type == "matching":
        picked = response if isinstance(response, dict) else {}
        right = sum(1 for a, b in q.pairs if picked.get(a) == b)
        return QuestionResult(q, response, right / len(q.pairs) if q.pairs else 0.0)
    given = str(response or "")
    if q.type == "short":
        verdict = check_typed(given, q.answer_text, q.accepted)
        if verdict in ("right", "typo"):
            return QuestionResult(q, response, 1.0,
                                  "Right, watch the spelling." if verdict == "typo" else "")
        if verdict == "blank":
            return QuestionResult(q, response, 0.0, "Left blank.")
        return QuestionResult(q, response, None)
    if not given.strip():
        return QuestionResult(q, response, 0.0, "Left blank.")
    return QuestionResult(q, response, None)


# Score a test
def test_score(results: list[QuestionResult]) -> tuple[float, int, int]:
    if not results:
        return 0.0, 0, 0
    earned = sum(r.credit or 0.0 for r in results)
    right = sum(1 for r in results if r.right)
    return round(100 * earned / len(results), 1), right, len(results)


# Find weak topics
def weak_topics(results: list[QuestionResult]) -> list[tuple[str, int, int]]:
    asked: Counter = Counter()
    earned: Counter = Counter()
    for r in results:
        topic = r.question.topic or "General"
        asked[topic] += 1
        earned[topic] += r.credit or 0.0
    weak = [
        (topic, round(earned[topic]), asked[topic]) for topic in asked
        if earned[topic] / asked[topic] < WEAK_TOPIC_BELOW
    ]
    weak.sort(key=lambda t: (t[1] / t[2], -t[2]))
    return weak


def missed_item_ids(results: list[QuestionResult]) -> set[str]:
    return {r.question.item_id for r in results if not r.right and r.question.item_id}


# Assignments

@dataclass
class StudyAssignment:
    id: str
    set_id: str
    course_id: str
    title: str
    due_at: datetime
    instructions: str = ""
    student_ids: list[str] | None = None
    modes: list[str] = field(default_factory=lambda: ["learn"])
    min_score: float = 80.0
    set_title: str = ""
    course_title: str = ""
    created_at: datetime | None = None

    @classmethod
    def from_row(cls, row: dict) -> "StudyAssignment":
        study_set = row.get("study_sets") or {}
        course = row.get("courses") or {}
        ids = row.get("student_ids")
        return cls(
            id=str(row["id"]),
            set_id=str(row["set_id"]),
            course_id=str(row["course_id"]),
            title=str(row["title"]),
            due_at=parse_timestamp(row["due_at"]),
            instructions=str(row.get("instructions") or ""),
            student_ids=[str(i) for i in ids] if ids is not None else None,
            modes=[m for m in row.get("modes") or [] if m in MODES] or ["learn"],
            min_score=float(row.get("min_score") if row.get("min_score") is not None else 80),
            set_title=study_set.get("title", "") if isinstance(study_set, dict) else "",
            course_title=course.get("title", "") if isinstance(course, dict) else "",
            created_at=_ts(row.get("created_at")),
        )

    def requirement_text(self) -> str:
        parts = []
        if "flashcards" in self.modes:
            parts.append("review every flashcard")
        if "learn" in self.modes:
            parts.append("master every term in Learn")
        if "test" in self.modes:
            parts.append(f"score {self.min_score:.0f}% or more on a practice test")
        if not parts:
            return ""
        text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        return text[0].upper() + text[1:] + "."

    def is_for(self, student_id: str) -> bool:
        return self.student_ids is None or student_id in self.student_ids


@dataclass
class StudySubmission:
    assignment_id: str
    student_id: str
    status: str = "not_started"
    reviewed: int = 0
    mastered: int = 0
    total: int = 0
    best_score: float | None = None
    completed_at: datetime | None = None
    updated_at: datetime | None = None

    @classmethod
    def from_row(cls, row: dict) -> "StudySubmission":
        best = row.get("best_score")
        return cls(
            assignment_id=str(row["assignment_id"]),
            student_id=str(row["student_id"]),
            status=row.get("status") if row.get("status") in ASSIGNMENT_STATUSES else "not_started",
            reviewed=int(row.get("reviewed") or 0),
            mastered=int(row.get("mastered") or 0),
            total=int(row.get("total") or 0),
            best_score=float(best) if best is not None else None,
            completed_at=_ts(row.get("completed_at")),
            updated_at=_ts(row.get("updated_at")),
        )


def assignment_status(
    assignment: StudyAssignment, submission: StudySubmission | None,
    now: datetime | None = None,
) -> str:
    status = submission.status if submission else "not_started"
    if status != "complete" and (now or now_utc()) > assignment.due_at:
        return "overdue"
    return status


def assignment_form_problem(
    title: str, course_ids: list[str], due_at: datetime | None, modes: list[str],
    min_score_text: str, now: datetime | None = None,
) -> str:
    if not title.strip():
        return "Give the assignment a title."
    if len(title) > MAX_ASSIGNMENT_TITLE_LENGTH:
        return f"Keep the title under {MAX_ASSIGNMENT_TITLE_LENGTH} characters."
    if not course_ids:
        return "Pick at least one class."
    if due_at is None:
        return "Pick a due date on the calendar."
    if due_at <= (now or now_utc()):
        return "The due date has to be in the future."
    if not modes:
        return "Pick at least one thing students have to do."
    if "test" in modes:
        try:
            score = float(min_score_text)
        except ValueError:
            return "Type the test score that counts as done, like 80."
        if not 0 <= score <= 100:
            return "The test score has to be between 0 and 100."
    return ""


@dataclass
class StudentReport:
    student_id: str
    name: str
    status: str
    submission: StudySubmission | None


# Teacher's assignment report
@dataclass
class AssignmentReport:
    students: list[StudentReport]
    completion_rate: float  # 0..1
    average_score: float | None
    missed: list[tuple[StudyItem, int, int]]  # Term, students missed, wrong count

    def count(self, status: str) -> int:
        return sum(1 for s in self.students if s.status == status)


# Build assignment report
def assignment_report(
    assignment: StudyAssignment, roster: list[tuple[str, str]],
    submissions: list[StudySubmission], items: list[StudyItem],
    progress: list[ItemProgress], now: datetime | None = None, top: int = 5,
) -> AssignmentReport:
    by_student = {s.student_id: s for s in submissions if s.assignment_id == assignment.id}
    students = [
        StudentReport(sid, name, assignment_status(assignment, by_student.get(sid), now),
                      by_student.get(sid))
        for sid, name in roster
    ]
    order = {"overdue": 0, "not_started": 1, "in_progress": 2, "complete": 3}
    students.sort(key=lambda s: (order[s.status], s.name.lower()))
    done = sum(1 for s in students if s.status == "complete")
    scores = [s.submission.best_score for s in students
              if s.submission is not None and s.submission.best_score is not None]
    in_roster = {sid for sid, _name in roster}
    misses: Counter = Counter()
    missers: Counter = Counter()
    for p in progress:
        if p.user_id in in_roster and p.wrong > 0:
            misses[p.item_id] += p.wrong
            missers[p.item_id] += 1
    by_id = {i.id: i for i in items}
    missed = [
        (by_id[item_id], missers[item_id], wrong)
        for item_id, wrong in misses.most_common() if item_id in by_id
    ][:top]
    return AssignmentReport(
        students=students,
        completion_rate=done / len(students) if students else 0.0,
        average_score=round(sum(scores) / len(scores), 1) if scores else None,
        missed=missed,
    )


# Dashboard numbers

# Count study streak
def study_streak(days: set[date], today: date | None = None) -> int:
    today = today or date.today()
    day = today if today in days else today - timedelta(days=1)
    streak = 0
    while day in days:
        streak += 1
        day -= timedelta(days=1)
    return streak


def due_for_review(progress: list[ItemProgress], now: datetime | None = None) -> list[ItemProgress]:
    now = now or now_utc()
    return sorted((p for p in progress if p.is_due(now)), key=lambda p: p.due_at)


# Count mastered terms
def mastery_summary(sets: list[StudySet], progress: list[ItemProgress]) -> tuple[int, int]:
    ids = {s.id for s in sets}
    total = sum(s.item_count for s in sets)
    mastered = sum(1 for p in progress if p.set_id in ids and p.mastery >= MASTERED)
    return min(mastered, total), total


def set_mastery(study_set: StudySet, progress: list[ItemProgress]) -> float:
    if not study_set.item_count:
        return 0.0
    mastered = sum(1 for p in progress if p.set_id == study_set.id and p.mastery >= MASTERED)
    return min(1.0, mastered / study_set.item_count)
