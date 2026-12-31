import tkinter as tk
from datetime import datetime

import customtkinter as ctk

from app import config
from app.study import StudyPlan
from app.study_sets import StudyAssignment, StudySet
from app.views.study_common import share_set, study_set_error_text
from app.widgets import ui
from app.widgets.sketch import card_face, sketch

MATERIAL_TILES = (
    ("notes", "letters", "Write a lesson", "Your notes become cards"),
    ("file", "upload", "Upload a file", "Word, PDF, text, Markdown"),
    ("topic", "question", "Name a topic", "Get the terms written"),
    ("cards", "cards", "Make cards", "Type each term yourself"),
    ("plan", "calendar", "Class study plan", "Day by day to a test"),
)
RECENT_LIMIT = 6


# Teacher home, make it and give it out
class MaterialsTab:

    def _build_materials(self, tab) -> None:
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.pack(fill="x", pady=(0, 10))
        words = ctk.CTkFrame(top, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(words, text="Make something for your classes", font=config.FONT_HEADING,
                     text_color=config.COLOR_TEXT, anchor="w").pack(anchor="w")
        self.materials_replay_btn = ui.link_button(
            words, "Replay the tutorial", self.replay_tutorial, font=config.FONT_SMALL)
        self.materials_replay_btn.pack(anchor="w")

        tiles = self.material_stats = ctk.CTkFrame(tab, fg_color="transparent")
        tiles.pack(fill="x", pady=(0, 12))
        self.material_values: dict[str, ctk.CTkLabel] = {}
        numbers = (("All", "Sets Made", "cards"), ("In courses", "In Courses", "board"),
                   ("Assigned", "Assigned", "clipboard"),
                   ("Not shared", "No Course Yet", "note"))
        for (key, label, icon), color in zip(numbers, ui.TILE_COLORS):
            _tile, value, _note = ui.stat_tile(tiles, icon, label, icon_color=color,
                                               command=lambda k=key: self._pick(k))
            self.material_values[key] = value
        ui.flow(tiles, 145)()

        self.materials_message = ui.error_label(tab, wraplength=620)
        body = self.materials_body = ui.scrollable(tab)
        body._parent_frame.pack(fill="both", expand=True)
        self.materials_fill = ui.fill_under(body, "stack")
        self.material_create = ctk.CTkFrame(body, fg_color="transparent")
        self.material_create.pack(fill="x", pady=(0, 12))
        self.material_tiles: dict[str, ctk.CTkFrame] = {}
        colors = (*ui.TILE_COLORS, ui.TILE_COLORS[0])
        for (source, mark, title, hint), color in zip(MATERIAL_TILES, colors):
            self.material_tiles[source] = self._create_tile(
                self.material_create, source, mark, title, hint, color,
                self.new_class_plan if source == "plan" else None)
        ui.flow(self.material_create, 205, (3, 2, 1))()

        self.recent_heading = self._section(body, "Your sets")
        self.recent_row = ctk.CTkFrame(body, fg_color="transparent")
        self._flow_recent = ui.flow(self.recent_row, 205, (3, 2, 1))
        self.class_plans_heading = self._section(body, "Class study plans")
        self.class_plans_row = ctk.CTkFrame(body, fg_color="transparent")
        self._flow_class_plans = ui.flow(self.class_plans_row, 205, (3, 2, 1))

    def new_class_plan(self) -> None:
        if not self.courses:
            self.app.set_status("Make a course first, then plan for it")
            return
        self.app.views["CreateStudyPlanView"].open_for(self.courses, for_class=True)

    def _my_sets(self) -> list[StudySet]:
        user_id = self._user_id()
        return [s for s in self.study_sets if s.owned_by(user_id)]

    def _fill_materials(self) -> None:
        mine = self._my_sets()
        loose = [s for s in mine if not s.course_ids]
        for key, count in (("All", len(mine)), ("In courses", len(mine) - len(loose)),
                           ("Assigned", len(self.study_assignments)), ("Not shared", len(loose))):
            ui.show_stat(self.material_values[key], str(count))
        self._show_materials_problem(self.sets_problem)

        self.materials_cards: dict[str, ctk.CTkFrame] = {}
        self.class_plan_cards: dict[str, ctk.CTkFrame] = {}
        for frame in (self.recent_row, self.class_plans_row):
            for child in frame.winfo_children():
                child.destroy()
        for widget in (self.recent_heading, self.recent_row, self.class_plans_heading,
                       self.class_plans_row):
            widget.pack_forget()
        if mine:
            self.recent_heading.configure(text=f"Your sets | {len(mine)}")
            self.recent_heading.pack(anchor="w")
            self.recent_row.pack(fill="x", pady=(4, 12))
            for study_set in mine[:RECENT_LIMIT]:
                self.materials_cards[study_set.id] = self._material_card(self.recent_row, study_set)
            self._flow_recent()
        if self.class_plans:
            self.class_plans_heading.configure(
                text=f"Class study plans | {len(self.class_plans)}")
            self.class_plans_heading.pack(anchor="w")
            self.class_plans_row.pack(fill="x", pady=(4, 12))
            for plan in self.class_plans:
                self.class_plan_cards[plan.id] = self._class_plan_card(self.class_plans_row, plan)
            self._flow_class_plans()

        if not mine:
            self.materials_fill.set("stack", "Sets you make show up here")
        elif loose:
            one = len(loose) == 1
            self.materials_fill.set(
                "board", f"{len(loose)} set{' is' if one else 's are'} not in a course yet",
                [("Show it" if one else "Show them", lambda: self._pick("Not shared"))])
        else:
            self.materials_fill.set("board", "All your sets are in a course")

    def _show_materials_problem(self, text: str) -> None:
        self.materials_message.configure(text=text)
        self.materials_message.pack_forget()
        if text:
            self.materials_message.pack(anchor="w", pady=(0, 8),
                                        before=self.materials_body._parent_frame)

    # Where it is, and what's next
    def _material_card(self, master, study_set: StudySet) -> ctk.CTkFrame:
        card = ctk.CTkFrame(master, fg_color=config.COLOR_BLUE, corner_radius=16, border_width=0,
                            border_color=config.COLOR_BORDER, cursor="hand2")
        card_face(card)
        sketch(card, width=1.2, hover=True, hover_color=config.COLOR_PURPLE)
        names = [c.title for c in self.courses if c.id in study_set.course_ids]
        placed = f"In {', '.join(names)}" if names else (
            "In a course" if study_set.course_ids else "Not in a course yet")
        title = ctk.CTkLabel(card, text=study_set.title, font=(config.FONT_SANS_BOLD, 15, "bold"),
                             anchor="w", justify="left", wraplength=200,
                             text_color=config.COLOR_TEXT)
        title.pack(anchor="w", fill="x", padx=16, pady=(12, 0))
        meta = ctk.CTkLabel(card, text=f"{study_set.item_count} terms", font=config.FONT_SMALL,
                            anchor="w", height=16, text_color=config.COLOR_TEXT_MUTED)
        meta.pack(anchor="w", padx=16)
        where = ctk.CTkLabel(card, text=placed, font=config.FONT_SMALL, anchor="w",
                             justify="left", wraplength=200, text_color=config.COLOR_ACCENT_SOFT
                             if study_set.course_ids else config.COLOR_TEXT_MUTED)
        where.pack(anchor="w", fill="x", padx=16, pady=(4, 0))
        for label in (title, where):
            ui.wrap_to(label, card, 36)
        given = [a for a in self.study_assignments if a.set_id == study_set.id]
        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(side="bottom", fill="x", padx=8, pady=(2, 10))
        card.course_btn = ui.link_button(
            actions, "Courses" if study_set.course_ids else "Add to course",
            lambda: self._course_menu(card.course_btn, study_set), font=config.FONT_SMALL)
        card.course_btn.pack(side="left")
        card.assign_btn = ui.link_button(
            actions, "Assign again" if given else "Assign",
            lambda: self.assign_set(study_set), font=config.FONT_SMALL)
        card.assign_btn.pack(side="left")
        for widget in (card, title, meta, where):
            widget.bind("<Button-1>", lambda _e: self.open_set(study_set), add="+")
        return card

    def assign_set(self, study_set: StudySet) -> None:
        self.app.views["StudyAssignView"].open_for(study_set, back_view="StudyView")

    # Tick the courses it belongs in
    def _course_menu(self, button, study_set: StudySet) -> None:
        if not self.courses:
            self.app.set_status("Make a course first, then add sets to it")
            return
        menu = ui.popup_menu(button)
        for course in self.courses:
            var = tk.BooleanVar(menu, course.id in study_set.course_ids)
            menu.add_checkbutton(
                label=course.title, variable=var,
                command=lambda c=course, v=var: self.put_in_course(study_set, c, v.get()))
        ui.pop_under(menu, button)

    def put_in_course(self, study_set: StudySet, course, shared: bool) -> None:
        def done(error) -> None:
            if error is not None:
                self._show_materials_problem(
                    study_set_error_text(error, "change this set's courses"))
                self.app.set_status("Couldn't change the set's courses")
                return
            self._fill_sets()
            self._shown_fingerprint = self._desk_fingerprint()
            self.app.set_status(f"Added {study_set.title} to {course.title}" if shared
                                else f"Took {study_set.title} out of {course.title}")

        share_set(self.app, study_set, course.id, shared, done)

    def _class_plan_card(self, master, plan: StudyPlan) -> ctk.CTkFrame:
        card = ctk.CTkFrame(master, fg_color=config.COLOR_BLUE_MID, corner_radius=16,
                            border_width=0, border_color=config.COLOR_BORDER, cursor="hand2")
        card_face(card)
        sketch(card, width=1.2, hover=True, hover_color=config.COLOR_PURPLE)
        course = next((c.title for c in self.courses if c.id == plan.course_id), "")
        title = ctk.CTkLabel(card, text=plan.title, font=(config.FONT_SANS_BOLD, 15, "bold"),
                             anchor="w", justify="left", wraplength=200,
                             text_color=config.COLOR_TEXT)
        title.pack(anchor="w", fill="x", padx=16, pady=(12, 0))
        ui.wrap_to(title, card, 36)
        where = ctk.CTkLabel(card, text=course, font=config.FONT_SMALL, anchor="w", height=16,
                             text_color=config.COLOR_TEXT_MUTED)
        where.pack(anchor="w", padx=16)
        state = ui.SplitLabel(
            card, text=f"{'Shared' if plan.shared else 'Draft'}{ui.SEPARATOR}{plan.due_text()}",
            font=config.FONT_SMALL, height=16, text_color=config.COLOR_ACCENT_SOFT)
        state.pack(anchor="w", padx=16, pady=(4, 14))
        for widget in (card, title, where, state):
            widget.bind("<Button-1>", lambda _e: self.app.views["ClassPlanView"].open_for(
                plan, course, back_view="StudyView"), add="+")
        return card

    def add_class_plan(self, plan: StudyPlan) -> None:
        self.class_plans.append(plan)
        self.class_plans.sort(key=lambda p: p.due_date)

    def finished_text(self, a: StudyAssignment) -> str:
        done = sum(1 for s in self.study_submissions
                   if s.assignment_id == a.id and s.status == "complete")
        return f"{done} finished"

    def due_next(self) -> list[StudyAssignment]:
        now = datetime.now().astimezone()
        return sorted((a for a in self.study_assignments if a.due_at >= now),
                      key=lambda a: a.due_at)
