"""Study plans: the roadmap's dates, and the rules behind flashcards, practice tests and Learn

Kept free of widgets so the rules can be tested on their own. The materials themselves
(sessions, cards, questions) come from the study engine; see services.generate_study_materials
"""

import math
import random
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher

from app.mathtext import typed_form

MAX_PLAN_TITLE_LENGTH = 100
MAX_TOPIC_LENGTH = 500
MAX_SESSIONS = 40
MAX_PLAN_DAYS = 180

KINDS = {"test": "Test", "project": "Project"}
# how the sessions spread over the days before the due date
PACES = {
    "steady": "Steady: evenly spread out",
    "build": "Build up: more sessions as the date gets close",
    "final": "Final push: every day right before it",
}
MODES = {"flashcards": "Flashcards", "test": "Practice test", "learn": "Learn"}

LEARN_ROUND = 7
LEARN_CHOICES = 4
WRITTEN_MATCH = 0.86  # how close a typed answer has to be, 0..1, to forgive a typo


@dataclass
class Session:
    day: date
    title: str = ""
    focus: str = ""
    mode: str = "flashcards"
    tasks: list[str] = field(default_factory=list)


@dataclass
class Flashcard:
    front: str
    back: str


@dataclass
class Question:
    question: str
    choices: list[str]
    answer: int
    explanation: str = ""


@dataclass
class StudyPlan:
    title: str
    topic: str
    kind: str
    start_date: date
    due_date: date
    days_per_week: int = 4
    minutes: int = 30
    pace: str = "steady"
    modes: list[str] = field(default_factory=lambda: list(MODES))
    course_id: str = ""
    course_title: str = ""
    id: str = ""
    summary: str = ""
    sessions: list[Session] = field(default_factory=list)
    flashcards: list[Flashcard] = field(default_factory=list)
    questions: list[Question] = field(default_factory=list)
    # what the student has done: {"done": [session index], "known": [card index],
    # "learn": {card index: level}, "best": best test percent}
    progress: dict = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict) -> "StudyPlan":
        materials = row.get("materials") or {}
        course = row.get("courses") or {}
        plan = cls(
            title=row["title"],
            topic=row.get("topic") or "",
            kind=row.get("kind") or "test",
            start_date=date.fromisoformat(row["start_date"]),
            due_date=date.fromisoformat(row["due_date"]),
            days_per_week=int(row.get("days_per_week") or 4),
            minutes=int(row.get("minutes") or 30),
            pace=row.get("pace") or "steady",
            modes=list(row.get("modes") or MODES),
            course_id=str(row["course_id"]) if row.get("course_id") is not None else "",
            course_title=course.get("title", "") if isinstance(course, dict) else "",
            id=str(row.get("id", "")),
            progress=dict(row.get("progress") or {}),
        )
        plan.apply_materials(materials)
        return plan

    def apply_materials(self, materials: dict) -> None:
        """Fill in what the engine made. Anything malformed is skipped, not fatal"""
        self.summary = str(materials.get("summary") or "")
        days = schedule_sessions(self.start_date, self.due_date, self.days_per_week, self.pace)
        made = [s for s in materials.get("sessions") or [] if isinstance(s, dict)]
        self.sessions = []
        for index, day in enumerate(days):
            found = made[index] if index < len(made) else {}
            mode = found.get("mode") if found.get("mode") in MODES else _fallback_mode(
                index, len(days), self.modes
            )
            if mode not in self.modes and self.modes:
                mode = _fallback_mode(index, len(days), self.modes)
            self.sessions.append(Session(
                day=day,
                title=str(found.get("title") or f"Session {index + 1}"),
                focus=str(found.get("focus") or ""),
                mode=mode,
                tasks=[str(t) for t in found.get("tasks") or [] if str(t).strip()][:5],
            ))
        self.flashcards = [
            Flashcard(str(c["front"]).strip(), str(c["back"]).strip())
            for c in materials.get("flashcards") or []
            if isinstance(c, dict) and str(c.get("front", "")).strip()
            and str(c.get("back", "")).strip()
        ]
        self.questions = []
        for q in materials.get("practice_test") or []:
            if not isinstance(q, dict):
                continue
            choices = [str(c) for c in q.get("choices") or [] if str(c).strip()]
            answer = q.get("answer")
            # some models send the index as text ("2")
            if isinstance(answer, str) and answer.strip().isdigit():
                answer = int(answer.strip())
            if isinstance(answer, bool) or len(choices) < 2 or not isinstance(answer, int) or not 0 <= answer < len(choices):
                continue
            self.questions.append(Question(str(q.get("question", "")), choices, answer,
                                           str(q.get("explanation") or "")))

    def to_row(self, materials: dict) -> dict:
        return {
            "course_id": course_number(self.course_id),
            "title": self.title,
            "topic": self.topic,
            "kind": self.kind,
            "start_date": self.start_date.isoformat(),
            "due_date": self.due_date.isoformat(),
            "days_per_week": self.days_per_week,
            "minutes": self.minutes,
            "pace": self.pace,
            "modes": self.modes,
            "materials": materials,
            "progress": self.progress,
        }

    # progress

    @property
    def done_sessions(self) -> set[int]:
        return {i for i in self.progress.get("done", []) if isinstance(i, int)}

    def set_session_done(self, index: int, done: bool) -> None:
        found = self.done_sessions
        if done:
            found.add(index)
        else:
            found.discard(index)
        self.progress["done"] = sorted(found)

    @property
    def known_cards(self) -> set[int]:
        return {i for i in self.progress.get("known", []) if isinstance(i, int)}

    def set_card_known(self, index: int, known: bool) -> None:
        found = self.known_cards
        if known:
            found.add(index)
        else:
            found.discard(index)
        self.progress["known"] = sorted(found)

    def record_test(self, percent: float) -> None:
        self.progress["best"] = max(float(self.progress.get("best") or 0), round(percent, 1))
        self.progress["last"] = round(percent, 1)

    def percent_done(self) -> int:
        """Roadmap sessions ticked off, as a whole percent"""
        if not self.sessions:
            return 0
        return round(100 * len(self.done_sessions & set(range(len(self.sessions))))
                     / len(self.sessions))

    def days_left(self, today: date | None = None) -> int:
        return (self.due_date - (today or date.today())).days

    def due_text(self, today: date | None = None) -> str:
        left = self.days_left(today)
        noun = "Test" if self.kind == "test" else "Due"
        if left > 1:
            return f"{noun} in {left} days"
        if left == 1:
            return f"{noun} tomorrow"
        if left == 0:
            return f"{noun} today"
        return f"{noun} was {-left} day{'' if left == -1 else 's'} ago"

    def sessions_on(self, day: date) -> list[tuple[int, Session]]:
        return [(i, s) for i, s in enumerate(self.sessions) if s.day == day]


def course_number(course_id: str) -> int | None:
    """Course ids are bigints in the database; anything else means no course"""
    return int(course_id) if str(course_id).isdigit() else None


def _fallback_mode(index: int, count: int, modes: list[str]) -> str:
    """The engine left a session's mode out: learn early, cards in the middle, tests last"""
    order = [m for m in ("learn", "flashcards", "test") if m in modes] or list(MODES)
    return order[min(len(order) - 1, index * len(order) // max(1, count))]


def schedule_sessions(start: date, due: date, days_per_week: int, pace: str) -> list[date]:
    """The days to study on, from start up to the day before the due date

    days_per_week sets how many; pace sets where they fall. A due date on or before the start
    still gets one session, on the start day
    """
    days_per_week = max(1, min(7, days_per_week))
    available = [start + timedelta(days=i) for i in range(max(1, (due - start).days))]
    count = min(len(available), MAX_SESSIONS,
                max(1, math.ceil(len(available) * days_per_week / 7)))
    if pace == "final":
        return available[-count:]
    taken: list[int] = []
    for i in range(count):
        u = (i + 0.5) / count
        if pace == "build":
            u = 1 - (1 - u) ** 2  # bunches up toward the end
        wanted = min(len(available) - 1, int(u * len(available)))
        # nearest free day, looking later first
        for step in range(len(available)):
            for candidate in (wanted + step, wanted - step):
                if 0 <= candidate < len(available) and candidate not in taken:
                    taken.append(candidate)
                    break
            else:
                continue
            break
    return [available[i] for i in sorted(taken)]


def plan_form_problem(
    title: str, topic: str, start: date, due: date | None, modes: list[str],
    today: date | None = None,
) -> str:
    today = today or date.today()
    if not title.strip():
        return "Give the plan a name, like Unit 3 test."
    if len(title) > MAX_PLAN_TITLE_LENGTH:
        return f"Keep the name under {MAX_PLAN_TITLE_LENGTH} characters."
    if not topic.strip():
        return "Type what the test or project covers, so the materials match it."
    if len(topic) > MAX_TOPIC_LENGTH:
        return f"Keep the topic under {MAX_TOPIC_LENGTH} characters."
    if due is None:
        return "Pick the date of the test or the due date on the calendar."
    if start < today:
        return "Start today or later."
    if due < start:
        return "The date has to be after the day you start studying."
    if (due - start).days > MAX_PLAN_DAYS:
        return f"Plans can run for up to {MAX_PLAN_DAYS} days."
    if not modes:
        return "Pick at least one way to study."
    return ""


def engine_request(plan: StudyPlan) -> dict:
    """What the study engine needs to make a plan's materials"""
    days = schedule_sessions(plan.start_date, plan.due_date, plan.days_per_week, plan.pace)
    return {
        "course_id": course_number(plan.course_id),
        "title": plan.title,
        "topic": plan.topic,
        "kind": plan.kind,
        "due_date": plan.due_date.isoformat(),
        "minutes": plan.minutes,
        "pace": plan.pace,
        "modes": plan.modes,
        "session_dates": [d.isoformat() for d in days],
    }


# practice tests

def grade_test(questions: list[Question], picked: dict[int, int]) -> tuple[int, float]:
    """(number right, percent). A question left blank counts as wrong"""
    right = sum(1 for i, q in enumerate(questions) if picked.get(i) == q.answer)
    return right, (100 * right / len(questions) if questions else 0.0)


# Learn: each card is asked as multiple choice until it's right once, then has to be typed.
# Typed right means it's learned. A miss sends the card back a step and asks it again later
# in the round

def normalize(text: str) -> str:
    # x^2, x² and $x^2$ all count as the same answer
    text = re.sub(r"[^\w\s]", " ", typed_form(text).lower())
    return " ".join(text.split())


def answer_matches(typed: str, answer: str) -> bool:
    typed, answer = normalize(typed), normalize(answer)
    if not typed:
        return False
    if typed == answer:
        return True
    # a typo in a word is forgiven, a wrong number never is: 2x + 3 isn't 2x + 8
    if re.findall(r"\d+", typed) != re.findall(r"\d+", answer):
        return False
    return SequenceMatcher(None, typed, answer).ratio() >= WRITTEN_MATCH


@dataclass
class LearnQuestion:
    card: int
    written: bool
    prompt: str
    answer: str
    choices: list[str] = field(default_factory=list)


class Learn:
    def __init__(self, cards: list[Flashcard], levels: dict | None = None,
                 seed: int | None = None) -> None:
        self.cards = cards
        self.rng = random.Random(seed)
        # stored as JSON, so the keys come back as strings
        self.levels = {i: 0 for i in range(len(cards))}
        for key, level in (levels or {}).items():
            try:
                index = int(key)
            except (TypeError, ValueError):
                continue
            if index in self.levels and isinstance(level, int):
                self.levels[index] = max(0, min(2, level))
        self.queue: list[int] = []
        self.round_size = 0
        self.round_right = 0

    @property
    def learned(self) -> int:
        return sum(1 for level in self.levels.values() if level >= 2)

    @property
    def finished(self) -> bool:
        return bool(self.cards) and self.learned == len(self.cards)

    def saved_levels(self) -> dict[str, int]:
        return {str(i): level for i, level in self.levels.items() if level}

    def reset(self) -> None:
        self.levels = {i: 0 for i in range(len(self.cards))}
        self.queue = []

    def start_round(self) -> None:
        left = [i for i, level in self.levels.items() if level < 2]
        # cards already half learned come first, so they don't sit waiting forever
        left.sort(key=lambda i: (-self.levels[i], self.rng.random()))
        self.queue = left[:LEARN_ROUND]
        self.round_size = len(self.queue)
        self.round_right = 0

    def next_question(self) -> LearnQuestion | None:
        if not self.queue:
            return None
        index = self.queue[0]
        card = self.cards[index]
        if self.levels[index] >= 1:
            return LearnQuestion(index, True, card.front, card.back)
        others = list({c.back for i, c in enumerate(self.cards)
                       if i != index and c.back != card.back})
        self.rng.shuffle(others)
        choices = others[:LEARN_CHOICES - 1] + [card.back]
        self.rng.shuffle(choices)
        return LearnQuestion(index, False, card.front, card.back, choices)

    def answer(self, question: LearnQuestion, given: str) -> bool:
        if question.written:
            right = answer_matches(given, question.answer)
        else:
            right = given == question.answer
        self.queue.pop(0)
        if right:
            self.levels[question.card] += 1
            self.round_right += 1
            if self.levels[question.card] < 2:
                self.queue.append(question.card)  # now ask it as a typed answer
        else:
            self.levels[question.card] = 0
            self.queue.append(question.card)
        return right


@dataclass
class StudyEvent:
    """A roadmap session on the study dashboard's side panel"""
    plan: StudyPlan
    index: int
    session: Session


def sessions_between(plans: list[StudyPlan], first: date, last: date) -> list[StudyEvent]:
    found = [
        StudyEvent(plan, i, s)
        for plan in plans for i, s in enumerate(plan.sessions) if first <= s.day <= last
    ]
    found.sort(key=lambda e: (e.session.day, e.plan.title))
    return found


def missed_sessions(plans: list[StudyPlan], today: date) -> list[StudyEvent]:
    """Past sessions nobody ticked off, while their plan is still running"""
    found = [
        StudyEvent(plan, i, s)
        for plan in plans if plan.due_date >= today
        for i, s in enumerate(plan.sessions)
        if s.day < today and i not in plan.done_sessions
    ]
    found.sort(key=lambda e: e.session.day)
    return found
