# Study plan rules

import math
import random
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher

from app.mathtext import plain, typed_form

MAX_PLAN_TITLE_LENGTH = 100
MAX_TOPIC_LENGTH = 500
MAX_SESSIONS = 40
MIN_LEVELS = 6
MAX_PLAN_DAYS = 180

KINDS = {"test": "Test", "project": "Project"}
PACES = {
    "steady": "Steady: evenly spread out",
    "build": "Build up: more sessions as the date gets close",
    "final": "Final push: every day right before it",
}
MODES = {"flashcards": "Flashcards", "test": "Practice test", "learn": "Learn"}
# Kinds of practice, same keys as levels.ts
PRACTICES = {
    "concept": "Key idea", "vocabulary": "Vocabulary", "formula": "Formulas",
    "problems": "Problem solving", "graphing": "Graphing", "diagram": "Diagrams",
    "reading": "Reading", "events": "Events", "experiment": "Lab skills", "writing": "Writing",
    "research": "Research", "compare": "Compare", "mistakes": "Fix mistakes",
    "recall": "From memory", "review": "Review", "test": "Practice test", "timed": "Timed practice",
}
MODE_PRACTICE = {"flashcards": "recall", "test": "test", "learn": "concept"}
# First match wins, older plans have no kind
PRACTICE_WORDS = tuple((kind, re.compile(words, re.IGNORECASE)) for kind, words in (
    ("timed", r"\btimed\b|time limit|against the clock"),
    ("mistakes", r"\bmistakes?\b|\berrors?\b|\bcorrections?\b"),
    ("review", r"\breview\b|\brecap\b|\brevis(?:e|ion|it)\b"),
    ("graphing", r"\bgraph(?:s|ing)?\b|\bslope\b|\bintercepts?\b|\bplot(?:ting)?\b|\bparabolas?\b"),
    ("formula", r"\bformulas?\b|\btheorem\b|\blaws? of\b|\bidentit(?:y|ies)\b"),
    ("compare", r"\bcompar(?:e|ing|ison)\b|\bvs\.?|\bversus\b|\bdifferences?\b"),
    ("experiment", r"\blabs?\b|\bexperiments?\b|\bhypothes[ie]s\b"),
    ("diagram", r"\bcycles?\b|\bdiagrams?\b|\bstructures?\b|\bpathways?\b|\bstages\b"),
    ("events", r"\bwars?\b|\brevolutions?\b|\btreat(?:y|ies)\b|\btimelines?\b|\bcauses\b"),
    ("writing", r"\bessays?\b|\bdraft(?:ing)?\b|\bthesis\b|\boutlin(?:e|ing)\b|\bwriting\b"),
    ("research", r"\bresearch\b|\bsources\b"),
    ("reading", r"\breading\b|\bpassages?\b|\bpoems?\b|\bnovels?\b|\bchapters?\b"),
    ("problems", r"\bsolv(?:e|ing)\b|\bequations?\b|\bfactoring\b|\bword problems?\b"),
    ("vocabulary", r"\bvocab(?:ulary)?\b|\bterms\b|\bdefinitions?\b"),
))
MAX_LEVEL_NAME = 60
# Labels the app already shows
NAME_PREFIX = re.compile(
    r"^(?:(?:level|session|day|lesson)\s*\d+|flashcards?|learn|(?:quick |practice )?test|quiz)"
    r"\s*[:.\-\u2010-\u2014]\s*", re.IGNORECASE)
EMPTY_NAME = re.compile(
    r"(?:(?:level|session|day|lesson|part|week|study|practice|review|test|quiz|flashcards?|learn|"
    r"introduction|intro|overview|basics|final|topic|more|mixed|the|and|of|to)\b[\W\d_]*)+",
    re.IGNORECASE)

LEARN_ROUND = 7
LEARN_CHOICES = 4
WRITTEN_MATCH = 0.86  # Typo tolerance, 0 to 1


@dataclass
class Session:
    day: date
    title: str = ""
    focus: str = ""
    mode: str = "flashcards"
    tasks: list[str] = field(default_factory=list)
    practice: str = "concept"


@dataclass
class Flashcard:
    front: str
    back: str
    # Plausible wrong answers
    distractors: list[str] = field(default_factory=list)


@dataclass
class Question:
    question: str
    choices: list[str]
    answer: int
    explanation: str = ""


# Free story or excerpt
@dataclass
class Reading:
    title: str
    author: str
    text: str
    source: str = ""  # Web address
    note: str = ""  # Why this one
    questions: list[Question] = field(default_factory=list)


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
    readings: list[Reading] = field(default_factory=list)
    # Keys done, known, learn, best
    progress: dict = field(default_factory=dict)
    # Raw engine output
    materials: dict = field(default_factory=dict)
    # This run only, never saved
    owner: str = field(default="", repr=False, compare=False)
    saving: bool = False
    save_problem: str = ""
    dropped: bool = False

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

    # Modes these materials can fill
    @property
    def open_modes(self) -> list[str]:
        allowed = self.materials.get("modes")
        return [m for m in self.modes if not allowed or m in allowed] or list(self.modes)

    def apply_materials(self, materials: dict) -> None:
        self.materials = dict(materials or {})
        self.summary = str(materials.get("summary") or "")
        days = level_days(self.start_date, self.due_date, self.days_per_week, self.pace)
        made = [s for s in materials.get("sessions") or [] if isinstance(s, dict)]
        modes = mix_modes(len(days), self.open_modes)
        self.flashcards = [
            Flashcard(str(c["front"]).strip(), str(c["back"]).strip(),
                      _clean_distractors(c.get("distractors"), str(c["back"])))
            for c in materials.get("flashcards") or []
            if isinstance(c, dict) and str(c.get("front", "")).strip()
            and str(c.get("back", "")).strip()
        ]
        names = level_names([str(s.get("title") or "") for s in made], len(days),
                            [c.front for c in self.flashcards], (self.topic, self.title))
        self.sessions = []
        for index, day in enumerate(days):
            found = made[index] if index < len(made) else {}
            focus = str(found.get("focus") or "")
            tasks = [str(t) for t in found.get("tasks") or [] if str(t).strip()][:5]
            self.sessions.append(Session(
                day=day,
                title=names[index],
                focus=focus,
                mode=modes[index],
                tasks=tasks,
                practice=practice_kind(found.get("practice"), modes[index], names[index], focus),
            ))
        self.questions = parse_questions(materials.get("practice_test"))
        self.readings = parse_readings(materials.get("readings"))

    # Learn mode evidence
    @property
    def thinking(self) -> dict[str, int]:
        saved = self.progress.get("thinking")
        saved = saved if isinstance(saved, dict) else {}
        return {k: saved[k] if isinstance(saved.get(k), int) else 0
                for k in ("attempts", "hints", "solo")}

    def count_thinking(self, key: str) -> None:
        found = self.thinking
        found[key] += 1
        self.progress["thinking"] = found

    # Swap in new test questions
    def replace_questions(self, raw: list) -> int:
        questions = parse_questions(raw)
        if questions:
            self.questions = questions
            self.materials["practice_test"] = list(raw)
        return len(questions)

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


def practice_kind(given, mode: str, *texts: str) -> str:
    if given in PRACTICES:
        return given
    # The name says more than the focus
    for text in texts:
        for kind, words in PRACTICE_WORDS:
            if words.search(text):
                return kind
    return MODE_PRACTICE.get(mode, "concept")


# Clear, different name per level
def level_names(raw: list[str], count: int, fronts: list[str],
                copies: tuple[str, ...] = ()) -> list[str]:
    taken = {normalize(text) for text in copies}
    names = []
    for index in range(count):
        name = " ".join(raw[index].split()) if index < len(raw) else ""
        name = NAME_PREFIX.sub("", name).strip(" .")
        key = normalize(name)
        if not key or key in taken or len(name) > MAX_LEVEL_NAME or EMPTY_NAME.fullmatch(name):
            name = ""
        taken.add(key)
        names.append(name)
    # Fill gaps from the plan's own cards
    taken |= {normalize(name) for name in names}
    ideas = [f for f in (plain(front).strip(" .") for front in fronts)
             if f and len(f) <= 40 and not f.endswith("?") and normalize(f) not in taken]
    ideas = list(dict.fromkeys(ideas))
    gaps = [i for i, name in enumerate(names) if not name]
    for place, index in enumerate(gaps):
        if len(ideas) >= len(gaps):
            names[index] = ideas[place * len(ideas) // len(gaps)]
        elif ideas:
            again = place // len(ideas)
            names[index] = ideas[place % len(ideas)] + (f", round {again + 1}" if again else "")
        else:
            names[index] = f"Level {index + 1}"
    return names


# Study advice posing as a question
ADVICE = re.compile(
    r"in your own words|^make up an?\b|^(?:review|study|go over|look over|re-?read) (?:the|your)\b(?!.*\?)|"
    r"best way to (?:study|prepare|review)|"
    r"\b(?:check|see|refer to|look (?:in|at)|compare (?:it )?(?:with|to)) [^.]{0,24}\byour (?:own )?"
    r"(?:notes|textbook|book|teacher)|answers? (?:will|may|can) vary", re.IGNORECASE)


def real_question(ask, answer) -> bool:
    return not ADVICE.search(str(ask).strip()) and not ADVICE.search(str(answer).strip())


# Clean engine reply, {} when unusable
def usable_materials(raw) -> dict:
    if not isinstance(raw, dict):
        return {}

    def rows(key: str) -> list[dict]:
        found = raw.get(key)
        return [dict(r) for r in found if isinstance(r, dict)] if isinstance(found, list) else []

    sessions = rows("sessions")
    for session in sessions:
        if not isinstance(session.get("tasks"), list):
            session["tasks"] = []
    cards = [c for c in rows("flashcards")
             if str(c.get("front") or "").strip() and str(c.get("back") or "").strip()
             and real_question(c["front"], c["back"])]
    questions = [q for q in rows("practice_test") if isinstance(q.get("choices"), list)
                 and real_question(q.get("question") or "", "")]
    if not cards and not parse_questions(questions):
        return {}
    made = {"summary": str(raw.get("summary") or ""), "sessions": sessions, "flashcards": cards,
            "practice_test": questions}
    readings = [r for r in rows("readings") if parse_readings([r])]
    return {**made, "readings": readings} if readings else made


def parse_readings(raw) -> list[Reading]:
    found = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict) or len(str(r.get("text") or "").strip()) < 200:
            continue
        source = str(r.get("source") or "")
        questions = r.get("questions")
        found.append(Reading(
            str(r.get("title") or "Reading").strip(), str(r.get("author") or "").strip(),
            str(r["text"]).strip(), source if source.startswith("https://") else "",
            str(r.get("note") or "").strip(),
            parse_questions(questions if isinstance(questions, list) else [])))
    return found


# Engine questions, bad ones dropped
def parse_questions(raw) -> list[Question]:
    found = []
    for q in raw or []:
        if not isinstance(q, dict):
            continue
        choices = [str(c) for c in q.get("choices") or [] if str(c).strip()]
        answer = q.get("answer")
        # Accept index as text
        if isinstance(answer, str) and answer.strip().isdigit():
            answer = int(answer.strip())
        if isinstance(answer, bool) or len(choices) < 2 or not isinstance(answer, int) \
                or not 0 <= answer < len(choices) or not str(q.get("question", "")).strip():
            continue
        found.append(Question(str(q.get("question", "")), choices, answer,
                              str(q.get("explanation") or "")))
    return found


def _clean_distractors(raw, answer: str) -> list[str]:
    if not isinstance(raw, list):
        return []
    seen = {normalize(answer)}
    out = []
    for item in raw:
        text = str(item).strip()
        if text and normalize(text) not in seen:
            seen.add(normalize(text))
            out.append(text)
    return out[:4]


# Rank look-alike wrong answers
def _form(text: str) -> tuple:
    plain_text = typed_form(text).lower()
    words = set(re.findall(r"[a-z]+", plain_text))
    return (len(plain_text), bool(re.search(r"\d", plain_text)),
            bool(re.search(r"[=+^/<>]", plain_text)), words)


def similar_answers(target: str, pool: list[str], count: int,
                    rng: random.Random | None = None) -> list[str]:
    rng = rng or random.Random()
    length, digits, maths, words = _form(target)
    scored = []
    for text in dict.fromkeys(pool):
        if normalize(text) == normalize(target):
            continue
        other_length, other_digits, other_maths, other_words = _form(text)
        score = min(length, other_length) / max(1, length, other_length)
        score += (digits == other_digits) + (maths == other_maths)
        score += len(words & other_words) / max(1, len(words | other_words))
        # Small shake, not fixed order
        scored.append((score + rng.random() * 0.35, text))
    scored.sort(reverse=True)
    return [text for _score, text in scored[:count]]


def questions_request(plan: "StudyPlan", missed: list[Question], count: int = 8) -> dict:
    return {
        "action": "questions",
        "course_id": course_number(plan.course_id),
        "title": plan.title,
        "topic": plan.topic,
        "kind": plan.kind,
        "due_date": plan.due_date.isoformat(),
        "count": count,
        "cards": [{"front": c.front, "back": c.back} for c in plan.flashcards[:40]],
        "missed": [q.question for q in missed][:12],
        "seen": [q.question for q in plan.questions][:30],
    }


def course_number(course_id: str) -> int | None:
    return int(course_id) if str(course_id).isdigit() else None


# Spaced mode mix per level
def mix_modes(count: int, modes: list[str] | None = None) -> list[str]:
    allowed = [m for m in ("learn", "flashcards", "test") if not modes or m in modes] or list(MODES)
    out: list[str] = []
    last: dict[str, int] = {}
    for index in range(count):
        # Learn early, tests late
        u = (index + 0.5) / count
        phase = (("learn", "flashcards") if u < 1 / 3 else
                 ("flashcards", "test") if u >= 2 / 3 else ("learn", "flashcards", "test"))
        pool = [m for m in phase if m in allowed] or allowed
        previous = out[-1] if out else None
        # Least recent first, no repeats
        mode = min(pool, key=lambda m: (len(pool) > 1 and m == previous, last.get(m, -1)))
        out.append(mode)
        last[mode] = index
    return out


# Pick study days
def schedule_sessions(start: date, due: date, days_per_week: int, pace: str) -> list[date]:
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
            u = 1 - (1 - u) ** 2  # Bunch toward the end
        wanted = min(len(available) - 1, int(u * len(available)))
        # Nearest free day
        for step in range(len(available)):
            for candidate in (wanted + step, wanted - step):
                if 0 <= candidate < len(available) and candidate not in taken:
                    taken.append(candidate)
                    break
            else:
                continue
            break
    return [available[i] for i in sorted(taken)]


# Short plans share days
def level_days(start: date, due: date, days_per_week: int, pace: str) -> list[date]:
    days = schedule_sessions(start, due, days_per_week, pace)
    count = max(MIN_LEVELS, len(days))
    return [days[i * len(days) // count] for i in range(count)]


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


# Upcoming due dates, soonest first
def suggested_dates(work: list, start: date, today: date | None = None,
                    limit: int = 3) -> list[tuple[date, str]]:
    start = max(start, today or date.today())
    last = start + timedelta(days=MAX_PLAN_DAYS)
    days = {(w.due_at.astimezone().date(), w.title) for w in work}
    return sorted(d for d in days if start < d[0] <= last)[:limit]


def engine_request(plan: StudyPlan) -> dict:
    days = level_days(plan.start_date, plan.due_date, plan.days_per_week, plan.pace)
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
        "session_modes": mix_modes(len(days), plan.modes),
    }


def grade_test(questions: list[Question], picked: dict[int, int]) -> tuple[int, float]:
    right = sum(1 for i, q in enumerate(questions) if picked.get(i) == q.answer)
    return right, (100 * right / len(questions) if questions else 0.0)


# Learn, choice then typed

def normalize(text: str) -> str:
    # Normalize maths notation
    text = re.sub(r"[^\w\s]", " ", typed_form(text).lower())
    return " ".join(text.split())


def answer_matches(typed: str, answer: str) -> bool:
    typed, answer = normalize(typed), normalize(answer)
    if not typed:
        return False
    if typed == answer:
        return True
    # Forgive typos, not numbers
    if re.findall(r"\d+", typed) != re.findall(r"\d+", answer):
        return False
    return SequenceMatcher(None, typed, answer).ratio() >= WRITTEN_MATCH


# First letter, then blanks
def outline(text: str) -> str:
    text = plain(text)
    blanks = re.sub(r"\w", "_", text)
    first = re.search(r"\w", text)
    if first is None or len(re.findall(r"\w", text)) < 3:
        return blanks
    return blanks[:first.start()] + first.group() + blanks[first.end():]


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
        # JSON keys as strings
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
        # Half-learned cards first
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
        # Written wrong answers, then look-alikes
        others = [c.back for i, c in enumerate(self.cards) if i != index]
        wrong = list(card.distractors[:LEARN_CHOICES - 1])
        if len(wrong) < LEARN_CHOICES - 1:
            wrong += similar_answers(card.back, [o for o in others if o not in wrong],
                                     LEARN_CHOICES - 1 - len(wrong), self.rng)
        choices = wrong + [card.back]
        self.rng.shuffle(choices)
        return LearnQuestion(index, False, card.front, card.back, choices)

    def check(self, question: LearnQuestion, given: str) -> bool:
        if question.written:
            return answer_matches(given, question.answer)
        return given == question.answer

    # Nudge without the answer
    def hint(self, question: LearnQuestion, given: str) -> str:
        if question.written:
            return f"It looks like this: {outline(question.answer)}"
        mixed = next((c.front for i, c in enumerate(self.cards)
                      if i != question.card and c.back == given), "")
        if mixed:
            return f'That one goes with "{plain(mixed)}". What makes this one different?'
        return "That one's ruled out. Say why it's wrong, then pick again."

    # Hinted answers never level up
    def answer(self, question: LearnQuestion, given: str, hinted: bool = False) -> bool:
        right = self.check(question, given)
        self.queue.pop(0)
        if right and hinted:
            self.queue.append(question.card)
        elif right:
            self.levels[question.card] += 1
            self.round_right += 1
            if self.levels[question.card] < 2:
                self.queue.append(question.card)  # Ask as typed next
        else:
            self.levels[question.card] = 0
            self.queue.append(question.card)
        return right


# Roadmap side-panel event
@dataclass
class StudyEvent:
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
    found = [
        StudyEvent(plan, i, s)
        for plan in plans if plan.due_date >= today
        for i, s in enumerate(plan.sessions)
        if s.day < today and i not in plan.done_sessions
    ]
    found.sort(key=lambda e: e.session.day)
    return found
