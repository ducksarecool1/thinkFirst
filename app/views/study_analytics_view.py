# Assignment results screen

import tkinter as tk

import customtkinter as ctk

from app import config
from app.assignments import format_due
from app.mathtext import plain
from app.services import (
    SupabaseError, delete_study_assignment, fetch_enrollments, fetch_item_progress,
    fetch_students, fetch_study_assignments, fetch_study_items, fetch_study_submissions,
)
from app.study_sets import (
    ASSIGNMENT_STATUSES, AssignmentReport, ItemProgress, StudyAssignment, StudyItem, StudySet,
    StudySubmission, assignment_report,
)
from app.views.base_view import BaseView
from app.views.study_common import study_set_error_text
from app.widgets import ui
from app.widgets.sketch import sketch
from app.widgets.stage_loader import Skeleton

STATUS_COLORS = {
    "complete": config.COLOR_ACCENT, "in_progress": config.COLOR_ACCENT_SOFT,
    "not_started": config.COLOR_TEXT_MUTED, "overdue": config.COLOR_ERROR,
}
NONE_YET = "No assignments yet"


class StudyAnalyticsView(BaseView):
    def build(self) -> None:
        self.study_set: StudySet | None = None
        self.items: list[StudyItem] = []
        self.assignments: list[StudyAssignment] = []
        self.submissions: list[StudySubmission] = []
        self.progress: list[ItemProgress] = []
        self.roster: dict[str, list[str]] = {}
        self.names: dict[str, str] = {}
        self.report: AssignmentReport | None = None
        self._labels: dict[str, StudyAssignment] = {}
        self._load_id = 0
        self._armed: str | None = None

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 8))
        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left", fill="x", expand=True)
        self.title_label = ui.title_label(titles, "Results")
        self.title_label.pack(anchor="w")
        self.subtitle_label = ui.body_label(titles, muted=True)
        self.subtitle_label.pack(anchor="w")
        self.back_btn = ui.secondary_button(header, "Back", self._go_back, width=90)
        self.back_btn.pack(side="right", anchor="n")
        self.delete_btn = ui.secondary_button(header, "Delete assignment", self._on_delete,
                                              width=160)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 10))
        self.picker_var = tk.StringVar(value=NONE_YET)
        self.picker = ui.option_menu(bar, self.picker_var, [NONE_YET],
                                     command=lambda _v: self._show_report())
        self.picker.pack(side="left")
        self.due_label = ui.split_label(bar)
        self.due_label.pack(side="left", padx=14)
        self.message = ui.error_label(self, wraplength=700)

        self.skeleton = Skeleton(self, kind="rows", count=6)
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.tiles = ctk.CTkFrame(self.body, fg_color="transparent")
        self.tiles.pack(fill="x")
        self.tile_values: dict[str, ctk.CTkLabel] = {}
        for key, label in (("complete", "Completed"), ("average", "Average best test"),
                           ("progress", "In progress"), ("overdue", "Overdue")):
            tile = ctk.CTkFrame(self.tiles, fg_color="transparent", corner_radius=18,
                                border_width=0, border_color=config.COLOR_BORDER)
            sketch(tile, width=1.3)
            tile.pack(side="left", padx=(0, 12), ipadx=8)
            value = ctk.CTkLabel(tile, text="–", font=config.FONT_TITLE,
                                 text_color=config.COLOR_ACCENT)
            value.pack(anchor="w", padx=16, pady=(8, 0))
            ctk.CTkLabel(tile, text=label, font=config.FONT_SMALL,
                         text_color=config.COLOR_TEXT_MUTED).pack(anchor="w", padx=16,
                                                                  pady=(0, 10))
            self.tile_values[key] = value

        lower = ctk.CTkFrame(self.body, fg_color="transparent")
        lower.pack(fill="both", expand=True, pady=(12, 0))
        lower.columnconfigure(0, weight=3)
        lower.columnconfigure(1, weight=2)
        lower.rowconfigure(0, weight=1)
        students = self.students_panel = ui.panel(lower)
        students.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))
        ui.heading_label(students, "Students").pack(anchor="w", padx=18, pady=(10, 0))
        self.student_rows = ui.scrollable(students)
        self.student_rows.pack(fill="both", expand=True, padx=(8, 4), pady=(4, 10))
        missed = self.missed_panel = ui.panel(lower)
        missed.grid(row=0, column=1, sticky="nsew")
        ui.heading_label(missed, "Missed most").pack(anchor="w", padx=18, pady=(10, 0))
        self.missed_rows = ui.scrollable(missed)
        self.missed_rows.pack(fill="both", expand=True, padx=(8, 4), pady=(4, 10))

    # Load results

    def open_for(self, study_set: StudySet, items: list[StudyItem] | None = None,
                 assignment_id: str = "") -> None:
        self.study_set = study_set
        self.items = list(items or [])
        self._wanted = assignment_id
        self.title_label.configure(text=f"Results: {study_set.title}")
        self.subtitle_label.configure(text="")
        self._disarm()
        self._load()
        self.app.show_view("StudyAnalyticsView")

    def on_show(self) -> None:
        self.app.set_status("Study results")

    def coach_key(self) -> str:
        return "StudyAnalyticsView" if self.body.winfo_manager() else ""

    def _go_back(self) -> None:
        self._load_id += 1
        self.app.show_view("StudySetView")

    def _load(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        self.body.pack_forget()
        self.message.pack_forget()
        self.skeleton.show()
        session = self.app.session or {}
        if not session.get("access_token") or session.get("offline"):
            self._failed("Log in with a real account to see results.")
            return
        token = session["access_token"]
        study_set = self.study_set
        need_items = not self.items

        def work() -> tuple:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            assignments = fetch_study_assignments(url, key, token, study_set.id)
            submissions = [row for a in assignments
                           for row in fetch_study_submissions(url, key, token, str(a["id"]))]
            items = fetch_study_items(url, key, token, study_set.id) if need_items else None
            return (assignments, submissions, items,
                    fetch_item_progress(url, key, token, set_id=study_set.id),
                    fetch_enrollments(url, key, token), fetch_students(url, key, token))

        self.app.run_in_background(work, lambda r, e: self._on_loaded(load_id, r, e))

    def _failed(self, text: str) -> None:
        self.skeleton.hide()
        self.message.configure(text=text)
        self.message.pack(anchor="w")

    def _on_loaded(self, load_id: int, result, error: SupabaseError | None) -> None:
        if load_id != self._load_id:
            return
        if error is not None or result is None:
            self._failed(study_set_error_text(error, "load the results"))
            return
        rows, submission_rows, item_rows, progress_rows, enrollments, students = result
        self.assignments = [StudyAssignment.from_row(r) for r in rows]
        self.submissions = [StudySubmission.from_row(r) for r in submission_rows]
        if item_rows is not None:
            self.items = [StudyItem.from_row(r) for r in item_rows]
        self.progress = [ItemProgress.from_row(r) for r in progress_rows]
        self.names = {s["id"]: s["username"] for s in students}
        self.roster = {}
        for row in enrollments:
            self.roster.setdefault(str(row["course_id"]), []).append(row["student_id"])
        self.skeleton.hide()
        self.body.pack(fill="both", expand=True)
        labels: dict[str, StudyAssignment] = {}
        for a in self.assignments:
            label = f"{a.title}  |  {a.course_title or 'class'}"
            while label in labels:
                label += " "
            labels[label] = a
        self._labels = labels
        values = list(labels) or [NONE_YET]
        self.picker.configure(values=values)
        wanted = next((label for label, a in labels.items() if a.id == self._wanted), values[0])
        self.picker_var.set(wanted)
        ui.set_enabled(self.picker, bool(labels))
        self._show_report()
        self.app.animator.play_entrance(self.body)
        self.app.refresh_chrome()

    @property
    def assignment(self) -> StudyAssignment | None:
        return self._labels.get(self.picker_var.get())

    def roster_for(self, a: StudyAssignment) -> list[tuple[str, str]]:
        ids = self.roster.get(a.course_id, [])
        if a.student_ids is not None:
            ids = [i for i in ids if i in a.student_ids]
        return [(i, self.names.get(i, "A student")) for i in ids]

    # Draw results

    def _show_report(self) -> None:
        for frame in (self.student_rows, self.missed_rows):
            for child in frame.winfo_children():
                child.destroy()
        a = self.assignment
        self.delete_btn.pack_forget()
        if a is None:
            self.report = None
            self.due_label.configure(text="Assign this set to a class to see results here.")
            for value in self.tile_values.values():
                value.configure(text="–")
            return
        self.delete_btn.pack(side="right", anchor="n", padx=8)
        self.due_label.configure(text=f"Due {format_due(a.due_at)}  |  {a.requirement_text()}")
        report = self.report = assignment_report(a, self.roster_for(a), self.submissions,
                                                 self.items, self.progress)
        count = len(report.students)
        self.subtitle_label.configure(
            text=f"{count} student{'' if count == 1 else 's'} in {a.course_title or 'the class'}")
        self.tile_values["complete"].configure(text=f"{report.completion_rate * 100:.0f}%")
        self.tile_values["average"].configure(
            text=f"{report.average_score:.0f}%" if report.average_score is not None else "–")
        self.tile_values["progress"].configure(text=str(report.count("in_progress")))
        self.tile_values["overdue"].configure(
            text=str(report.count("overdue")),
            text_color=config.COLOR_ERROR if report.count("overdue") else config.COLOR_ACCENT)
        if not report.students:
            ui.body_label(self.student_rows, "No students in this class yet.", muted=True).pack(
                anchor="w", padx=8, pady=6)
        for student in report.students:
            self._student_row(student)
        if not report.missed:
            ui.body_label(self.missed_rows, "No misses yet. They show up as students study.",
                          muted=True, font=config.FONT_SMALL, wraplength=260).pack(
                anchor="w", padx=8, pady=6)
        for item, students, wrong in report.missed:
            row = ctk.CTkFrame(self.missed_rows, fg_color="transparent")
            row.pack(fill="x", pady=3, padx=4)
            ctk.CTkLabel(row, text=plain(item.term), font=(config.FONT_SANS_BOLD, 14, "bold"),
                         anchor="w", justify="left", wraplength=260,
                         text_color=config.COLOR_TEXT).pack(anchor="w")
            ctk.CTkLabel(row, text=f"Missed {wrong} time{'' if wrong == 1 else 's'} by "
                                   f"{students} student{'' if students == 1 else 's'}",
                         font=config.FONT_SMALL, text_color=config.COLOR_ERROR,
                         anchor="w").pack(anchor="w")

    def _student_row(self, student) -> None:
        row = ctk.CTkFrame(self.student_rows, fg_color="transparent", corner_radius=10)
        row.pack(fill="x", pady=2, padx=4)
        ctk.CTkLabel(row, text=student.name, font=config.FONT_BODY, width=150, anchor="w",
                     text_color=config.COLOR_TEXT).pack(side="left")
        ctk.CTkLabel(row, text=ASSIGNMENT_STATUSES[student.status], width=100, anchor="w",
                     font=config.FONT_SMALL,
                     text_color=STATUS_COLORS[student.status]).pack(side="left")
        s = student.submission
        bar = ctk.CTkProgressBar(row, width=120, height=8, fg_color=config.COLOR_SURFACE_ALT,
                                 progress_color=config.COLOR_ACCENT)
        bar.set(s.mastered / s.total if s and s.total else 0)
        bar.pack(side="left", padx=(0, 8))
        detail = []
        if s and s.total:
            detail.append(f"{s.mastered}/{s.total} mastered")
        if s and s.best_score is not None:
            detail.append(f"best test {s.best_score:.0f}%")
        ui.SplitLabel(row, text=ui.SEPARATOR.join(detail) or "nothing yet", font=config.FONT_SMALL,
                     text_color=config.COLOR_TEXT_MUTED, anchor="w").pack(side="left")

    # Delete assignment

    def _disarm(self) -> None:
        if self._armed is not None:
            self.after_cancel(self._armed)
            self._armed = None
        self.delete_btn.configure(text="Delete assignment", text_color=config.COLOR_TEXT)

    def _on_delete(self) -> None:
        a = self.assignment
        if a is None:
            return
        if self._armed is None:
            self.delete_btn.configure(text="Click to confirm", text_color=config.COLOR_ERROR)
            self._armed = self.after(3000, self._disarm)
            return
        self._disarm()
        token = (self.app.session or {}).get("access_token", "")

        def done(_r, error: SupabaseError | None) -> None:
            if error is not None:
                self.message.configure(text=study_set_error_text(error, "delete it"))
                self.message.pack(anchor="w", before=self.body)
                return
            study = self.app.views["StudyView"]
            study.study_assignments = [x for x in study.study_assignments if x.id != a.id]
            self.app.set_status(f"Deleted {a.title}")
            self._load()

        self.app.run_in_background(
            lambda: delete_study_assignment(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                            a.id), done)
