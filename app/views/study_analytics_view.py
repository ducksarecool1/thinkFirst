import tkinter as tk
from functools import partial

import customtkinter as ctk

from app import config
from app.assignments import format_due
from app.mathtext import plain
from app.services import (
    SupabaseError, delete_study_assignment, fetch_enrollments, fetch_item_progress,
    fetch_students, fetch_study_assignments, fetch_study_items, fetch_study_submissions,
)
from app.services.at_once import at_once
from app.study_sets import (
    ASSIGNMENT_STATUSES, AssignmentReport, ItemProgress, StudyAssignment, StudyItem, StudySet,
    StudySubmission, assignment_report,
)
from app.views.base_view import BaseView
from app.views.study_common import study_set_error_text
from app.widgets import ui
from app.widgets.sketch import SketchBar, card_face, sketch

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
        self.subtitle_label = ui.split_label(titles)
        self.subtitle_label.pack(anchor="w")
        self.back_btn = ui.secondary_button(header, "Back", self._go_back, width=90)
        self.back_btn.pack(side="right", anchor="n")
        self.delete_btn = ui.secondary_button(header, "Delete assignment", self._on_delete,
                                              width=160)

        bar = self.bar = ctk.CTkFrame(self, fg_color="transparent")
        self.picker_var = tk.StringVar(value=NONE_YET)
        self.picker = ui.option_menu(bar, self.picker_var, [NONE_YET],
                                     command=lambda _v: self._show_report())
        self.picker.pack(side="left")
        self.due_label = ui.split_label(bar)
        self.due_label.pack(side="left", padx=14)
        self.message = ui.error_label(self, wraplength=700)

        self.pencil = ui.loader(self, "Counting up the results")
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.tiles = ctk.CTkFrame(self.body, fg_color="transparent")
        self.tiles.pack(fill="x")
        self.tile_values: dict[str, ctk.CTkLabel] = {}
        for (key, label, icon), color in zip((("complete", "Completed", "check"),
                                              ("average", "Average Best Test", "star"),
                                              ("progress", "In Progress", "timer"),
                                              ("overdue", "Overdue", "calendar")),
                                             ui.TILE_COLORS):
            _tile, value, _note = ui.stat_tile(self.tiles, icon, label, icon_color=color)
            self.tile_values[key] = value

        ui.flow(self.tiles, 145)()
        self.empty = ui.EmptyState(self, config.ASSIGNMENT_ICON_FILE, "Assign this set",
                                   self._assign)

        lower = ctk.CTkFrame(self.body, fg_color="transparent")
        lower.pack(fill="both", expand=True, pady=(12, 0))
        lower.columnconfigure(0, weight=3)
        lower.columnconfigure(1, weight=2)
        lower.rowconfigure(0, weight=1)
        students = self.students_panel = ui.panel(lower)
        students.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))
        ui.heading_label(students, "Students").pack(anchor="w", padx=18, pady=(10, 0))
        self.student_rows = ui.scrollable(students)
        self.student_rows.pack(fill="both", expand=True, padx=8, pady=(4, 12))
        missed = self.missed_panel = ui.panel(lower)
        missed.grid(row=0, column=1, sticky="nsew")
        ui.heading_label(missed, "Missed Most").pack(anchor="w", padx=18, pady=(10, 0))
        self.missed_rows = ui.scrollable(missed)
        self.missed_rows.pack(fill="both", expand=True, padx=8, pady=(4, 12))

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
        self.bar.pack_forget()
        self.body.pack_forget()
        self.empty.pack_forget()
        self.message.pack_forget()
        self.pencil.show(expand=True, pady=(0, 60))
        session = self.app.session or {}
        if not session.get("access_token") or session.get("offline"):
            self._failed("Log in with a real account to see results.")
            return
        token = session["access_token"]
        study_set = self.study_set
        need_items = not self.items

        def work() -> tuple:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY

            def handed_in() -> tuple:
                assignments = fetch_study_assignments(url, key, token, study_set.id)
                found = at_once(*(partial(fetch_study_submissions, url, key, token, str(a["id"]))
                                  for a in assignments)) if assignments else []
                return assignments, [row for rows in found for row in rows]

            handed, *rest = at_once(
                handed_in,
                lambda: fetch_study_items(url, key, token, study_set.id) if need_items else None,
                lambda: fetch_item_progress(url, key, token, set_id=study_set.id),
                lambda: fetch_enrollments(url, key, token),
                lambda: fetch_students(url, key, token))
            return *handed, *rest

        self.app.run_in_background(work, lambda r, e: self.pencil.after_lap(
            lambda: self._on_loaded(load_id, r, e)))

    def _failed(self, text: str) -> None:
        self.pencil.hide()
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
        self.pencil.hide()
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
        self.app.refresh_chrome()

    def _assign(self) -> None:
        self.app.views["StudyAssignView"].open_for(self.study_set)

    @property
    def assignment(self) -> StudyAssignment | None:
        return self._labels.get(self.picker_var.get())

    def roster_for(self, a: StudyAssignment) -> list[tuple[str, str]]:
        ids = self.roster.get(a.course_id, [])
        if a.student_ids is not None:
            ids = [i for i in ids if i in a.student_ids]
        return [(i, self.names.get(i, "A student")) for i in ids]

    def _show_report(self) -> None:
        for frame in (self.student_rows, self.missed_rows):
            for child in frame.winfo_children():
                child.destroy()
        a = self.assignment
        self.delete_btn.pack_forget()
        if a is None:
            self.report = None
            self.due_label.configure(text="")
            self.subtitle_label.configure(text="")
            self.bar.pack_forget()
            self.body.pack_forget()
            self.empty.set_text("Assign this set to a class to see results here.")
            self.empty.pack(expand=True, pady=(0, 48))
            return
        self.empty.pack_forget()
        self.body.pack(fill="both", expand=True)
        self.bar.pack(fill="x", pady=(0, 10), before=self.body)
        self.delete_btn.pack(side="right", anchor="n", padx=8)
        self.due_label.configure(text=f"Due {format_due(a.due_at)}")
        report = self.report = assignment_report(a, self.roster_for(a), self.submissions,
                                                 self.items, self.progress)
        count = len(report.students)
        self.subtitle_label.configure(
            text=f"{count} student{'' if count == 1 else 's'} in {a.course_title or 'the class'}"
                 f"  |  {a.requirement_text()}")
        ui.show_stat(self.tile_values["complete"], f"{report.completion_rate * 100:.0f}%")
        self.tile_values["average"].configure(
            text=f"{report.average_score:.0f}%" if report.average_score is not None else "–")
        ui.show_stat(self.tile_values["progress"], str(report.count("in_progress")))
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
            row = self._card(self.missed_rows)
            ctk.CTkLabel(row, text=plain(item.term), font=(config.FONT_SANS_BOLD, 14, "bold"),
                         anchor="w", justify="left", wraplength=230, height=20,
                         text_color=config.COLOR_TEXT).pack(anchor="w", padx=16, pady=(8, 0))
            ctk.CTkLabel(row, text=f"Missed {wrong} time{'' if wrong == 1 else 's'} by "
                                   f"{students} student{'' if students == 1 else 's'}",
                         font=config.FONT_SMALL, text_color=config.COLOR_ERROR, height=16,
                         anchor="w").pack(anchor="w", padx=16, pady=(0, 12))

    def _card(self, master) -> ctk.CTkFrame:
        card = ctk.CTkFrame(master, fg_color=config.COLOR_BLUE_DEEP, corner_radius=16,
                            border_width=0, border_color=config.COLOR_BORDER)
        card_face(card)
        sketch(card, width=1.2)
        card.pack(fill="x", padx=(6, 10), pady=(0, 8))
        return card

    def _student_row(self, student) -> None:
        row = self._card(self.student_rows)
        ui.Avatar(row, student.name, size=32).pack(side="left", padx=(16, 12), pady=(10, 14))
        words = ctk.CTkFrame(row, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True, padx=(0, 16), pady=(6, 10))
        ui.body_label(words, student.name, anchor="w", height=20).pack(anchor="w")
        ctk.CTkLabel(words, text=ASSIGNMENT_STATUSES[student.status], font=config.FONT_SMALL,
                     anchor="w", height=16,
                     text_color=STATUS_COLORS[student.status]).pack(anchor="w")
        s = student.submission
        detail = []
        if s and s.total:
            detail.append(f"{s.mastered}/{s.total} mastered")
        if s and s.best_score is not None:
            detail.append(f"best test {s.best_score:.0f}%")
        if not detail:
            return
        side = ctk.CTkFrame(row, fg_color="transparent")
        side.pack(side="right", padx=(10, 18), pady=(6, 10))
        ui.SplitLabel(side, text=ui.SEPARATOR.join(detail), font=config.FONT_SMALL,
                      text_color=config.COLOR_TEXT_MUTED, height=16).pack(anchor="e")
        bar = SketchBar(side, width=190, height=8, fg_color=config.COLOR_SURFACE_ALT)
        bar.set(s.mastered / s.total if s.total else 0)
        bar.pack(anchor="e", pady=(4, 0))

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
