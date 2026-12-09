from dataclasses import dataclass, field

MAX_TITLE_LENGTH = 100
MAX_DESCRIPTION_LENGTH = 2000
MAX_FOLDER_NAME_LENGTH = 60


@dataclass
class Folder:
    name: str
    subfolders: list["Folder"] = field(default_factory=list)


@dataclass
class Course:
    title: str
    description: str
    image_path: str = ""
    # Supabase row id, empty for a course that is not saved
    id: str = ""
    # Kept in memory only, not saved to Supabase
    folders: list[Folder] = field(default_factory=list)

    def add_folder(self, name: str, parent: Folder | None = None) -> Folder:
        folder = Folder(name)
        siblings = parent.subfolders if parent else self.folders
        siblings.append(folder)
        return folder

    @classmethod
    def from_row(cls, row: dict) -> "Course":
        # The table's id is a bigint, kept as text so an unsaved course can use ""
        return cls(title=row["title"], description=row.get("description") or "", id=str(row["id"]))
