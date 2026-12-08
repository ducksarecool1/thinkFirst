from dataclasses import dataclass, field

@dataclass
class Folder:
    name: str
    subfolders: list["Folder"] = field(default_factory=list)

@dataclass
class Course:
    title: str
    description: str
    image_path: str = ""
    folders: list[Folder] = field(default_factory=list)

    def add_folder(self, name, parent=None):
        folder = Folder(name)
        target = parent.subfolders if parent else self.folders
        target.append(folder)
        return folder 

COURSES = [
    Course("Course 1", "Description for course 1."),
    Course("Course 2", "Description for course 2."),
    Course("Course 3", "Description for course 3."),
]