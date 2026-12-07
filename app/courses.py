from dataclasses import dataclass

MAX_TITLE_LENGTH = 100
MAX_DESCRIPTION_LENGTH = 2000


@dataclass
class Course:
    title: str
    description: str
    image_path: str = ""
    # Supabase row id, empty for a course that is not saved
    id: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Course":
        # The table's id is a bigint, kept as text so an unsaved course can use ""
        return cls(title=row["title"], description=row.get("description") or "", id=str(row["id"]))
