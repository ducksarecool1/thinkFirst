from copy import deepcopy

import customtkinter as ctk

from app import config
from app.mathtext import plain
from app.services import (
    SupabaseError, delete_class_plan, fetch_class_plan_progress, share_class_plan,
)
from app.study import MODES, StudyPlan
from app.views.base_view import BaseView
from app.views.study_plan_view import study_error_text
from app.widgets import ui
from app.widgets.sketch import SketchBar, card_face, sketch

DELETE_ARM_MS = 3000


def class_plan_error_text(error: SupabaseError | None, action: str) -> str:
    if error is not None and error.code in ("PGRST202", "PGRST205", "42P01"):
        return ("Class plans need their table first. Run supabase/create_class_plans.sql "
                "in the Supabase SQL editor.")
    return study_error_text(error, action)


# One class plan, for its teacher
class ClassPlanView(BaseView):
    def build(self) -> None:
        self.plan: StudyPlan | None = None
        self.course_name = ""
        self.back_view = "CourseView"
        self._load_id = 0
        self._armed: str | None = None
        self._busy = False

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 8))
        self.back_btn = ui.secondary_button(header, "Back", self._go_back, width=90)
        self.back_btn.pack(side="right", anchor="n")
        self.share_btn = ui.primary_button(header, "Share with class", self._on_share, width=150)
        self.preview_btn = ui.secondary_button(header, "Preview", self._on_preview, width=100)
        self.preview_btn.pack(side="right", anchor="n", padx=8)
        self.delete_btn = ui.secondary_button(header, "Delete", self._on_delete, width=100)
        self.delete_btn.pack(side="right", anchor="n")
        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left", fill="x", expand=True)
        self.title_label = ui.title_label(titles, "Class study plan")
        self.title_label.pack(anchor="w")
        self.subtitle_label = ui.split_label(titles)
        self.subtitle_label.pack(anchor="w")
        self.message = ui.error_label(self, wraplength=700)

        body = self.body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.columnconfigure((0, 1), weight=1, uniform="half")
        body.rowconfigure(0, weight=1)
        students = self.students_panel = ui.panel(body)
        students.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))
        self.students_heading = ui.heading_label(students, "Students")
        self.students_heading.pack(anchor="w", padx=18, pady=(10, 0))
        self.student_rows = ui.scrollable(students)
        self.student_rows.pack(fill="both", expand=True, padx=8, pady=(4, 12))
        levels = self.levels_panel = ui.panel(body)
        levels.grid(row=0, column=1, sticky="nsew")
        self.levels_heading = ui.heading_label(levels, "Levels")
        self.levels_heading.pack(anchor="w", padx=18, pady=(10, 0))
        self.level_rows = ui.scrollable(levels)
        self.level_rows.pack(fill="both", expand=True, padx=8, pady=(4, 12))

    def open_for(self, plan: StudyPlan, course_name: str,
                 back_view: str = "CourseView") -> None:
        self.back_view = back_view
        self.plan = plan
        self.course_name = course_name
        self._busy = False
        self._disarm()
        self._show_problem("")
        self._fill_header()
        self._fill_levels()
        self._load_students()
        self.app.show_view("ClassPlanView")

    def on_show(self) -> None:
        self.app.set_status("Class study plan")

    def _show_problem(self, text: str) -> None:
        self.message.configure(text=text)
        if text:
            self.message.pack(anchor="w", pady=(0, 8), before=self.body)
        else:
            self.message.pack_forget()

    def _fill_header(self) -> None:
        plan = self.plan
        self.title_label.configure(text=ui.clip(plan.title, 40))
        self.subtitle_label.configure(text=ui.SEPARATOR.join(
            t for t in (self.course_name, "Shared" if plan.shared else "Draft", plan.due_text())
            if t))
        ui.set_enabled(self.share_btn, True)
        if plan.shared:
            self.share_btn.pack_forget()
        else:
            self.share_btn.pack(side="right", anchor="n", padx=(8, 0), before=self.preview_btn)

    def _fill_levels(self) -> None:
        for child in self.level_rows.winfo_children():
            child.destroy()
        plan = self.plan
        self.levels_heading.configure(text=f"Levels  |  {len(plan.sessions)}")
        for number, session in enumerate(plan.sessions, start=1):
            row = self._card(self.level_rows)
            ui.body_label(row, f"{number}. {plain(session.title) or MODES[session.mode]}",
                          anchor="w", wraplength=380).pack(
                anchor="w", padx=16, pady=(8, 0))
            ui.SplitLabel(row, text=f"{MODES[session.mode]}{ui.SEPARATOR}"
                                    f"{session.day:%a %b} {session.day.day}",
                          font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED,
                          height=16).pack(anchor="w", padx=16, pady=(0, 10))

    def _clear_students(self) -> None:
        for child in self.student_rows.winfo_children():
            child.destroy()

    def _student_note(self, text: str) -> None:
        self._clear_students()
        ui.body_label(self.student_rows, text, muted=True, wraplength=380).pack(
            anchor="w", padx=8, pady=6)

    def _load_students(self) -> None:
        self._load_id += 1
        load_id, plan = self._load_id, self.plan
        self.students_heading.configure(text="Students")
        if not plan.shared:
            self._student_note("Only you can see this draft. An AI wrote it and can get facts "
                               "wrong, so preview the cards and questions first. When you share "
                               "it, each student gets their own copy.")
            return
        self._clear_students()
        ui.loader(self.student_rows, "Loading progress", small=True).show(anchor="w")
        token = (self.app.session or {}).get("access_token", "")

        def done(rows: list[dict] | None, error: SupabaseError | None) -> None:
            if load_id != self._load_id:
                return
            if error is not None or rows is None:
                self._student_note(class_plan_error_text(error, "load your students' progress"))
                return
            self._fill_students(rows)

        self.app.run_in_background(
            lambda: fetch_class_plan_progress(config.SUPABASE_URL, config.SUPABASE_ANON_KEY,
                                              token, plan.id), done)

    def _fill_students(self, rows: list[dict]) -> None:
        self._clear_students()
        if not rows:
            self._student_note("No students in this class yet. Anyone you add before the "
                               f"{'test' if self.plan.kind == 'test' else 'due'} date gets "
                               "this plan too.")
            return
        levels = range(len(self.plan.sessions))
        total = len(levels)
        counts = [len(set(levels).intersection(r.get("done") or [])) for r in rows]
        started = sum(1 for c in counts if c)
        self.students_heading.configure(text=f"Students  |  {started} of {len(rows)} started")
        for student, count in zip(rows, counts):
            row = self._card(self.student_rows)
            ui.Avatar(row, student["username"], size=32).pack(side="left", padx=(16, 12),
                                                              pady=(10, 14))
            words = ctk.CTkFrame(row, fg_color="transparent")
            words.pack(side="left", fill="x", expand=True, padx=(0, 16), pady=(6, 12))
            ui.body_label(words, student["username"], anchor="w", height=20).pack(anchor="w")
            text = f"{count} of {total} levels done" if count else "Not started"
            ctk.CTkLabel(words, text=text, font=config.FONT_SMALL, anchor="w", height=16,
                         text_color=config.COLOR_ACCENT if count and count == total
                         else config.COLOR_TEXT_MUTED).pack(anchor="w")
            bar = SketchBar(words, height=8, fg_color=config.COLOR_SURFACE_ALT)
            bar.set(count / total if total else 0)
            bar.pack(fill="x", pady=(4, 0))

    def _card(self, master) -> ctk.CTkFrame:
        card = ctk.CTkFrame(master, fg_color=config.COLOR_BLUE_DEEP, corner_radius=16,
                            border_width=0, border_color=config.COLOR_BORDER)
        card_face(card)
        sketch(card, width=1.2)
        card.pack(fill="x", padx=(6, 10), pady=(0, 8))
        return card

    # Practice copy, nothing saved
    def _on_preview(self) -> None:
        copy = deepcopy(self.plan)
        copy.id = ""
        copy.course_title = self.course_name
        self.app.views["StudyPlanView"].open_for(copy, back_view="ClassPlanView", preview=True)

    def _on_share(self) -> None:
        if self._busy or ui.is_disabled(self.share_btn):
            return
        plan = self.plan
        token = (self.app.session or {}).get("access_token", "")
        self._busy = True
        ui.set_enabled(self.share_btn, False)
        self._show_problem("")
        self.app.set_status("Sharing with your class...")

        def done(_r, error: SupabaseError | None) -> None:
            if error is None:
                plan.shared = True
                for view in self._listing():
                    for twin in view.class_plans:
                        twin.shared = twin.shared or twin.id == plan.id
            if self.plan is not plan:
                return
            self._busy = False
            if error is not None:
                self._show_problem(class_plan_error_text(error, "share this plan"))
                self.app.set_status("Couldn't share the plan")
                ui.set_enabled(self.share_btn, True)
                return
            self.app.set_status(f"Shared {plan.title} with {self.course_name}")
            self._fill_header()
            self._load_students()

        self.app.run_in_background(
            lambda: share_class_plan(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                     plan.id), done)

    def _disarm(self) -> None:
        if self._armed is not None:
            self.after_cancel(self._armed)
            self._armed = None
        self.delete_btn.configure(text="Delete", text_color=config.COLOR_TEXT)

    def _on_delete(self) -> None:
        plan = self.plan
        if self._busy:
            return
        if self._armed is None:
            self.delete_btn.configure(text="Click to confirm", text_color=config.COLOR_ERROR)
            if plan.shared:
                self._show_problem("Deleting this plan also removes every student's copy and "
                                   "their progress on it.")
            self._armed = self.after(DELETE_ARM_MS, self._unwarn)
            return
        self._disarm()
        self._busy = True
        token = (self.app.session or {}).get("access_token", "")

        def done(_r, error: SupabaseError | None) -> None:
            if error is None:
                for view in self._listing():
                    view.class_plans = [p for p in view.class_plans if p.id != plan.id]
            if self.plan is not plan:
                return
            self._busy = False
            if error is not None:
                self._show_problem(class_plan_error_text(error, "delete this plan"))
                return
            self.app.set_status(f"Deleted {plan.title}")
            if self.app.current_view == "ClassPlanView":
                self._go_back()

        self.app.run_in_background(
            lambda: delete_class_plan(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                      plan.id), done)

    # Pages holding their own copy
    def _listing(self) -> tuple:
        return self.app.views["CourseView"], self.app.views["StudyView"]

    def _unwarn(self) -> None:
        self._disarm()
        self._show_problem("")

    def _go_back(self) -> None:
        self._load_id += 1
        self._disarm()
        self.app.show_view(self.back_view)
