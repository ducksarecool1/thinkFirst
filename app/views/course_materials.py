import customtkinter as ctk

from app import config
from app.assignments import format_due
from app.services import (
    SupabaseError, fetch_study_assignments, fetch_study_sets, fetch_study_submissions,
)
from app.services.at_once import at_once
from app.study_sets import StudyAssignment, StudySet, StudySubmission, now_utc
from app.views.study_common import engine_ready, share_set, study_set_error_text
from app.widgets import ui
from app.widgets.sketch import SketchIcon, card_face, sketch


# Course page tab, study sets for the class
class CourseMaterials:

    def _build_materials(self, page) -> None:
        self.course_sets: list[StudySet] = []
        self.spare_sets: list[StudySet] = []  # Teacher's, not in this course
        self.set_work: list[StudyAssignment] = []
        self.set_submissions: list[StudySubmission] = []  # Student's own
        self._materials_of = ""  # Course the lists belong to
        self._materials_id = 0
        self.materials_panel = ui.panel(page)
        self.materials_panel.pack(fill="both", expand=True)
        bar = self.materials_bar = ctk.CTkFrame(self.materials_panel, fg_color="transparent")
        bar.pack(fill="x", padx=20, pady=(16, 10))
        self.materials_heading = ui.split_label(bar, "Materials", muted=False,
                                                font=config.FONT_CARD_TITLE)
        self.materials_heading.pack(side="left")
        self.new_material_btn = ui.primary_button(bar, "New set", self._new_material, width=110)
        self.add_material_btn = ui.secondary_button(bar, "Add one of your sets",
                                                    self._material_menu, width=180)
        self.materials_note = ui.error_label(self.materials_panel, wraplength=620)
        self.material_list = ui.scrollable(self.materials_panel)
        self.material_list.pack(fill="both", expand=True, padx=(20, 10), pady=(0, 14))
        self.material_rows: dict[str, ctk.CTkFrame] = {}

    def _load_materials(self) -> None:
        self._materials_id += 1
        load_id = self._materials_id
        course_id = self.course.id
        if self._materials_of != course_id:
            self.course_sets, self.spare_sets, self.set_work = [], [], []
            self.set_submissions = []
        if not course_id or not engine_ready(self.app):
            self._materials_of = course_id
            self._refresh_materials("Log in with a real account to see this course's study sets.")
            return
        if self._materials_of != course_id:
            self._refresh_materials(loading=True)
        token = self.app.session["access_token"]
        user_id = str(self.app.session.get("user", {}).get("id", ""))

        def done(result, error: SupabaseError | None) -> None:
            if load_id != self._materials_id:
                return
            if error is not None or result is None:
                self._materials_of = ""
                self._refresh_materials(study_set_error_text(error, "load the study sets"))
                return
            sets = [StudySet.from_row(r) for r in result[0]]
            work = [StudyAssignment.from_row(r) for r in result[1]]
            self.set_work = [a for a in work if a.course_id == course_id
                             and (self.can_edit or a.is_for(user_id))]
            self.set_submissions = [StudySubmission.from_row(r) for r in result[2]
                                    if str(r["student_id"]) == user_id]
            given = {a.set_id for a in self.set_work}
            self.course_sets = [s for s in sets if course_id in s.course_ids or s.id in given]
            self.spare_sets = [s for s in sets if s.owned_by(user_id)
                               and course_id not in s.course_ids]
            self._materials_of = course_id
            self._refresh_materials()

        url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
        student = not self.can_edit
        self.app.run_in_background(
            lambda: at_once(lambda: fetch_study_sets(url, key, token),
                            lambda: fetch_study_assignments(url, key, token),
                            lambda: fetch_study_submissions(url, key, token) if student else []),
            done)

    # Assigned sets still to do
    def open_set_work(self) -> list[StudyAssignment]:
        done = set()
        if not self.can_edit:
            # Study hears first
            study = self.app.views.get("StudyView")
            done = {s.assignment_id
                    for s in (*self.set_submissions, *(study.study_submissions if study else ()))
                    if s.status == "complete"}
        return [a for a in self.set_work if a.course_id == self.course.id
                and a.due_at > now_utc() and a.id not in done]

    def refresh_due(self) -> None:
        self._refresh_upcoming()
        self._refresh_stats()

    def open_set_assignment(self, work: StudyAssignment) -> None:
        study_set = next((s for s in self.course_sets if s.id == work.set_id), None)
        if study_set is not None:
            self.open_material(study_set)

    def _refresh_materials(self, problem: str = "", loading: bool = False) -> None:
        self.refresh_due()
        for child in self.material_list.winfo_children():
            child.destroy()
        self.material_rows = {}
        for button in (self.new_material_btn, self.add_material_btn):
            button.pack_forget()
        if self.can_edit and self.course.id:
            self.new_material_btn.pack(side="right")
            if self.spare_sets:
                self.add_material_btn.pack(side="right", padx=(0, 8))
        self.materials_note.configure(text=problem)
        self.materials_note.pack_forget()
        if problem:
            self.materials_note.pack(anchor="w", padx=20, pady=(0, 8),
                                     before=self.material_list._parent_frame)
        count = len(self.course_sets)
        self.materials_heading.configure(text=f"Materials | {count}" if count else "Materials")
        if loading:
            ui.loader(self.material_list, "Loading materials", small=True).show(anchor="w")
            return
        if not count and not problem:
            empty = ui.EmptyState(self.material_list, config.GRAD_CAP_FILE)
            empty.set_text("No study sets here yet. Make one, or add one you already have, and "
                           "the whole class can study it." if self.can_edit else
                           "No study sets here yet. Sets your teacher adds to this course show "
                           "up here.")
            empty.pack(pady=(40, 0))
        for study_set in self.course_sets:
            self.material_rows[study_set.id] = self._material_row(study_set)

    def _material_row(self, study_set: StudySet) -> ctk.CTkFrame:
        row = ctk.CTkFrame(self.material_list, fg_color=config.COLOR_BLUE_DEEP, corner_radius=16,
                           border_width=0, border_color=config.COLOR_BORDER, cursor="hand2")
        card_face(row)
        sketch(row, width=1.3, hover=True, hover_color=config.COLOR_PURPLE)
        row.pack(fill="x", padx=(0, 14), pady=(0, 8))
        mark = SketchIcon(row, "cards", size=28, color=config.COLOR_ACCENT, width=2.2)
        mark.pack(side="left", padx=(16, 12), pady=(10, 14))
        work = [a for a in self.set_work if a.set_id == study_set.id]
        shared = self.course.id in study_set.course_ids
        if self.can_edit:
            row.assign_btn = ui.link_button(row, "Assign again" if work else "Assign",
                                            lambda: self._assign_material(study_set))
            if shared:
                row.remove_btn = ui.link_button(
                    row, "Remove", lambda: self._place_material(study_set, False))
                row.remove_btn.pack(side="right", padx=(0, 14), pady=(0, 4))
            row.assign_btn.pack(side="right", padx=(0, 4 if shared else 14), pady=(0, 4))
        texts = ctk.CTkFrame(row, fg_color="transparent")
        texts.pack(side="left", fill="x", expand=True, pady=(8, 12))
        title = ui.body_label(texts, ui.clip(study_set.title, 60), anchor="w", height=22)
        title.pack(anchor="w")
        parts = [f"{study_set.item_count} terms"]
        if work:
            parts.append(f"Assigned, due {format_due(max(a.due_at for a in work))}")
        meta = ui.SplitLabel(texts, text=ui.SEPARATOR.join(parts), font=config.FONT_SMALL,
                             text_color=config.COLOR_TEXT_MUTED, height=16)
        meta.pack(anchor="w")
        for widget in (row, mark, texts, title, meta):
            widget.bind("<Button-1>", lambda _e: self.open_material(study_set), add="+")
        return row

    # Set pages read role and courses from Study
    def _prime_study(self) -> None:
        courses = self.app.views[self.app.home_dashboard].courses
        if not any(c.id == self.course.id for c in courses):
            courses = [self.course]
        self.app.views["StudyView"].prime(self.can_edit, courses)

    def open_material(self, study_set: StudySet) -> None:
        self._prime_study()
        work = [a for a in self.set_work if a.set_id == study_set.id]
        mode = ""
        if work and not self.can_edit:
            self.app.views["StudyView"].adopt_work(self.set_work, self.set_submissions)
            mode = "learn" if "learn" in work[0].modes else work[0].modes[0]
        self.app.views["StudySetView"].open_for(study_set, back_view="CourseView", mode=mode)

    def _new_material(self) -> None:
        self._prime_study()
        self.app.views["CreateStudySetView"].open_for(back_view="CourseView", course=self.course)

    def _assign_material(self, study_set: StudySet) -> None:
        self._prime_study()
        self.app.views["StudyAssignView"].open_for(study_set, back_view="CourseView",
                                                   course_id=self.course.id)

    def _material_menu(self) -> None:
        menu = ui.popup_menu(self.add_material_btn)
        for study_set in self.spare_sets:
            menu.add_command(label=study_set.title,
                             command=lambda s=study_set: self._place_material(s, True))
        ui.pop_under(menu, self.add_material_btn)

    def _place_material(self, study_set: StudySet, shared: bool) -> None:
        course = self.course

        def done(error: SupabaseError | None) -> None:
            if course is not self.course:
                return
            if error is not None:
                self._refresh_materials(study_set_error_text(error, "change this course's sets"))
                return
            self.app.set_status(f"Added {study_set.title} to {course.title}" if shared
                                else f"Took {study_set.title} out of {course.title}")
            self._load_materials()

        share_set(self.app, study_set, course.id, shared, done)
