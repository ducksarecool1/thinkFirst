# Dashboard rules from assignments

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.assignments import Assignment, Submission, format_due, format_grade
from app.posts import Post

UPDATE_LIMIT = 30
CALENDAR_LIMIT = 4

NOT_DUE = "not_due"
MISSING = "missing"
TURNED_IN = "turned_in"
GRADED = "graded"

LETTER_SCALE = (
    (93, "A"), (90, "A-"), (87, "B+"), (83, "B"), (80, "B-"), (77, "C+"),
    (73, "C"), (70, "C-"), (67, "D+"), (63, "D"), (60, "D-"),
)


@dataclass
class Update:
    when: datetime
    text: str
    assignment: Assignment | None = None
    post: Post | None = None


def by_assignment(submissions: list[Submission]) -> dict[str, list[Submission]]:
    found: dict[str, list[Submission]] = {}
    for submission in submissions:
        found.setdefault(submission.assignment_id, []).append(submission)
    return found


def build_updates(
    assignments: list[Assignment],
    submissions: list[Submission],
    names: dict[str, str],
    is_teacher: bool,
    posts: Iterable[Post] = (),
) -> list[Update]:
    lookup = {a.id: a for a in assignments}
    updates = [Update(post.created_at, post.body, post=post) for post in posts]
    if is_teacher:
        for submission in submissions:
            assignment = lookup.get(submission.assignment_id)
            if assignment is None:
                continue
            name = names.get(submission.student_id, "A student")
            late = " late" if submission.is_late(assignment) else ""
            course = f" for {assignment.course_title}" if assignment.course_title else ""
            updates.append(Update(
                submission.submitted_at,
                f"{name} handed in {assignment.title}{course}{late}.",
                assignment,
            ))
    else:
        for assignment in assignments:
            course = f" in {assignment.course_title}" if assignment.course_title else ""
            updates.append(Update(
                assignment.created_at or assignment.due_at,
                f"New assignment{course}: {assignment.title}. Due {format_due(assignment.due_at)}.",
                assignment,
            ))
        for submission in submissions:
            assignment = lookup.get(submission.assignment_id)
            if assignment is None or submission.grade is None:
                continue
            updates.append(Update(
                submission.submitted_at,
                f"{assignment.title} was graded: {format_grade(submission.grade, assignment.points)}.",
                assignment,
            ))
    updates.sort(key=lambda u: u.when, reverse=True)
    return updates[:UPDATE_LIMIT]


# Course posts and new work
def course_stream(assignments: list[Assignment], posts: Iterable[Post]) -> list[Update]:
    items = [Update(post.created_at, post.body, post=post) for post in posts]
    items += [Update(a.created_at or a.due_at, a.title, a) for a in assignments]
    return sorted(items, key=lambda u: u.when, reverse=True)[:UPDATE_LIMIT]


# Split assigned and overdue
def calendar_lists(
    assignments: list[Assignment],
    submissions: list[Submission],
    is_teacher: bool,
    now: datetime | None = None,
    limit: int | None = CALENDAR_LIMIT,
) -> tuple[list[Assignment], list[Assignment]]:
    now = now or datetime.now().astimezone()
    handed_in = {s.assignment_id for s in submissions}
    open_work = [a for a in assignments if is_teacher or a.id not in handed_in]
    assigned = sorted((a for a in open_work if a.due_at >= now), key=lambda a: a.due_at)
    overdue = sorted((a for a in open_work if a.due_at < now), key=lambda a: a.due_at, reverse=True)
    return assigned[:limit], overdue[:limit]


# Changes when a due time passes
def time_mark(times: Iterable[datetime | None], now: datetime | None = None) -> tuple:
    now = now or datetime.now().astimezone()
    ahead = [t - now for t in times if t is not None]
    # Hour for greetings, week for the due soon count
    return (f"{now:%Y-%m-%d %H}", sum(t <= timedelta(0) for t in ahead),
            sum(t <= timedelta(days=7) for t in ahead))


def is_open(assignment: Assignment, handed_in: set[str], is_teacher: bool, now: datetime) -> str:
    if not is_teacher and assignment.id in handed_in:
        return ""
    return "overdue" if assignment.due_at < now else "due"


# Mark days with due work
def calendar_marks(
    assignments: list[Assignment],
    submissions: list[Submission],
    is_teacher: bool,
    now: datetime | None = None,
) -> dict[date, str]:
    now = now or datetime.now().astimezone()
    handed_in = {s.assignment_id for s in submissions}
    marks: dict[date, str] = {}
    rank = {"done": 0, "due": 1, "overdue": 2}  # Worst state wins
    for assignment in assignments:
        state = is_open(assignment, handed_in, is_teacher, now) or "done"
        day = assignment.due_at.astimezone().date()
        if day not in marks or rank[state] > rank[marks[day]]:
            marks[day] = state
    return marks


def due_on(
    day: date,
    assignments: list[Assignment],
    submissions: list[Submission],
    is_teacher: bool,
    now: datetime | None = None,
) -> list[tuple[Assignment, str]]:
    now = now or datetime.now().astimezone()
    handed_in = {s.assignment_id for s in submissions}
    found = [a for a in assignments if a.due_at.astimezone().date() == day]
    return [(a, is_open(a, handed_in, is_teacher, now))
            for a in sorted(found, key=lambda a: a.due_at)]


def average(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def letter(percent: float) -> str:
    for floor, grade in LETTER_SCALE:
        if percent >= floor:
            return grade
    return "F"


# Points earned over possible
@dataclass
class Standing:

    earned: float = 0.0
    possible: float = 0.0

    def add(self, grade: float, points: float) -> None:
        self.earned += grade
        self.possible += points

    @property
    def percent(self) -> float | None:
        return self.earned / self.possible * 100 if self.possible > 0 else None

    def text(self) -> str:
        percent = self.percent
        return f"{percent:.1f}% {letter(percent)}" if percent is not None else ""


@dataclass
class Mark:

    assignment: Assignment
    student_id: str
    state: str
    late: bool = False
    submission: Submission | None = None

    @property
    def grade(self) -> float | None:
        return self.submission.grade if self.submission else None


def mark_for(
    assignment: Assignment, student_id: str, submission: Submission | None, now: datetime
) -> Mark:
    if submission is None:
        state = MISSING if assignment.due_at < now else NOT_DUE
        return Mark(assignment, student_id, state)
    state = GRADED if submission.grade is not None else TURNED_IN
    return Mark(assignment, student_id, state, submission.is_late(assignment), submission)


@dataclass
class TeacherBook:

    course_id: str
    title: str
    assignments: list[Assignment] = field(default_factory=list)
    students: list[tuple[str, str]] = field(default_factory=list)
    marks: list[list[Mark]] = field(default_factory=list)
    totals: list[Standing] = field(default_factory=list)

    def column_average(self, index: int) -> float | None:
        percents = [
            p for p in (row[index].submission.percent(row[index].assignment)
                        for row in self.marks if row[index].state == GRADED)
            if p is not None
        ]
        return average(percents)

    @property
    def class_average(self) -> float | None:
        return average([t.percent for t in self.totals if t.percent is not None])

    def count(self, state: str) -> int:
        return sum(1 for row in self.marks for mark in row if mark.state == state)


# One gradebook per course
def teacher_books(
    courses: list[tuple[str, str]],
    assignments: list[Assignment],
    submissions: list[Submission],
    roster: dict[str, list[str]],
    names: dict[str, str],
    now: datetime | None = None,
) -> list[TeacherBook]:
    now = now or datetime.now().astimezone()
    books = {course_id: TeacherBook(course_id, title) for course_id, title in courses}
    # Book for unlisted courses
    for assignment in sorted(assignments, key=lambda a: (a.due_at, a.id)):
        books.setdefault(
            assignment.course_id, TeacherBook(assignment.course_id, assignment.course_title or "Course")
        ).assignments.append(assignment)

    handed_in = {(s.assignment_id, s.student_id): s for s in submissions}
    course_of = {a.id: a.course_id for a in assignments}
    for book in books.values():
        student_ids = set(roster.get(book.course_id, []))
        student_ids.update(
            s.student_id for s in submissions if course_of.get(s.assignment_id) == book.course_id
        )
        book.students = sorted(
            ((sid, names.get(sid, "Student")) for sid in student_ids),
            key=lambda pair: (pair[1].lower(), pair[0]),
        )
        for student_id, _name in book.students:
            row = [
                mark_for(a, student_id, handed_in.get((a.id, student_id)), now)
                for a in book.assignments
            ]
            total = Standing()
            for mark in row:
                if mark.state == GRADED:
                    total.add(mark.grade, mark.assignment.points)
            book.marks.append(row)
            book.totals.append(total)
    return sorted(books.values(), key=lambda b: (b.title.lower(), b.course_id))


# Student's grades per course
@dataclass
class StudentBook:

    course_id: str
    title: str
    marks: list[Mark] = field(default_factory=list)
    standing: Standing = field(default_factory=Standing)

    def count(self, state: str) -> int:
        return sum(1 for mark in self.marks if mark.state == state)


def student_books(
    assignments: list[Assignment],
    submissions: list[Submission],
    student_id: str,
    courses: list[tuple[str, str]] = (),
    now: datetime | None = None,
) -> list[StudentBook]:
    now = now or datetime.now().astimezone()
    mine = {s.assignment_id: s for s in submissions}
    books = {course_id: StudentBook(course_id, title) for course_id, title in courses}
    for assignment in sorted(assignments, key=lambda a: (a.due_at, a.id)):
        book = books.setdefault(
            assignment.course_id,
            StudentBook(assignment.course_id, assignment.course_title or "Course"),
        )
        mark = mark_for(assignment, student_id, mine.get(assignment.id), now)
        book.marks.append(mark)
        if mark.state == GRADED:
            book.standing.add(mark.grade, assignment.points)
    return sorted(books.values(), key=lambda b: (b.title.lower(), b.course_id))
