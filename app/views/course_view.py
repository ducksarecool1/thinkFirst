import random

import customtkinter as ctk  # type: ignore[import-not-found]
from PIL import Image  # type: ignore[import-not-found]

from app import config
from app.courses import MAX_FOLDER_NAME_LENGTH, Course, Folder
from app.views.base_view import BaseView
from app.widgets import ui

IMAGE_SIZE = (180, 180)
FOLDER_ICON_SIZE = (32, 32)
FOLDER_INDENT = 24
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
        self.columnconfigure(1, weight=1)
        self.rowconfigure(2, weight=1)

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

        # Shown only when a teacher opens one of their own saved courses
        self.add_students_btn = ui.primary_button(
            self, "Add students", lambda: self.app.show_view("AddStudentView")
        )
        self.add_students_btn.grid(row=0, column=2, sticky="ne", padx=(config.PADDING, 0))
        self.add_students_btn.grid_remove()

        self.back_btn = ui.secondary_button(
            self, "Back", lambda: self.app.show_view(self.back_view)
        )
        self.back_btn.grid(row=1, column=0, pady=config.PADDING, sticky="w")
        self.back_btn.bind("<Return>", lambda _e: self.app.show_view(self.back_view))

        self.left_contrast_box = ctk.CTkFrame(
            self,
            width=IMAGE_SIZE[0],
            height=0,
            fg_color=config.COLOR_SURFACE_ALT,
            border_width=1,
            border_color=config.COLOR_BORDER,
            corner_radius=8,
        )
        self.left_contrast_box.grid(row=2, column=0, padx=(0, config.PADDING), sticky="nsew")

        self.contrast_box = ctk.CTkFrame(
            self,
            fg_color=config.COLOR_SURFACE_ALT,
            border_width=1,
            border_color=config.COLOR_BORDER,
            corner_radius=8,
        )
        self.contrast_box.grid(row=2, column=1, columnspan=2, sticky="nsew")

        self.materials_label = ui.body_label(self.contrast_box, text="Materials")
        self.materials_label.configure(font=config.FONT_HEADING)
        self.materials_label.pack(anchor="w", padx=config.PADDING, pady=(config.PADDING, 12))

        self.getfolderf = "250px-Icons8_flat_folder.svg.png"
        self._folder_base_image = Image.open(config.ASSETS_DIR / self.getfolderf)
        self.folder_color = random.choice(list(FOLDER_COLORS))
        self.foldericon = self._make_folder_icon(self.folder_color)

        self.can_edit = False
        # Parent for the next added folder, None adds directly under Materials
        self.selected_folder: Folder | None = None
        # Dashboards build new Course objects on each visit, so keep in-memory folders by course id
        self._folders_by_course: dict[str, list[Folder]] = {}

        self.folder_list = ctk.CTkFrame(self.contrast_box, fg_color="transparent")
        self.folder_list.pack(anchor="w", fill="x", padx=config.PADDING)

        self.folder_controls = ctk.CTkFrame(self.contrast_box, fg_color="transparent")
        self.folder_controls.pack(anchor="w", padx=config.PADDING, pady=(8, config.PADDING))
        self.folder_name_var = ctk.StringVar()
        self.folder_entry = ui.entry(self.folder_controls, self.folder_name_var)
        self.folder_entry.pack(side="left")
        self.folder_entry.bind("<Return>", lambda _e: self._on_add_folder())
        self.add_folder_btn = ui.primary_button(
            self.folder_controls, "Add folder", self._on_add_folder, width=100
        )
        self.add_folder_btn.pack(side="left", padx=(8, 0))
        self.folder_target_label = ui.body_label(self.folder_controls, muted=True)
        self.folder_target_label.pack(side="left", padx=(12, 0))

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
        if course.id:
            course.folders = self._folders_by_course.setdefault(course.id, course.folders)
        self.can_edit = back_view == "TeacherDashboardView"
        self.selected_folder = None
        self.folder_name_var.set("")
        if self.can_edit:
            self.folder_controls.pack(anchor="w", padx=config.PADDING, pady=(8, config.PADDING))
        else:
            self.folder_controls.pack_forget()
        self._refresh_folders()

        # CTkLabel ignores image=None, so a blank image is what clears the previous course's
        if course.image_path:
            picture = Image.open(course.image_path)
        else:
            picture = Image.new("RGB", IMAGE_SIZE, config.COLOR_SURFACE_ALT)
        self.image_label.configure(image=ctk.CTkImage(light_image=picture, size=IMAGE_SIZE))

    def _refresh_folders(self) -> None:
        for child in self.folder_list.winfo_children():
            child.destroy()
        # Kept by slash path so tests can invoke specific nested folder buttons
        self.folder_buttons: dict[str, ctk.CTkButton] = {}

        if not self.course.folders:
            empty_text = "No folders yet. Add one below." if self.can_edit else "No materials yet."
            ui.body_label(self.folder_list, text=empty_text, muted=True).pack(anchor="w")
        self._add_folder_rows(self.course.folders, depth=0, path="")

        if self.selected_folder is None:
            self.folder_target_label.configure(text="Adds to Materials")
        else:
            self.folder_target_label.configure(text=f"Adds inside {self.selected_folder.name}")

    def _add_folder_rows(self, folders: list[Folder], depth: int, path: str) -> None:
        for folder in folders:
            folder_path = f"{path}/{folder.name}"
            # Compare by identity because folders in different parents can share a name
            selected = folder is self.selected_folder
            button = ctk.CTkButton(
                self.folder_list,
                text=folder.name,
                image=self.foldericon,
                compound="left",
                anchor="w",
                font=config.FONT_BODY,
                text_color=config.COLOR_ACCENT if selected else config.COLOR_TEXT,
                fg_color=config.COLOR_SURFACE if selected else "transparent",
                hover_color=config.COLOR_SURFACE,
                command=lambda f=folder: self._on_folder_click(f),
            )
            button.pack(anchor="w", padx=(depth * FOLDER_INDENT, 0), pady=2)
            self.folder_buttons[folder_path] = button
            self._add_folder_rows(folder.subfolders, depth + 1, folder_path)

    def _on_folder_click(self, folder: Folder) -> None:
        if not self.can_edit:
            return
        self.selected_folder = None if folder is self.selected_folder else folder
        self._refresh_folders()

    def _on_add_folder(self) -> None:
        name = self.folder_name_var.get().strip()
        if not name or len(name) > MAX_FOLDER_NAME_LENGTH:
            ui.mark_invalid(self.folder_entry)
            problem = "Type a folder name first" if not name else (
                f"Folder names can be at most {MAX_FOLDER_NAME_LENGTH} characters"
            )
            self.app.set_status(problem)
            return
        self.course.add_folder(name, self.selected_folder)
        self.folder_name_var.set("")
        self._refresh_folders()
        self.app.set_status(f"Added folder {name}")
