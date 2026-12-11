import re
from dataclasses import dataclass
from datetime import date, datetime, time

MAX_ASSIGNMENT_TITLE_LENGTH = 100
MAX_INSTRUCTIONS_LENGTH = 5000
MAX_COMMENT_LENGTH = 5000
# matches the submissions bucket's file_size_limit
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
SUBMISSIONS_BUCKET = "submissions"
DEFAULT_DUE_TIME = "23:59"


@dataclass
class Assignment:
    title: str
    due_at: datetime
    instructions: str = ""
    id: str = ""
    course_id: str = ""
    # "" when the assignment sits straight under Materials
    folder_id: str = ""
    # filled when the row was fetched with its course, for the calendar
    course_title: str = ""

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

    @classmethod
    def from_row(cls, row: dict) -> "Submission":
        return cls(
            student_id=row["student_id"],
            submitted_at=parse_timestamp(row["submitted_at"]),
            file_path=row.get("file_path") or "",
            file_name=row.get("file_name") or "",
            comment=row.get("comment") or "",
        )

    def is_late(self, assignment: Assignment) -> bool:
        return self.submitted_at > assignment.due_at


def parse_timestamp(text: str) -> datetime:
    """Postgres timestamptz as a local, timezone-aware datetime"""
    # older Pythons choke on the trailing Z, Postgres sends +00:00 anyway but be safe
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
    # astimezone on a naive datetime treats it as local time, which is what the teacher typed
    return datetime.combine(day, at).astimezone()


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
    # the storage policies read the course and the student from these segments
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
