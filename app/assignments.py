import re
from dataclasses import dataclass
from datetime import date, datetime, time

MAX_ASSIGNMENT_TITLE_LENGTH = 100
MAX_INSTRUCTIONS_LENGTH = 5000
MAX_COMMENT_LENGTH = 5000
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
SUBMISSIONS_BUCKET = "submissions"
DEFAULT_DUE_TIME = "23:59"
DEFAULT_POINTS = 100.0


@dataclass
class Assignment:
    title: str
    due_at: datetime
    instructions: str = ""
    id: str = ""
    course_id: str = ""
    folder_id: str = ""
    course_title: str = ""
    points: float = DEFAULT_POINTS
    created_at: datetime | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Assignment":
        course = row.get("courses") or {}
        folder_id = row.get("folder_id")
        return cls(
            title=row["title"],
            due_at=parse_timestamp(row["due_at"]),
            instructions=row.get("instructions") or "",
            id=str(row["id"]),
            course_id=str(row.get("course_id", "")),
            folder_id=str(folder_id) if folder_id is not None else "",
            course_title=course.get("title", ""),
            points=float(row.get("points") or DEFAULT_POINTS),
            created_at=parse_timestamp(row["created_at"]) if row.get("created_at") else None,
        )

    @property
    def due_date(self) -> date:
        return self.due_at.date()

    def is_past_due(self, now: datetime | None = None) -> bool:
        return (now or datetime.now().astimezone()) > self.due_at


@dataclass
class Submission:
    student_id: str
    submitted_at: datetime
    file_path: str = ""
    file_name: str = ""
    comment: str = ""
    grade: float | None = None
    assignment_id: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Submission":
        return cls(
            student_id=row["student_id"],
            submitted_at=parse_timestamp(row["submitted_at"]),
            file_path=row.get("file_path") or "",
            file_name=row.get("file_name") or "",
            comment=row.get("comment") or "",
            grade=float(row["grade"]) if row.get("grade") is not None else None,
            assignment_id=str(row["assignment_id"]) if row.get("assignment_id") is not None else "",
        )

    def is_late(self, assignment: Assignment) -> bool:
        return self.submitted_at > assignment.due_at

    def status(self, assignment: Assignment) -> str:
        return "Late" if self.is_late(assignment) else "On time"

    def percent(self, assignment: Assignment) -> float | None:
        if self.grade is None or assignment.points <= 0:
            return None
        return self.grade / assignment.points * 100


def parse_grade(text: str, points: float) -> float | None:
    """'87' or '87.5' as a grade between 0 and the points possible, None if it is not one"""
    try:
        value = float(text.strip())
    except ValueError:
        return None
    if value != value or value < 0 or value > points:  # value != value catches NaN
        return None
    return round(value, 2)


def format_number(value: float) -> str:
    return f"{value:g}" if value == int(value) else f"{value:.2f}".rstrip("0")


def format_grade(grade: float, points: float) -> str:
    """'87/100 (87%)'"""
    percent = grade / points * 100 if points > 0 else 0
    return f"{format_number(grade)}/{format_number(points)} ({percent:.1f}%)"


def grade_summary(submissions: list[Submission], assignment: Assignment) -> str:
    """'Graded 2 of 3, average 84.5/100 (84.5%), highest 90, lowest 79'"""
    grades = [s.grade for s in submissions if s.grade is not None]
    if not grades:
        return "No grades yet"
    average = sum(grades) / len(grades)
    return (
        f"Graded {len(grades)} of {len(submissions)}, "
        f"average {format_grade(round(average, 2), assignment.points)}, "
        f"highest {format_number(max(grades))}, lowest {format_number(min(grades))}"
    )


def parse_timestamp(text: str) -> datetime:
    """Postgres timestamptz as a local, timezone-aware datetime"""
    # fromisoformat only reads a trailing Z from Python 3.11 on
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.astimezone()
    return value.astimezone()


def parse_due_time(text: str) -> time | None:
    """'23:59' or '9:05' as a time, None if it is not one"""
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", text)
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    return time(hour, minute)


def local_due_at(day: date, at: time) -> datetime:
    return datetime.combine(day, at).astimezone()


def format_time(value: datetime) -> str:
    """'9:05 PM' in the value's own time zone"""
    # no %-I on Windows, so the leading zero comes off by hand
    hour = value.strftime("%I").lstrip("0") or "12"
    return f"{hour}:{value:%M %p}"


def format_due(value: datetime) -> str:
    """'Fri Dec 18, 11:59 PM' in local time"""
    local = value.astimezone()
    hour = local.strftime("%I").lstrip("0") or "12"
    return f"{local:%a %b} {local.day}, {hour}:{local:%M %p}"


def safe_file_name(name: str) -> str:
    """A file name Supabase Storage accepts as one path segment"""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return cleaned[:120] or "file"


def submission_path(course_id: str, assignment_id: str, student_id: str, file_name: str) -> str:
    return f"{course_id}/{assignment_id}/{student_id}/{safe_file_name(file_name)}"


def assignment_form_problem(
    title: str, instructions: str, day: date | None, due_time: str, now: datetime | None = None
) -> tuple[str, str] | None:
    """Return the message and the field it is about: title, instructions, date or time"""
    if not title:
        return "Enter a title for the assignment.", "title"
    if len(title) > MAX_ASSIGNMENT_TITLE_LENGTH:
        return f"Keep the title to {MAX_ASSIGNMENT_TITLE_LENGTH} characters or fewer.", "title"
    if len(instructions) > MAX_INSTRUCTIONS_LENGTH:
        return (
            f"Keep the instructions to {MAX_INSTRUCTIONS_LENGTH} characters or fewer.",
            "instructions",
        )
    if day is None:
        return "Pick a due date on the calendar.", "date"
    at = parse_due_time(due_time)
    if at is None:
        return "Type the due time as hours and minutes, like 23:59.", "time"
    if local_due_at(day, at) <= (now or datetime.now().astimezone()):
        return "Pick a due date and time that has not passed yet.", "date"
    return None
