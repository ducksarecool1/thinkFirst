import random

import customtkinter as ctk  # type: ignore[import-not-found]
from PIL import Image  # type: ignore[import-not-found]

from app import config
from app.courses import Course
from app.views.base_view import BaseView
from app.widgets import ui

IMAGE_SIZE = (180, 180)
FOLDER_ICON_SIZE = (32, 32)
FOLDER_COLORS = {
    "blue": (59, 130, 246),
    "red": (239, 68, 68),
    "orange": (249, 115, 22),
    "yellow": (234, 179, 8),
    "green": (34, 197, 94),
}


def _tint_folder(image: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    gray = rgba.convert("L")
    max_l = max(1, gray.getextrema()[1])
    # Scale each channel by relative brightness so the two-tone folder shading stays intact
    channels = [gray.point(lambda v, c=ch: int(c * v / max_l)) for ch in rgb]
    return Image.merge("RGBA", (*channels, alpha))


class CourseView(BaseView):
    def build(self) -> None:
        # Teachers and students reach this page from different dashboards
        self.back_view = "DashboardView"

        self.image_label = ctk.CTkLabel(
            self,
            text="",
            width=IMAGE_SIZE[0],
            height=IMAGE_SIZE[1],
            fg_color=config.COLOR_SURFACE_ALT,
            corner_radius=8,
        )
        self.image_label.grid(row=0, column=0, padx=(0, config.PADDING), sticky="n")

        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nw")

        self.title_label = ui.title_label(right)
        self.title_label.pack(anchor="w")

        self.desc_label = ui.body_label(right, wraplength=400)
        self.desc_label.pack(anchor="w", pady=(8, 0))

        self.back_btn = ui.secondary_button(
            self, "Back", lambda: self.app.show_view(self.back_view)
        )
        self.back_btn.grid(row=1, column=0, pady=config.PADDING, sticky="w")

        self.back_btn.bind("<Return>", lambda _e: self.app.show_view(self.back_view))

        #materials text
        self.materials_label = ui.body_label(self, text="Materials")
        self.materials_label.bind("<Return>", lambda _e: self.app.show_view("DashboardView"))
        self.materials_label.configure(font=(config.FONT_BODY[0], 24))
        self.materials_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, config.PADDING))

        #show icons to click into course material folder

        self.getfolderf = "250px-Icons8_flat_folder.svg.png"
        self._folder_base_image = Image.open(config.ASSETS_DIR / self.getfolderf)
        self.folder_color = random.choice(list(FOLDER_COLORS))
        self.foldericon = self._make_folder_icon(self.folder_color)
        folder_row = ctk.CTkFrame(self, fg_color="transparent")
        folder_row.grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, config.PADDING))

        self.folder_btn = ctk.CTkButton(
            folder_row,
            text="",
            image=self.foldericon,
            width=FOLDER_ICON_SIZE[0],
            height=FOLDER_ICON_SIZE[1],
            fg_color="transparent",
            hover_color=config.COLOR_SURFACE,
            command=lambda: self.app.show_view("CourseMaterialView"),
        )
        self.folder_btn.pack(side="left", padx=(0, 6))

        self.folder_text = ui.body_label(folder_row, text="Example Folder")
        self.folder_text.pack(side="left")

        # Shown only when a teacher opens one of their own saved courses
        self.add_students_btn = ui.primary_button(
            self, "Add students", lambda: self.app.show_view("AddStudentView")
        )
        self.add_students_btn.grid(row=4, column=0, columnspan=2, sticky="w")
        self.add_students_btn.grid_remove()

    def _make_folder_icon(self, color: str) -> ctk.CTkImage:
        tinted = _tint_folder(self._folder_base_image, FOLDER_COLORS[color])
        return ctk.CTkImage(light_image=tinted, size=FOLDER_ICON_SIZE)

    def set_course(self, course: Course, back_view: str = "DashboardView") -> None:
        self.course = course
        self.back_view = back_view
        self.title_label.configure(text=course.title)
        self.desc_label.configure(text=course.description)
        if back_view == "TeacherDashboardView" and course.id:
            self.add_students_btn.grid()
        else:
            self.add_students_btn.grid_remove()

        self.folder_color = random.choice(list(FOLDER_COLORS))
        self.foldericon = self._make_folder_icon(self.folder_color)
        self.folder_btn.configure(image=self.foldericon)

        # CTkLabel ignores image=None, so a blank image is what clears the previous course's
        if course.image_path:
            picture = Image.open(course.image_path)
        else:
            picture = Image.new("RGB", IMAGE_SIZE, config.COLOR_SURFACE_ALT)
        self.image_label.configure(image=ctk.CTkImage(light_image=picture, size=IMAGE_SIZE))
