from dataclasses import dataclass, field

MAX_TITLE_LENGTH = 100
MAX_DESCRIPTION_LENGTH = 2000
MAX_FOLDER_NAME_LENGTH = 60


@dataclass
class Folder:
    name: str
    subfolders: list["Folder"] = field(default_factory=list)
    # Supabase row id, empty for a folder that is not saved
    id: str = ""


@dataclass
class Course:
    title: str
    description: str
    image_path: str = ""
    # Supabase row id, empty for a course that is not saved
    id: str = ""
    folders: list[Folder] = field(default_factory=list)

    def add_folder(self, name: str, parent: Folder | None = None, folder_id: str = "") -> Folder:
        folder = Folder(name, id=folder_id)
        siblings = parent.subfolders if parent else self.folders
        siblings.append(folder)
        return folder

    def load_folders(self, rows: list[dict]) -> None:
        """Rebuild the folder tree from Supabase rows of id, parent_id and name"""
        self.folders = []
        by_id: dict[str, Folder] = {}
        # A child can only be saved after its parent, so ordering by id puts parents first
        for row in sorted(rows, key=lambda r: int(r["id"])):
            parent_id = str(row["parent_id"]) if row.get("parent_id") is not None else ""
            parent = by_id.get(parent_id)
            if parent_id and parent is None:
                continue
            by_id[str(row["id"])] = self.add_folder(row["name"], parent, str(row["id"]))

    def folder_paths(self) -> list[tuple[str, Folder]]:
        """Every saved folder with its slash path, parents before children"""
        found: list[tuple[str, Folder]] = []

        def walk(folders: list[Folder], prefix: str) -> None:
            for folder in folders:
                path = f"{prefix}/{folder.name}"
                found.append((path, folder))
                walk(folder.subfolders, path)

        walk(self.folders, "")
        return found

    def find_folder(self, folder_id: str) -> Folder | None:
        if not folder_id:
            return None
        return next((f for _, f in self.folder_paths() if f.id == folder_id), None)

    @classmethod
    def from_row(cls, row: dict) -> "Course":
        # The table's id is a bigint, kept as text so an unsaved course can use ""
        return cls(title=row["title"], description=row.get("description") or "", id=str(row["id"]))
