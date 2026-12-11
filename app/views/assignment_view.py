import tkinter as tk
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from app import config
from app.assignments import (
    MAX_COMMENT_LENGTH,
    MAX_UPLOAD_BYTES,
    SUBMISSIONS_BUCKET,
    Assignment,
    Submission,
    format_due,
    submission_path,
)
from app.courses import Course, Folder
from app.services import (
    SupabaseError,
    download_submission_file,
    fetch_enrolled_student_ids,
    fetch_folders,
    fetch_students,
    fetch_submissions,
    move_assignment,
    save_submission,
    upload_submission_file,
)
from app.views.base_view import BaseView
from app.widgets import ui

NO_FOLDER = "Materials (no folder)"
COMMENT_HEIGHT = 80
ICON_SIZE = (40, 40)


class AssignmentView(BaseView):
    """One assignment. Teachers see the dropbox of everyone's submissions, students hand in work"""

    def build(self) -> None:
        self.assignment: Assignment | None = None
        self.course: Course | None = None
        self.is_teacher = False
        self.back_view = "CourseView"
        self._load_id = 0

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x")
        self.icon_label = ctk.CTkLabel(header, text="", image=ui.assignment_icon(ICON_SIZE))
        self.icon_label.pack(side="left", padx=(0, 12), anchor="n")
        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left", fill="x", expand=True)
        self.title_label = ui.title_label(titles)
        self.title_label.pack(anchor="w")
        self.due_label = ui.body_label(titles, muted=True)
        self.due_label.pack(anchor="w")

        self.back_btn = ui.secondary_button(
            header, "Back", lambda: self.app.show_view(self.back_view), width=90
        )
        self.back_btn.pack(side="right", anchor="n")

        self.instructions_label = ui.body_label(self, wraplength=640)
        self.instructions_label.pack(anchor="w", pady=(8, 8))

        # Teacher only: file the assignment in a folder
        self.folder_bar = ctk.CTkFrame(self, fg_color="transparent")
        ui.body_label(self.folder_bar, "Folder:").pack(side="left", padx=(0, 8))
        self.folder_var = tk.StringVar(value=NO_FOLDER)
        self.folder_menu = ctk.CTkOptionMenu(
            self.folder_bar,
            variable=self.folder_var,
            values=[NO_FOLDER],
            command=self._on_move,
            font=config.FONT_BODY,
            dropdown_font=config.FONT_BODY,
            fg_color=config.COLOR_SURFACE,
            button_color=config.COLOR_SURFACE_ALT,
            button_hover_color=config.COLOR_BORDER,
            text_color=config.COLOR_TEXT,
        )
        self.folder_menu.pack(side="left")
        self.folder_choices: dict[str, Folder | None] = {NO_FOLDER: None}

        self.panel = ctk.CTkFrame(
            self, fg_color=config.COLOR_SURFACE_ALT, border_width=1,
            border_color=config.COLOR_BORDER, corner_radius=8,
        )
        self.panel.pack(fill="both", expand=True, pady=(8, 0))
        self.panel_heading = ui.body_label(self.panel)
        self.panel_heading.configure(font=config.FONT_HEADING)
        self.panel_heading.pack(anchor="w", padx=config.PADDING, pady=(10, 0))
        self.panel_message = ui.body_label(self.panel, muted=True, wraplength=600)
        self.panel_message.pack(anchor="w", padx=config.PADDING, pady=(0, 6))

        # Teacher: the dropbox, one row per student
        self.dropbox_list = ctk.CTkScrollableFrame(self.panel, fg_color="transparent")
        self.dropbox_list.columnconfigure(1, weight=1)
        self.download_buttons: dict[str, ctk.CTkButton] = {}

        # Student: the hand-in form
        self.submit_form = ctk.CTkFrame(self.panel, fg_color="transparent")
        file_row = ctk.CTkFrame(self.submit_form, fg_color="transparent")
        file_row.pack(anchor="w", fill="x", pady=(0, 8))
        self.choose_btn = ui.secondary_button(file_row, "Choose file", self._on_choose_file)
        self.choose_btn.pack(side="left")
        self.file_label = ui.body_label(file_row, muted=True)
        self.file_label.pack(side="left", padx=(12, 0))
        ui.body_label(self.submit_form, "Comment (optional):").pack(anchor="w")
        self.comment_box = ctk.CTkTextbox(
            self.submit_form,
            height=COMMENT_HEIGHT,
            font=config.FONT_BODY,
            fg_color=config.COLOR_SURFACE,
            border_color=config.COLOR_BORDER,
            border_width=2,
            text_color=config.COLOR_TEXT,
            wrap="word",
        )
        self.comment_box.pack(fill="x", pady=(4, 8))
        self.submit_btn = ui.primary_button(self.submit_form, "Submit", self._on_submit)
        self.submit_btn.pack(anchor="e")

        self.chosen_file: Path | None = None
        self.my_submission: Submission | None = None

    def open_for(
        self, assignment: Assignment, course: Course, is_teacher: bool, back_view: str
    ) -> None:
        self.assignment = assignment
        self.course = course
        self.is_teacher = is_teacher
        self.back_view = back_view
        self.chosen_file = None
        self.my_submission = None
        self.app.show_view("AssignmentView")

    def on_show(self) -> None:
        assignment = self.assignment
        if assignment is None:
            return
        course_title = self.course.title if self.course else assignment.course_title
        self.title_label.configure(text=assignment.title)
        late = "  (past due)" if assignment.is_past_due() else ""
        self.due_label.configure(
            text=f"{course_title}  |  Due {format_due(assignment.due_at)}{late}"
        )
        self.instructions_label.configure(text=assignment.instructions or "No instructions.")
        self.app.set_status(assignment.title)

        self.dropbox_list.pack_forget()
        self.submit_form.pack_forget()
        self.folder_bar.pack_forget()
        if self.is_teacher:
            self.folder_bar.pack(anchor="w", pady=(0, 4), before=self.panel)
            self.panel_heading.configure(text="Dropbox")
            self.dropbox_list.pack(fill="both", expand=True, padx=8, pady=(0, 8))
            self._fill_folder_menu()
        else:
            self.panel_heading.configure(text="Your work")
            self.submit_form.pack(fill="x", padx=config.PADDING, pady=(0, config.PADDING))
            self.comment_box.delete("1.0", "end")
            self._show_chosen_file()
        self._load()

    # ---- loading -------------------------------------------------------------

    def _load(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        for child in self.dropbox_list.winfo_children():
            child.destroy()
        self.download_buttons = {}
        if not self.app.session or self.app.session.get("offline") or self.assignment is None:
            self.panel_message.configure(text="Log in with a real account to see submissions.")
            return
        self.panel_message.configure(text="Loading...")
        token = self.app.session["access_token"]
        assignment = self.assignment
        course = self.course

        if self.is_teacher:
            def work() -> tuple:
                url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
                rows = fetch_submissions(url, key, token, assignment.id)
                students = fetch_students(url, key, token)
                enrolled = fetch_enrolled_student_ids(url, key, token, assignment.course_id)
                folders = None
                # From the calendar the course arrives without its folders
                if course is not None and not course.folders:
                    folders = fetch_folders(url, key, token, assignment.course_id)
                return rows, students, enrolled, folders

            self.app.run_in_background(
                work, lambda result, error: self._on_dropbox_loaded(load_id, result, error)
            )
        else:
            self.app.run_in_background(
                lambda: fetch_submissions(
                    config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, assignment.id
                ),
                lambda rows, error: self._on_own_loaded(load_id, rows, error),
            )

    def _on_dropbox_loaded(self, load_id: int, result, error: SupabaseError | None) -> None:
        if load_id != self._load_id:
            return
        if error is not None or result is None:
            self.panel_message.configure(text=assignment_error_text(error, "see this dropbox"))
            return
        rows, students, enrolled, folders = result
        if folders is not None and self.course is not None:
            self.course.load_folders(folders)
            self._fill_folder_menu()

        names = {s["id"]: s["username"] for s in students}
        submissions = {s.student_id: s for s in map(Submission.from_row, rows)}
        # Students who handed in work and later left the course still show up
        student_ids = sorted(set(enrolled) | set(submissions), key=lambda i: names.get(i, i).lower())
        self.panel_message.configure(
            text=f"{len(submissions)} of {len(student_ids)} students submitted"
            if student_ids else "No students in this course yet."
        )
        for row, student_id in enumerate(student_ids):
            self._add_dropbox_row(row, names.get(student_id, "Unknown student"),
                                  student_id, submissions.get(student_id))

    def _add_dropbox_row(
        self, row: int, name: str, student_id: str, submission: Submission | None
    ) -> None:
        assert self.assignment is not None
        ui.body_label(self.dropbox_list, name).grid(row=row * 2, column=0, sticky="w", padx=(4, 12))
        if submission is None:
            status, color = "Not submitted", config.COLOR_TEXT_MUTED
        else:
            status = f"Submitted {format_due(submission.submitted_at)}"
            color = config.COLOR_TEXT
            if submission.is_late(self.assignment):
                status += "  LATE"
                color = config.COLOR_ERROR
        ctk.CTkLabel(
            self.dropbox_list, text=status, font=config.FONT_BODY, text_color=color, anchor="w"
        ).grid(row=row * 2, column=1, sticky="w")

        if submission is not None and submission.file_path:
            button = ui.secondary_button(
                self.dropbox_list, f"Download {submission.file_name}",
                lambda s=submission, n=name: self._on_download(s, n),
            )
            button.grid(row=row * 2, column=2, sticky="e", pady=2)
            self.download_buttons[student_id] = button
        if submission is not None and submission.comment:
            ui.body_label(
                self.dropbox_list, f"“{submission.comment}”", muted=True, wraplength=520
            ).grid(row=row * 2 + 1, column=1, columnspan=2, sticky="w", pady=(0, 6))

    def _on_own_loaded(
        self, load_id: int, rows: list[dict] | None, error: SupabaseError | None
    ) -> None:
        if load_id != self._load_id:
            return
        if error is not None or rows is None:
            self.panel_message.configure(text=assignment_error_text(error, "see your submission"))
            return
        self.my_submission = Submission.from_row(rows[0]) if rows else None
        self._show_own_status()
        if self.my_submission and self.my_submission.comment:
            self.comment_box.delete("1.0", "end")
            self.comment_box.insert("1.0", self.my_submission.comment)

    def _show_own_status(self) -> None:
        assert self.assignment is not None
        mine = self.my_submission
        if mine is None:
            text = "Not submitted yet."
            if self.assignment.is_past_due():
                text += " It is past due, but you can still hand it in late."
            self.submit_btn.configure(text="Submit")
        else:
            text = f"Submitted {format_due(mine.submitted_at)}"
            if mine.is_late(self.assignment):
                text += " (late)"
            if mine.file_name:
                text += f" with {mine.file_name}"
            text += ". Submitting again replaces it."
            self.submit_btn.configure(text="Resubmit")
        self.panel_message.configure(text=text)

    # ---- teacher: folders and downloads -------------------------------------

    def _fill_folder_menu(self) -> None:
        self.folder_choices = {NO_FOLDER: None}
        if self.course is not None:
            for path, folder in self.course.folder_paths():
                if folder.id:
                    self.folder_choices[path.lstrip("/")] = folder
        self.folder_menu.configure(values=list(self.folder_choices))
        current = self.assignment.folder_id if self.assignment else ""
        label = next(
            (k for k, v in self.folder_choices.items() if v is not None and v.id == current),
            NO_FOLDER,
        )
        self.folder_var.set(label)

    def _on_move(self, label: str) -> None:
        assignment = self.assignment
        if assignment is None or not self.app.session or self.app.session.get("offline"):
            return
        folder = self.folder_choices.get(label)
        folder_id = folder.id if folder else ""
        if folder_id == assignment.folder_id:
            return
        token = self.app.session["access_token"]
        ui.set_enabled(self.folder_menu, False)
        self.app.set_status(f"Moving {assignment.title}...")

        def on_done(row: dict | None, error: SupabaseError | None) -> None:
            ui.set_enabled(self.folder_menu, True)
            if error is not None or row is None:
                self.app.set_status(assignment_error_text(error, "move this assignment"))
                self._fill_folder_menu()
                return
            assignment.folder_id = folder_id
            where = label if folder else "Materials"
            self.app.set_status(f"Moved {assignment.title} to {where}")

        self.app.run_in_background(
            lambda: move_assignment(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, assignment.id, folder_id
            ),
            on_done,
        )

    def _on_download(self, submission: Submission, student_name: str) -> None:
        if not self.app.session:
            return
        target = filedialog.asksaveasfilename(
            parent=self,
            title=f"Save {student_name}'s submission",
            initialfile=f"{student_name}_{submission.file_name}",
        )
        if not target:
            return
        token = self.app.session["access_token"]
        self.app.set_status(f"Downloading {submission.file_name}...")

        def work() -> str:
            data = download_submission_file(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                SUBMISSIONS_BUCKET, submission.file_path,
            )
            Path(target).write_bytes(data)
            return target

        def on_done(saved: str | None, error: SupabaseError | None) -> None:
            if error is not None or saved is None:
                self.app.set_status(assignment_error_text(error, "download this file"))
                return
            self.app.set_status(f"Saved {Path(saved).name}")

        self.app.run_in_background(work, on_done)

    # ---- student: hand in ----------------------------------------------------

    def _on_choose_file(self) -> None:
        chosen = filedialog.askopenfilename(parent=self, title="Choose the file to hand in")
        if not chosen:
            return
        path = Path(chosen)
        try:
            size = path.stat().st_size
        except OSError:
            self.app.set_status("Could not open that file")
            return
        if size > MAX_UPLOAD_BYTES:
            self.app.set_status(f"Files can be at most {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
            return
        self.chosen_file = path
        self._show_chosen_file()

    def _show_chosen_file(self) -> None:
        self.file_label.configure(
            text=self.chosen_file.name if self.chosen_file else "No file chosen"
        )

    def _on_submit(self) -> None:
        if ui.is_disabled(self.submit_btn) or self.assignment is None:
            return
        comment = self.comment_box.get("1.0", "end").strip()
        previous = self.my_submission
        keeps_file = previous is not None and bool(previous.file_path)
        if self.chosen_file is None and not comment and not keeps_file:
            self.app.set_status("Choose a file or write a comment to submit")
            return
        if len(comment) > MAX_COMMENT_LENGTH:
            self.app.set_status(f"Keep the comment to {MAX_COMMENT_LENGTH} characters or fewer")
            return
        if not self.app.session or self.app.session.get("offline"):
            self.app.set_status("Log in again to submit work")
            return

        token = self.app.session["access_token"]
        student_id = self.app.session["user"]["id"]
        assignment = self.assignment
        chosen = self.chosen_file
        load_id = self._load_id

        def work() -> dict:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            if chosen is not None:
                path = submission_path(assignment.course_id, assignment.id, student_id, chosen.name)
                upload_submission_file(
                    url, key, token, SUBMISSIONS_BUCKET, path, chosen.read_bytes()
                )
                file_path, file_name = path, chosen.name
            elif previous is not None:
                file_path, file_name = previous.file_path, previous.file_name
            else:
                file_path, file_name = "", ""
            return save_submission(
                url, key, token, assignment.id, student_id, file_path, file_name, comment
            )

        def on_done(row: dict | None, error: SupabaseError | None) -> None:
            ui.set_enabled(self.submit_btn, True)
            if load_id != self._load_id:
                return
            if error is not None or row is None:
                self.app.set_status(assignment_error_text(error, "submit to this assignment"))
                return
            self.my_submission = Submission.from_row(row)
            self.chosen_file = None
            self._show_chosen_file()
            self._show_own_status()
            self.app.set_status(f"Submitted {assignment.title}")

        ui.set_enabled(self.submit_btn, False)
        self.app.set_status("Submitting...")
        self.app.run_in_background(work, on_done)


def assignment_error_text(error: SupabaseError | None, action: str) -> str:
    """Turn a failed assignment, submission or dropbox request into a message for the user

    `action` finishes "You are not allowed to ...", e.g. "move this assignment"
    """
    if error is None:
        return "Something went wrong. Try again."
    if error.status == 401:
        return "Your session has expired. Log out and sign in again."
    if error.code in ("PGRST205", "42P01") or "Bucket not found" in str(error):
        return (
            "Assignments are not set up yet. "
            "Run supabase/create_assignments_table.sql in Supabase."
        )
    if error.status == 413 or "too large" in str(error).lower():
        return f"That file is too big. The limit is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB."
    if error.code == "42501" or error.status == 403:
        return f"You are not allowed to {action}."
    return str(error)
