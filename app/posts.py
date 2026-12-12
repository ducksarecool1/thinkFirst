from dataclasses import dataclass
from datetime import datetime

from app.assignments import parse_timestamp

MAX_POST_LENGTH = 2000


@dataclass
class Post:
    """An announcement a teacher wrote to one of their courses"""

    body: str
    created_at: datetime
    id: str = ""
    course_id: str = ""
    course_title: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Post":
        course = row.get("courses") or {}
        return cls(
            body=row["body"],
            created_at=parse_timestamp(row["created_at"]),
            id=str(row["id"]),
            course_id=str(row.get("course_id", "")),
            course_title=course.get("title", ""),
        )


def post_problem(body: str, course_id: str) -> str | None:
    if not course_id:
        return "Pick the course this update is for."
    if not body:
        return "Write something to post first."
    if len(body) > MAX_POST_LENGTH:
        return f"Keep updates to {MAX_POST_LENGTH} characters or fewer."
    return None
