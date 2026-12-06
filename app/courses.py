from dataclasses import dataclass


@dataclass
class Course:
    title: str
    description: str
    image_path: str = ""


COURSES = [
    Course("Course 1", "Description for course 1."),
    Course("Course 2", "Description for course 2."),
    Course("Course 3", "Description for course 3."),
]