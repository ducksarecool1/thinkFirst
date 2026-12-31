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
    format_grade,
    format_number,
    parse_grade,
    submission_path,
)
from app.courses import Course, Folder
from app.services import (
    SupabaseError,
    download_submission_file,
    fetch_enrolled_student_ids,
    fetch_folders,
    fetch_marks,
    fetch_students,
    fetch_submissions,
    move_assignment,
    save_grade,
    save_mark,
    save_submission,
    upload_submission_file,
)
from app.services.at_once import at_once
from app.activity import average
from app.views.base_view import BaseView
from app.widgets import ui
from app.widgets.sketch import card_face, sketch

NO_FOLDER = "No folder"
# Teacher marks, menu text to stored value
MARKS = {"No mark": "", "Missing": "missing", "Late": "late", "Excused": "excused"}
MARK_TEXT = {"missing": "Marked missing", "late": "Marked late", "excused": "Excused"}
COMMENT_HEIGHT = 80
ICON_SIZE = (40, 40)


class AssignmentView(BaseView):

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
        self.due_label = ui.split_label(titles)
        self.due_label.pack(anchor="w")

        self.back_btn = ui.secondary_button(
            header, "Back", lambda: self.app.show_view(self.back_view), width=90
        )
        self.back_btn.pack(side="right", anchor="n")

        brief = ctk.CTkFrame(self, fg_color="transparent")
        brief.pack(fill="x", pady=(8, 8))
        self.folder_bar = ctk.CTkFrame(brief, fg_color="transparent")
        self.instructions_label = ui.body_label(brief, wraplength=640)
        self.instructions_label.pack(side="left", anchor="n")
        ui.body_label(self.folder_bar, "Folder").pack(side="left", padx=(0, 8))
        self.folder_var = tk.StringVar(value=NO_FOLDER)
        self.folder_menu = ui.option_menu(
            self.folder_bar, self.folder_var, [NO_FOLDER], command=self._on_move
        )
        self.folder_menu.pack(side="left")
        self.folder_choices: dict[str, Folder | None] = {NO_FOLDER: None}

        self.tiles = ctk.CTkFrame(self, fg_color="transparent")
        self.tile_values: dict[str, ctk.CTkLabel] = {}
        self.tile_notes: dict[str, ctk.CTkLabel] = {}
        for (key, note, icon), color in zip((("handed", "Handed In", "clipboard"),
                                             ("to_score", "To Score", "cards"),
                                             ("late", "Late", "timer"),
                                             ("average", "Average", "star")), ui.TILE_COLORS):
            _tile, self.tile_values[key], self.tile_notes[key] = ui.stat_tile(
                self.tiles, icon, note, icon_color=color)
        ui.flow(self.tiles, 145)()
        self._short = False
        ui.on_cramped(self, 520, self._squeeze)

        self.panel = ui.panel(self)
        self.panel.pack(fill="both", expand=True, pady=(4, 0))
        self.panel_heading = ui.heading_label(self.panel)
        self.panel_heading.pack(anchor="w", padx=22, pady=(12, 0))
        self.panel_message = ui.body_label(self.panel, muted=True, wraplength=680)
        self.panel_message.pack(anchor="w", padx=22, pady=(0, 6))
        ui.wrap_to(self.panel_message, self.panel, 48)
        self.pencil = ui.loader(self.panel, "Opening the dropbox", small=True)

        self.dropbox_list = ui.scrollable(self.panel)
        self.download_buttons: dict[str, ctk.CTkButton] = {}
        self.grade_entries: dict[str, ctk.CTkEntry] = {}
        self.grade_buttons: dict[str, ctk.CTkButton] = {}
        self.dropbox_submissions: dict[str, Submission] = {}
        self.dropbox_student_count = 0
        self._saving: set[str] = set()

        self.submit_form = ctk.CTkFrame(self.panel, fg_color="transparent")
        file_row = ctk.CTkFrame(self.submit_form, fg_color="transparent")
        file_row.pack(anchor="w", fill="x", pady=(0, 8))
        self.choose_btn = ui.secondary_button(file_row, "Choose file", self._on_choose_file)
        self.choose_btn.pack(side="left")
        self.file_label = ui.body_label(file_row, muted=True)
        self.file_label.pack(side="left", padx=(12, 0))
        ui.body_label(self.submit_form, "Comment (optional)").pack(anchor="w")
        self.comment_box = ui.textbox(self.submit_form, COMMENT_HEIGHT)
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
        late = "  |  Past due" if assignment.is_past_due() else ""
        self.due_label.configure(
            text=f"{course_title}  |  Due {format_due(assignment.due_at)}{late}"
        )
        self.instructions_label.configure(text=assignment.instructions or "No instructions.")
        self.app.set_status(assignment.title)

        self.dropbox_list.pack_forget()
        self.submit_form.pack_forget()
        self.folder_bar.pack_forget()
        self._show_tiles()
        if self.is_teacher:
            self.folder_bar.pack(side="right", anchor="n", before=self.instructions_label)
            self.panel_heading.configure(text="Hand-ins")
            self.dropbox_list.pack(fill="both", expand=True, padx=(20, 10), pady=(0, 14))
            self._fill_folder_menu()
        else:
            self.panel_heading.configure(text="Your work")
            self.submit_form.pack(fill="x", padx=22, pady=(0, 20))
            self.comment_box.delete("1.0", "end")
            self._show_chosen_file()
        self._load()

    # Short windows keep the list
    def _squeeze(self, short: bool) -> None:
        self._short = short
        self._show_tiles()

    def _show_tiles(self) -> None:
        if self.is_teacher and not self._short:
            self.tiles.pack(fill="x", before=self.panel)
        else:
            self.tiles.pack_forget()

    def _load(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        for child in self.dropbox_list.winfo_children():
            child.destroy()
        self.download_buttons = {}
        self.grade_entries = {}
        self.marks: dict[str, str] = {}
        self.marks_ready = False
        self.mark_menus: dict[str, ctk.CTkOptionMenu] = {}
        self.mark_labels: dict[str, ui.SplitLabel] = {}
        self.my_mark = ""
        self.grade_buttons = {}
        self.dropbox_submissions = {}
        self._saving = set()
        for key, value in self.tile_values.items():
            value.configure(text="–", text_color=config.COLOR_TEXT)
        self.tile_notes["average"].configure(text="Average")
        self.pencil.hide()
        if not self.app.session or self.app.session.get("offline") or self.assignment is None:
            self.panel_message.configure(text="Log in with a real account to see submissions.")
            return
        self.panel_message.configure(text="")
        self.pencil.show(after=self.panel_message, anchor="w", padx=16, pady=(0, 6))
        token = self.app.session["access_token"]
        assignment = self.assignment
        course = self.course

        if self.is_teacher:
            def work() -> tuple:
                url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
                # Stand-in course, no folders
                bare = course is not None and not course.folders
                return tuple(at_once(
                    lambda: fetch_submissions(url, key, token, assignment.id),
                    lambda: fetch_students(url, key, token),
                    lambda: fetch_enrolled_student_ids(url, key, token, assignment.course_id),
                    lambda: (fetch_folders(url, key, token, assignment.course_id) if bare
                             else None),
                    lambda: _marks_or_none(url, key, token, assignment.id)))

            self.app.run_in_background(
                work, lambda result, error: self._on_dropbox_loaded(load_id, result, error)
            )
        else:
            def own() -> tuple:
                url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
                rows, marks = at_once(
                    lambda: fetch_submissions(url, key, token, assignment.id),
                    lambda: _marks_or_none(url, key, token, assignment.id))
                return rows, marks

            self.app.run_in_background(
                own, lambda result, error: self._on_own_loaded(load_id, result, error),
            )

    def _on_dropbox_loaded(self, load_id: int, result, error: SupabaseError | None) -> None:
        if load_id != self._load_id:
            return
        self.pencil.hide()
        if error is not None or result is None:
            self.panel_message.configure(text=assignment_error_text(error, "see this dropbox"))
            return
        rows, students, enrolled, folders, marks = result
        # None means marks aren't set up
        self.marks_ready = marks is not None
        self.marks = dict(marks or {})
        if folders is not None and self.course is not None:
            self.course.load_folders(folders)
            self._fill_folder_menu()

        names = {s["id"]: s["username"] for s in students}
        submissions = {s.student_id: s for s in map(Submission.from_row, rows)}
        # Include unenrolled submitters
        student_ids = sorted(set(enrolled) | set(submissions), key=lambda i: names.get(i, i).lower())
        self.dropbox_submissions = dict(submissions)
        self.dropbox_student_count = len(student_ids)
        self._show_dropbox_summary()
        waiting = [i for i in student_ids if i in submissions and submissions[i].grade is None]
        scored = [i for i in student_ids if i in submissions and i not in waiting]
        absent = [i for i in student_ids if i not in submissions]
        for title, ids in (("To Score", waiting), ("Scored", scored), ("Not Handed In", absent)):
            if not ids:
                continue
            ctk.CTkLabel(self.dropbox_list, text=title, font=config.FONT_CARD_TITLE,
                         text_color=config.COLOR_TEXT).pack(anchor="w", pady=(2, 4))
            for student_id in ids:
                self._add_dropbox_row(names.get(student_id, "Unknown student"), student_id,
                                      submissions.get(student_id))

    def _show_dropbox_summary(self) -> None:
        assert self.assignment is not None
        if not self.dropbox_student_count:
            self.panel_message.configure(text="No students in this course yet.")
            return
        submissions = list(self.dropbox_submissions.values())
        self.panel_message.configure(
            text="Press Enter to save a score and move to the next student." if submissions
            else "Nothing handed in yet.")
        waiting = sum(1 for s in submissions if s.grade is None)
        late = sum(1 for s in submissions if s.is_late(self.assignment))
        self.tile_values["handed"].configure(
            text=f"{len(submissions)}/{self.dropbox_student_count}")
        ui.show_stat(self.tile_values["to_score"], str(waiting),
                     text_color=config.COLOR_ACCENT if waiting else config.COLOR_TEXT_MUTED)
        ui.show_stat(self.tile_values["late"], str(late),
                     text_color=config.COLOR_ERROR if late else config.COLOR_TEXT_MUTED)
        percents = [p for s in submissions if (p := s.percent(self.assignment)) is not None]
        mean = average(percents)
        self.tile_values["average"].configure(text=f"{mean:.1f}%" if percents else "–")
        self.tile_notes["average"].configure(
            text=f"Average, {min(percents):.0f}% to {max(percents):.0f}%" if len(percents) > 1
            else "Average")

    def _add_dropbox_row(
        self, name: str, student_id: str, submission: Submission | None
    ) -> None:
        assert self.assignment is not None
        row = ctk.CTkFrame(self.dropbox_list, fg_color=config.COLOR_BLUE_DEEP, corner_radius=16,
                           border_width=0, border_color=config.COLOR_BORDER)
        card_face(row)
        sketch(row, width=1.2)
        row.pack(fill="x", padx=(0, 12), pady=(0, 8))
        ui.Avatar(row, name, size=36).pack(side="left", anchor="n", padx=(16, 12), pady=(12, 16))
        # Order matters, score keeps its room
        if submission is not None:
            self._add_grade_controls(row, name, student_id, submission)
        words = ctk.CTkFrame(row, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True, padx=(0, 16), pady=(8, 12))
        ui.body_label(words, name, anchor="w", height=22).pack(anchor="w")
        if submission is None:
            if self.marks_ready:
                self._add_mark_menu(row, student_id, self.marks.get(student_id, ""))
            status, color = self._absent_status(student_id)
        else:
            late = submission.is_late(self.assignment)
            status = (f"{submission.status(self.assignment)}{ui.SEPARATOR}"
                      f"{format_due(submission.submitted_at)}")
            color = config.COLOR_ERROR if late else config.COLOR_ACCENT_SOFT
        label = ui.SplitLabel(words, text=status, font=config.FONT_SMALL, text_color=color,
                              height=18)
        label.pack(anchor="w")
        if submission is None:
            self.mark_labels[student_id] = label
            return
        if submission.comment:
            comment = ui.body_label(words, f"“{submission.comment}”", muted=True, anchor="w",
                                    wraplength=420)
            comment.pack(anchor="w", pady=(4, 0))
            ui.wrap_to(comment, words, 8)
        if submission.file_path:
            button = ui.secondary_button(
                words, f"Download {ui.clip(submission.file_name, 36)}",
                lambda: self._on_download(submission, name), height=36)
            button.pack(anchor="w", pady=(6, 0))
            self.download_buttons[student_id] = button

    # Teacher mark beats the due date
    def _absent_status(self, student_id: str) -> tuple[str, str]:
        assert self.assignment is not None
        mark = self.marks.get(student_id, "")
        missing = mark in ("missing", "late") or (not mark and self.assignment.is_past_due())
        status = MARK_TEXT.get(mark) or ("Missing" if missing else "Not handed in yet")
        return status, config.COLOR_ERROR if missing else config.COLOR_TEXT_MUTED

    def _add_mark_menu(self, row, student_id: str, mark: str) -> None:
        label = next(k for k, v in MARKS.items() if v == mark)
        variable = tk.StringVar(value=label)
        menu = ui.option_menu(row, variable, list(MARKS),
                              command=lambda choice: self._on_mark(student_id, choice))
        menu.configure(width=120)
        menu.pack(side="right", anchor="n", padx=(10, 16), pady=(12, 13))
        self.mark_menus[student_id] = menu

    def _on_mark(self, student_id: str, choice: str) -> None:
        assignment = self.assignment
        if assignment is None or not self.app.session:
            return
        mark = MARKS[choice]
        before = self.marks.get(student_id, "")
        if mark == before:
            return
        token = self.app.session["access_token"]
        load_id = self._load_id
        self.app.set_status("Saving mark...")

        def on_done(_result, error: SupabaseError | None) -> None:
            if load_id != self._load_id:
                return
            if error is not None:
                self.app.set_status(assignment_error_text(error, "save that mark"))
                menu = self.mark_menus.get(student_id)
                if menu is not None:
                    menu.set(next(k for k, v in MARKS.items() if v == before))
                return
            if mark:
                self.marks[student_id] = mark
            else:
                self.marks.pop(student_id, None)
            self.app.set_status(MARK_TEXT.get(mark, "Mark cleared"))
            label = self.mark_labels.get(student_id)
            if label is not None:
                text, color = self._absent_status(student_id)
                label.configure(text=text, text_color=color)

        self.app.run_in_background(
            lambda: save_mark(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                              assignment.id, student_id, mark),
            on_done,
        )

    def _add_grade_controls(
        self, row, name: str, student_id: str, submission: Submission
    ) -> None:
        assert self.assignment is not None
        box = ctk.CTkFrame(row, fg_color="transparent")
        box.pack(side="right", anchor="n", padx=(10, 16), pady=(9, 13))
        variable = tk.StringVar(value=_grade_text(submission))
        field = ui.entry(box, variable, width=68, justify="center")
        field.pack(side="left")
        ui.body_label(box, f"/ {format_number(self.assignment.points)}", muted=True).pack(
            side="left", padx=(6, 10))
        button = ui.secondary_button(
            box, "Save", lambda: self._on_grade(student_id, name), width=84, height=38)
        button.pack(side="left")
        field.bind("<Return>", lambda _e: self._grade_and_next(student_id, name))
        field.variable = variable
        self.grade_entries[student_id] = field
        self.grade_buttons[student_id] = button
        variable.trace_add("write", lambda *_: self._sync_save(student_id))
        self._sync_save(student_id)

    # Save only when changed
    def _sync_save(self, student_id: str) -> None:
        field, button = self.grade_entries.get(student_id), self.grade_buttons.get(student_id)
        if field is None or button is None or student_id in self._saving:
            return
        saved = _grade_text(self.dropbox_submissions[student_id])
        changed = field.variable.get().strip() != saved
        button.configure(text="Saved" if saved and not changed else "Save")
        ui.set_enabled(button, changed)

    def _grade_and_next(self, student_id: str, name: str) -> None:
        self._on_grade(student_id, name)
        if ui.is_invalid(self.grade_entries[student_id]):
            return
        order = list(self.grade_entries)
        after = order[order.index(student_id) + 1:]
        if after:
            field = self.grade_entries[after[0]]
            field.focus_set()
            field.select_range(0, "end")
            self._scroll_to(field.master.master)

    def _scroll_to(self, row) -> None:
        canvas, height = self.dropbox_list._parent_canvas, self.dropbox_list.winfo_height()
        top, bottom = row.winfo_y(), row.winfo_y() + row.winfo_height()
        first = canvas.canvasy(0)
        if top < first or bottom > first + canvas.winfo_height():
            canvas.yview_moveto(max(0, bottom - canvas.winfo_height()) / max(1, height))

    def _on_grade(self, student_id: str, name: str) -> None:
        assignment = self.assignment
        field = self.grade_entries.get(student_id)
        button = self.grade_buttons.get(student_id)
        if assignment is None or field is None or button is None or ui.is_disabled(button):
            return
        text = field.variable.get().strip()
        grade = None
        if text:
            grade = parse_grade(text, assignment.points)
            if grade is None:
                ui.mark_invalid(field)
                self.app.set_status(
                    f"Enter a grade from 0 to {format_number(assignment.points)}"
                )
                return
        if not self.app.session or self.app.session.get("offline"):
            self.app.set_status("Log in again to save grades")
            return
        token = self.app.session["access_token"]
        load_id = self._load_id
        self._saving.add(student_id)
        ui.set_enabled(button, False)

        def on_done(row: dict | None, error: SupabaseError | None) -> None:
            # Skip stale buttons
            if load_id != self._load_id or not button.winfo_exists():
                return
            self._saving.discard(student_id)
            if error is not None or row is None:
                self._sync_save(student_id)
                self.app.set_status(assignment_error_text(error, "grade this work"))
                return
            saved = Submission.from_row(row)
            self.dropbox_submissions[student_id] = saved
            # Keep anything typed since
            if field.variable.get().strip() == text:
                field.variable.set(_grade_text(saved))
            self._sync_save(student_id)
            self._show_dropbox_summary()
            if saved.grade is None:
                self.app.set_status(f"Cleared {name}'s grade")
            else:
                self.app.set_status(
                    f"Graded {name}: {format_grade(saved.grade, assignment.points)}"
                )

        self.app.run_in_background(
            lambda: save_grade(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                assignment.id, student_id, grade,
            ),
            on_done,
        )

    def _on_own_loaded(
        self, load_id: int, result: tuple | None, error: SupabaseError | None
    ) -> None:
        if load_id != self._load_id:
            return
        self.pencil.hide()
        if error is not None or result is None:
            self.panel_message.configure(text=assignment_error_text(error, "see your submission"))
            return
        rows, marks = result
        self.my_mark = next(iter((marks or {}).values()), "")
        self.my_submission = Submission.from_row(rows[0]) if rows else None
        self._show_own_status()
        if self.my_submission and self.my_submission.comment:
            self.comment_box.delete("1.0", "end")
            self.comment_box.insert("1.0", self.my_submission.comment)

    def _show_own_status(self) -> None:
        assert self.assignment is not None
        mine = self.my_submission
        mark = getattr(self, "my_mark", "")
        if mine is None:
            text = "Not submitted yet."
            if mark == "excused":
                text = "Your teacher excused you from this one."
            elif mark:
                text += f" Your teacher {MARK_TEXT[mark].lower()}. You can still hand it in."
            elif self.assignment.is_past_due():
                text += " It's past due, but you can still hand it in late."
            self.submit_btn.configure(text="Submit")
        else:
            text = f"Submitted {format_due(mine.submitted_at)}"
            text += " (late)" if mine.is_late(self.assignment) else " (on time)"
            if mine.file_name:
                text += f" with {mine.file_name}"
            if mine.grade is not None:
                text += f". Grade: {format_grade(mine.grade, self.assignment.points)}"
            else:
                text += ". Not graded yet."
            self.submit_btn.configure(text="Resubmit")
        self.panel_message.configure(text=text)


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
            where = label if folder else "Classwork"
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


    def _on_choose_file(self) -> None:
        chosen = filedialog.askopenfilename(parent=self, title="Choose the file to hand in")
        if not chosen:
            return
        path = Path(chosen)
        try:
            size = path.stat().st_size
        except OSError:
            self.app.set_status("Couldn't open that file")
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
                # Warning, keep old file on resubmit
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


def _grade_text(submission: Submission) -> str:
    return format_number(submission.grade) if submission.grade is not None else ""


# None until marks are set up
def _marks_or_none(url: str, key: str, token: str, assignment_id: str) -> dict[str, str] | None:
    try:
        return fetch_marks(url, key, token, assignment_id)
    except SupabaseError:
        return None


def assignment_error_text(error: SupabaseError | None, action: str) -> str:
    if error is None:
        return "Something went wrong. Try again."
    if error.status == 401:
        return "Your session has expired. Log out and sign in again."
    # Storage errors by text
    if error.code in ("PGRST205", "42P01") or "Bucket not found" in str(error):
        return (
            "Assignments aren't set up yet. Run supabase/create_assignments_table.sql in "
            "Supabase."
        )
    if error.status == 413 or "too large" in str(error).lower():
        return f"That file is too big. The limit is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB."
    if error.code == "42501" or error.status == 403:
        return f"You can't {action}."
    return str(error)
