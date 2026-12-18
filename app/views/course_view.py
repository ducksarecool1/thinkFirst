import random

import customtkinter as ctk
from PIL import Image

from app import config
from app.assignments import Assignment, format_due
from app.courses import MAX_FOLDER_NAME_LENGTH, Course, Folder
from app.services import SupabaseError, create_folder, fetch_assignments, fetch_folders
from app.views.assignment_view import assignment_error_text
from app.views.base_view import BaseView
from app.widgets import ui
from app.widgets.sketch import sketch

IMAGE_SIZE = (180, 180)
FOLDER_ICON_SIZE = (32, 32)
FOLDER_INDENT = 24
ASSIGNMENT_ICON_SIZE = (24, 24)
UPCOMING_COUNT = 5
LOADING_MATERIALS = "Loading materials..."  # drawn as the pencil, not shown as text
FOLDER_COLORS = {
    "blue": (59, 130, 246),
    "red": (239, 68, 68),
    "orange": (249, 115, 22),
    "yellow": (234, 179, 8),
    "green": (34, 197, 94),
}


def _tint_folder(image: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
    # recolour by brightness, alpha untouched
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    gray = rgba.convert("L")
    max_l = max(1, gray.getextrema()[1])
    channels = [gray.point(lambda v, c=ch: int(c * v / max_l)) for ch in rgb]
    return Image.merge("RGBA", (*channels, alpha))


class CourseView(BaseView):
    def build(self) -> None:
        self.back_view = "DashboardView"
        self.columnconfigure(1, weight=1)
        self.rowconfigure(2, weight=1)

        self.image_label = ctk.CTkLabel(
            self,
            text="",
            width=IMAGE_SIZE[0],
            height=IMAGE_SIZE[1],
            fg_color=config.COLOR_SURFACE,
            corner_radius=config.RADIUS_CARD,
        )
        sketch(self.image_label, width=1.3, color=config.COLOR_BORDER)
        self.image_label.grid(row=0, column=0, padx=(0, config.PADDING), sticky="n")

        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nw")

        self.title_label = ui.title_label(right)
        self.title_label.pack(anchor="w")

        self.desc_label = ui.body_label(right, wraplength=420, muted=True)
        self.desc_label.pack(anchor="w", pady=(8, 0))
        self.stats_label = ctk.CTkLabel(
            right, text="", font=config.FONT_BODY, text_color=config.COLOR_ACCENT_SOFT
        )
        self.stats_label.pack(anchor="w", pady=(4, 0))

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

        self.calendar_btn = ui.secondary_button(self, "Calendar", self._on_calendar)
        self.calendar_btn.grid(row=1, column=1, pady=config.PADDING, sticky="w")

        self.left_contrast_box = ui.panel(self, width=IMAGE_SIZE[0], height=0)
        self.left_contrast_box.grid(row=2, column=0, padx=(0, config.PADDING), sticky="nsew")
        self.left_contrast_box.pack_propagate(False)

        upcoming_heading = ui.heading_label(self.left_contrast_box, text="Due soon")
        upcoming_heading.pack(anchor="w", padx=16, pady=(12, 4))
        self.upcoming_list = ctk.CTkFrame(self.left_contrast_box, fg_color="transparent")
        self.upcoming_list.pack(anchor="w", fill="x", padx=16, pady=(0, 12))

        self.contrast_box = ui.panel(self)
        self.contrast_box.grid(row=2, column=1, columnspan=2, sticky="nsew")

        self.materials_label = ui.title_label(self.contrast_box, "Materials", font=config.FONT_HEADING)
        self.materials_label.pack(anchor="w", padx=20, pady=(14, 8))

        self.getfolderf = "250px-Icons8_flat_folder.svg.png"
        self._folder_base_image = Image.open(config.ASSETS_DIR / self.getfolderf)
        self.folder_color = random.choice(list(FOLDER_COLORS))
        self.foldericon = self._make_folder_icon(self.folder_color)

        self.can_edit = False
        self.selected_folder: Folder | None = None
        self._load_id = 0
        self.folders_message = ""

        self.folder_list = ctk.CTkFrame(self.contrast_box, fg_color="transparent")
        self.folder_list.pack(anchor="w", fill="x", padx=20)

        self.folder_controls = ctk.CTkFrame(self.contrast_box, fg_color="transparent")
        self.folder_controls.pack(anchor="w", padx=20, pady=(8, 18))
        self.folder_name_var = ctk.StringVar()
        self.folder_entry = ui.entry(self.folder_controls, self.folder_name_var)
        self.folder_entry.pack(side="left")
        self.folder_entry.bind("<Return>", lambda _e: self._on_add_folder())
        self.add_folder_btn = ui.primary_button(
            self.folder_controls, "Add folder", self._on_add_folder, width=100
        )
        self.add_folder_btn.pack(side="left", padx=(8, 0))
        self.new_assignment_btn = ui.primary_button(
            self.folder_controls, "New assignment", self._on_new_assignment, width=130
        )
        self.new_assignment_btn.pack(side="left", padx=(8, 0))
        self.folder_target_label = ui.body_label(self.folder_controls, muted=True)
        self.folder_target_label.pack(side="left", padx=(12, 0))

        self.assignment_icon = ui.assignment_icon(ASSIGNMENT_ICON_SIZE)
        self.assignments: list[Assignment] = []
        self.assignments_message = ""

    def on_show(self) -> None:
        if hasattr(self, "course"):
            self._refresh_folders()

    def _make_folder_icon(self, color: str) -> ctk.CTkImage:
        tinted = _tint_folder(self._folder_base_image, FOLDER_COLORS[color])
        return ctk.CTkImage(light_image=tinted, size=FOLDER_ICON_SIZE)

    def set_course(self, course: Course, back_view: str = "DashboardView") -> None:
        self.course = course
        self.back_view = back_view
        self.title_label.configure(text=course.title)
        self.desc_label.configure(text=course.description)
        # an empty label still takes a line, a gap between the title and the stats under it
        self.desc_label.pack_forget()
        if course.description:
            self.desc_label.pack(anchor="w", pady=(8, 0), before=self.stats_label)
        if back_view == "TeacherDashboardView" and course.id:
            self.add_students_btn.grid()
        else:
            self.add_students_btn.grid_remove()

        self.folder_color = random.choice(list(FOLDER_COLORS))
        self.foldericon = self._make_folder_icon(self.folder_color)
        # the role isn't kept on this view: coming from the teacher dashboard is what makes you
        # the teacher here. Row-level security checks for real on every write anyway
        self.can_edit = back_view == "TeacherDashboardView"
        self.selected_folder = None
        self.folder_name_var.set("")
        ui.set_enabled(self.add_folder_btn, True)
        ui.set_enabled(self.new_assignment_btn, bool(course.id))
        if self.can_edit:
            self.folder_controls.pack(anchor="w", padx=20, pady=(8, 18))
        else:
            self.folder_controls.pack_forget()
        self._load_folders()

        if course.image_path:
            picture = Image.open(course.image_path)
            initial = ""
        else:
            picture = Image.new("RGB", IMAGE_SIZE, config.COLOR_SURFACE)
            # no picture of its own: the first letter of the title, big and handwritten
            initial = course.title.strip()[:1].upper()
        self.image_label.configure(
            image=ctk.CTkImage(light_image=picture, size=IMAGE_SIZE), text=initial,
            compound="center", font=(config.FONT_HANDWRITTEN, 110),
            text_color=config.COLOR_ACCENT,
        )

    def _load_folders(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        self.folders_message = ""
        self.assignments = []
        self.assignments_message = ""
        if not self.course.id or not self.app.session:
            self._refresh_folders()
            return

        self.course.folders = []
        self.folders_message = LOADING_MATERIALS
        self._refresh_folders()
        token = self.app.session["access_token"]
        course_id = self.course.id
        self.app.run_in_background(
            lambda: fetch_folders(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, course_id),
            lambda rows, error: self._on_folders_loaded(load_id, rows, error),
        )
        self.app.run_in_background(
            lambda: fetch_assignments(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, course_id
            ),
            lambda rows, error: self._on_assignments_loaded(load_id, rows, error),
        )

    def _on_assignments_loaded(
        self, load_id: int, rows: list[dict] | None, error: SupabaseError | None
    ) -> None:
        if load_id != self._load_id:
            return
        if error is not None or rows is None:
            self.assignments = []
            self.assignments_message = assignment_error_text(error, "see these assignments")
        else:
            self.assignments = [Assignment.from_row(row) for row in rows]
            self.assignments_message = ""
        self._refresh_folders()

    def _on_folders_loaded(
        self, load_id: int, rows: list[dict] | None, error: SupabaseError | None
    ) -> None:
        if load_id != self._load_id:
            return
        if error is not None or rows is None:
            self.folders_message = folder_error_text(error)
            self.app.set_status("Could not load materials")
        else:
            self.folders_message = ""
            self.course.load_folders(rows)
        self._refresh_folders()

    def _refresh_folders(self) -> None:
        for child in self.folder_list.winfo_children():
            child.destroy()
        self.folder_buttons: dict[str, ctk.CTkButton] = {}
        self.assignment_buttons: dict[str, ctk.CTkButton] = {}

        if self.folders_message == LOADING_MATERIALS:
            ui.loader(self.folder_list, "Loading materials", small=True).show(anchor="w")
        elif self.folders_message:
            ui.body_label(self.folder_list, text=self.folders_message, muted=True).pack(anchor="w")
        elif not self.course.folders and not self.assignments:
            empty_text = (
                "No folders or assignments yet. Add them below."
                if self.can_edit else "No materials yet."
            )
            ui.body_label(self.folder_list, text=empty_text, muted=True).pack(anchor="w")
        if self.assignments_message:
            ui.body_label(
                self.folder_list, text=self.assignments_message, muted=True, wraplength=420
            ).pack(anchor="w")
        self._add_folder_rows(self.course.folders, depth=0, path="")
        known = {f.id for _, f in self.course.folder_paths() if f.id}
        # folder we don't know about -> show it under Materials instead of losing it
        loose = [a for a in self.assignments if a.folder_id not in known]
        self._add_assignment_rows(loose, depth=0, path="")
        self._refresh_upcoming()
        self._refresh_stats()

        if self.selected_folder is None:
            self.folder_target_label.configure(text="Adds to Materials")
        else:
            self.folder_target_label.configure(text=f"Adds inside {self.selected_folder.name}")

    def _add_folder_rows(self, folders: list[Folder], depth: int, path: str) -> None:
        for folder in folders:
            folder_path = f"{path}/{folder.name}"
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
            if folder.id:
                inside = [a for a in self.assignments if a.folder_id == folder.id]
                self._add_assignment_rows(inside, depth + 1, folder_path)

    def _add_assignment_rows(self, assignments: list[Assignment], depth: int, path: str) -> None:
        for assignment in assignments:
            button = ctk.CTkButton(
                self.folder_list,
                text=f"{assignment.title}  \u2013  due {format_due(assignment.due_at)}",
                image=self.assignment_icon,
                compound="left",
                anchor="w",
                font=config.FONT_BODY,
                text_color=config.COLOR_TEXT,
                fg_color="transparent",
                hover_color=config.COLOR_SURFACE,
                command=lambda a=assignment: self._open_assignment(a),
            )
            button.pack(anchor="w", padx=(depth * FOLDER_INDENT, 0), pady=2)
            self.assignment_buttons[f"{path}/{assignment.title}"] = button

    def _refresh_upcoming(self) -> None:
        for child in self.upcoming_list.winfo_children():
            child.destroy()
        upcoming = [a for a in self.assignments if not a.is_past_due()][:UPCOMING_COUNT]
        if not upcoming:
            ui.body_label(self.upcoming_list, text="Nothing due.", muted=True).pack(anchor="w")
        for assignment in upcoming:
            ctk.CTkLabel(
                self.upcoming_list,
                text=f"{assignment.title}\n{format_due(assignment.due_at)}",
                font=config.FONT_SMALL,
                text_color=config.COLOR_TEXT,
                justify="left",
                anchor="w",
                wraplength=IMAGE_SIZE[0] - 30,
            ).pack(anchor="w", pady=(0, 6))

    def _refresh_stats(self) -> None:
        """'3 assignments  ·  2 folders  ·  next due Mon Dec 14' under the title"""
        if self.folders_message or self.assignments_message:
            self.stats_label.configure(text="")  # still loading, or it failed and says so below
            return
        assignments = len(self.assignments)
        folders = len(self.course.folder_paths())
        parts = [
            f"{assignments} assignment{'' if assignments == 1 else 's'}",
            f"{folders} folder{'' if folders == 1 else 's'}",
        ]
        upcoming = [a for a in self.assignments if not a.is_past_due()]
        if upcoming:
            parts.append(f"next due {format_due(min(upcoming, key=lambda a: a.due_at).due_at)}")
        self.stats_label.configure(text="  \u00b7  ".join(parts))

    def _open_assignment(self, assignment: Assignment) -> None:
        self.app.views["AssignmentView"].open_for(
            assignment, self.course, self.can_edit, back_view="CourseView"
        )

    def _on_new_assignment(self) -> None:
        if ui.is_disabled(self.new_assignment_btn):
            return
        self.app.views["CreateAssignmentView"].open_for(self.course, self.selected_folder)

    def _on_calendar(self) -> None:
        self.app.views["CalendarView"].open_for(
            back_view="CourseView", is_teacher=self.can_edit, course=self.course
        )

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
        if ui.is_disabled(self.add_folder_btn):
            return

        course = self.course
        parent = self.selected_folder
        if not course.id:  # never saved, so nothing to save the folder to either
            course.add_folder(name, parent)
            self._on_folder_added(name)
            return
        if not self.app.session:
            self.app.set_status("Log in again to add folders")
            return

        token = self.app.session["access_token"]
        load_id = self._load_id
        ui.set_enabled(self.add_folder_btn, False)
        self.app.set_status(f"Adding folder {name}...")

        def on_done(row: dict | None, error: SupabaseError | None) -> None:
            ui.set_enabled(self.add_folder_btn, True)
            if load_id != self._load_id:
                return
            if error is not None or row is None:
                self.app.set_status(folder_error_text(error))
                return
            course.add_folder(row["name"], parent, str(row["id"]))
            self._on_folder_added(row["name"])

        self.app.run_in_background(
            lambda: create_folder(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                course.id, name, parent.id if parent else "",
            ),
            on_done,
        )

    def _on_folder_added(self, name: str) -> None:
        self.folder_name_var.set("")
        self._refresh_folders()
        self.app.set_status(f"Added folder {name}")


def folder_error_text(error: SupabaseError | None) -> str:
    """Turn a failed folder request into a message for the user"""
    if error is None:
        return "Could not load the materials."
    if error.status == 401:
        return "Your session has expired. Log out and sign in again."
    if error.code in ("PGRST205", "42P01"):
        return "Folders are not set up yet. Run supabase/create_folders_table.sql in Supabase."
    if error.code == "42501" or error.status == 403:
        return "Only the course's teacher can add folders to it."
    return str(error)
