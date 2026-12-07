import customtkinter as ctk
from PIL import Image

from app import config
from app.courses import Course
from app.views.base_view import BaseView
from app.widgets import ui

IMAGE_SIZE = (180, 180)


class CourseView(BaseView):
    def build(self) -> None:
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
            self, "Back", lambda: self.app.show_view("DashboardView")
        )
        self.back_btn.grid(row=1, column=0, pady=config.PADDING, sticky="w")

    def set_course(self, course: Course) -> None:
        self.course = course
        self.title_label.configure(text=course.title)
        self.desc_label.configure(text=course.description)

        # CTkLabel ignores image=None, so a blank image is what clears the previous course's
        if course.image_path:
            picture = Image.open(course.image_path)
        else:
            picture = Image.new("RGB", IMAGE_SIZE, config.COLOR_SURFACE_ALT)
        self.image_label.configure(image=ctk.CTkImage(light_image=picture, size=IMAGE_SIZE))
