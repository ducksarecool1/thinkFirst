import tkinter as tk
from collections import Counter
from datetime import date, datetime

import customtkinter as ctk

from app import config
from app.assignments import format_due
from app.study_sets import (
    ASSIGNMENT_STATUSES, SOURCE_KINDS, StudyAssignment, StudySet, StudySubmission,
    assignment_status, due_for_review, mastery_summary, set_mastery, study_streak,
)
from app.widgets import ui
from app.widgets.sketch import SketchBar, SketchIcon, card_face, sketch

STATUS_COLORS = {
    "complete": config.COLOR_ACCENT, "in_progress": config.COLOR_ACCENT_SOFT,
    "not_started": config.COLOR_TEXT_MUTED, "overdue": config.COLOR_ERROR,
}
LIBRARY_CARD_HEIGHT = 150
JUMP_LIMIT = 4
LIBRARY_FILTERS = ("All", "Mine", "From classes", "To review")
TEACHER_FILTERS = ("All", "In courses", "Not shared")
CHIP_NAMES = {"Not shared": "Not in a course"}
# Deep indigo under white text
FILTER_ON = "#3b4d85"
FILTER_ON_HOVER = "#475b99"
CREATE_TILES = (
    ("notes", "letters", "Write notes", "Type or paste, get cards"),
    ("file", "upload", "Upload a file", ".md, .pdf, .docx or .txt"),
    ("topic", "question", "From a topic", "Name it, get the terms"),
    ("cards", "cards", "Make cards", "Type one, swipe, repeat"),
)


class SetsTab:

    def _build_sets(self, tab) -> None:
        # Greeting, search and create
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.pack(fill="x", pady=(0, 10))
        words = ctk.CTkFrame(top, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True)
        self.greeting_label = ctk.CTkLabel(words, text="", font=config.FONT_HEADING,
                                           text_color=config.COLOR_TEXT, anchor="w")
        self.greeting_label.pack(anchor="w")
        self.replay_btn = ui.link_button(words, "Replay the tutorial", self.replay_tutorial,
                                         font=config.FONT_SMALL)
        self.replay_btn.pack(anchor="w")
        self.new_set_btn = ui.primary_button(top, "+ Create", self.new_set, width=120)
        self.new_set_btn.pack(side="right", anchor="n")
        tiles = self.stat_tiles = ctk.CTkFrame(tab, fg_color="transparent")
        tiles.pack(fill="x", pady=(0, 12))
        self.tile_values: dict[str, ctk.CTkLabel] = {}
        self.tile_notes: dict[str, ctk.CTkLabel] = {}
        numbers = (("streak", "Day Streak", "bolt"), ("due", "Due for Review", "review"),
                   ("mastery", "Terms Mastered", "star"),
                   ("assigned", "Assignments Open", "clipboard"))
        for (key, label, icon), color in zip(numbers, ui.TILE_COLORS):
            tile, value, note = ui.stat_tile(tiles, icon, label, icon_color=color,
                                             hover=key == "due")
            self.tile_values[key] = value
            self.tile_notes[key] = note
            if key == "due":
                for widget in (tile, value, note):
                    widget.configure(cursor="hand2")
                    widget.bind("<Button-1>", lambda _e: self.review_due(), add="+")

        ui.flow(tiles, 145)()
        self.sets_message = ui.error_label(tab, wraplength=620)
        self.sets_body = ui.scrollable(tab)
        self.home_fill = ui.fill_under(self.sets_body, "bolt")
        self.sets_empty = ui.EmptyState(tab, config.GRAD_CAP_FILE, "+ Create", self.new_set)

        self.create_heading = self._section(self.sets_body, "Create from")
        self.create_row = ctk.CTkFrame(self.sets_body, fg_color="transparent")
        self.create_tiles: dict[str, ctk.CTkFrame] = {}
        for (source, mark, title, hint), color in zip(CREATE_TILES, ui.TILE_COLORS):
            self.create_tiles[source] = self._create_tile(self.create_row, source, mark, title,
                                                          hint, color)
        ui.flow(self.create_row, 250)()

        self.jump_heading = self._section(self.sets_body, "Jump back in")
        self.jump_row = ctk.CTkFrame(self.sets_body, fg_color="transparent")
        self._flow_jump = ui.flow(self.jump_row, 195, (4, 3, 2, 1))
        self.plans_heading = self._section(self.sets_body, "Your plans")
        self.plans_row = ctk.CTkFrame(self.sets_body, fg_color="transparent")
        self._flow_plans = ui.flow(self.plans_row, 195, (4, 3, 2, 1))
        self._build_assigned(self.tab_frames["Assigned"])
        self._build_library(self.tab_frames["Library"])

    def _build_assigned(self, tab) -> None:
        self.assigned_heading = ctk.CTkLabel(tab, text="", font=config.FONT_HEADING,
                                             text_color=config.COLOR_TEXT, anchor="w")
        self.assigned_heading.pack(anchor="w", pady=(0, 8))
        self.assigned_body = ui.scrollable(tab)
        self.assigned_body._parent_frame.pack(fill="both", expand=True)
        self.assigned_fill = ui.fill_under(self.assigned_body, "clipboard")
        self.assigned_list = ctk.CTkFrame(self.assigned_body, fg_color="transparent")
        self.assigned_list.pack(fill="x")
        self.assigned_note = ctk.CTkLabel(self.assigned_body, text="", font=config.FONT_SMALL,
                                          text_color=config.COLOR_TEXT_MUTED, anchor="w")

    def _build_library(self, tab) -> None:
        library = self.library_bar = ctk.CTkFrame(tab, fg_color="transparent")
        library.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(library, text="Library", font=config.FONT_HEADING,
                     text_color=config.COLOR_TEXT, anchor="w").grid(row=0, column=0, sticky="w")
        library.columnconfigure(1, weight=1)
        # Warning, textvariable hides CTk placeholder
        self.search_entry = ctk.CTkEntry(
            library, width=200, height=38, corner_radius=config.RADIUS_FIELD,
            placeholder_text="Search your sets", font=config.FONT_BODY,
            fg_color=config.COLOR_BLUE_DEEP, border_color=config.COLOR_BORDER,
            border_width=ui.FIELD_INSET, text_color=config.COLOR_TEXT, placeholder_text_color=config.COLOR_TEXT_MUTED)
        sketch(self.search_entry, width=1.4, focus_color=config.COLOR_ACCENT,
               focus_widget=self.search_entry._entry)
        self.search_entry.grid(row=0, column=2, sticky="ne")
        self.search_entry.bind("<KeyRelease>", lambda _e: self._fill_library(), add="+")

        self.filter_var = tk.StringVar(value=LIBRARY_FILTERS[0])
        self.filter_switch = ctk.CTkFrame(library, fg_color="transparent")
        self.filter_chips: dict[str, ctk.CTkButton] = {}
        for name in dict.fromkeys((*LIBRARY_FILTERS, *TEACHER_FILTERS)):
            chip = ctk.CTkButton(
                self.filter_switch, text=CHIP_NAMES.get(name, name), height=30, width=20, corner_radius=15,
                font=config.FONT_SMALL, text_color=config.COLOR_TEXT, border_width=0,
                fg_color=config.COLOR_BLUE_DEEP, hover_color=config.COLOR_PURPLE_HOVER,
                command=lambda n=name: self.filter_var.set(n))
            sketch(chip, width=1.2, hover=True, hover_color=config.COLOR_PURPLE)
            self.filter_chips[name] = chip
        self.filter_var.trace_add("write", lambda *_a: self._on_filter())
        self._paint_filters()
        self.filter_switch.grid(row=0, column=1, sticky="w", padx=(16, 0), pady=(6, 0))
        ui.on_cramped(library, 640, self._drop_filters, side="width")
        self.library_body = ui.scrollable(tab)
        self.library_body._parent_frame.pack(fill="both", expand=True)
        self.library_fill = ui.fill_under(
            self.library_body, "cards", "Make another set",
            [("Write notes", lambda: self.new_set("notes")),
             ("Open a file", lambda: self.new_set("file")),
             ("Make cards", lambda: self.new_set("cards"))])
        self.library_note = ctk.CTkLabel(self.library_body, text="", font=config.FONT_SMALL,
                                         text_color=config.COLOR_TEXT_MUTED, anchor="w")
        self.mine_heading = ctk.CTkLabel(self.library_body, text="Made by you",
                                         font=(config.FONT_SANS_BOLD, 13, "bold"),
                                         text_color=config.COLOR_TEXT_MUTED, anchor="w")
        self.mine_grid = ctk.CTkFrame(self.library_body, fg_color="transparent")
        self.shared_heading = ctk.CTkLabel(self.library_body, text="From your classes",
                                           font=(config.FONT_SANS_BOLD, 13, "bold"),
                                           text_color=config.COLOR_TEXT_MUTED, anchor="w")
        self.shared_grid = ctk.CTkFrame(self.library_body, fg_color="transparent")
        self._flow_library = {grid: ui.flow(grid, 200, (4, 3, 2, 1))
                              for grid in (self.mine_grid, self.shared_grid)}
        self.set_cards: dict[str, ctk.CTkFrame] = {}

    # Each role has its own chips
    def _show_filters(self) -> None:
        names = TEACHER_FILTERS if self.is_teacher else LIBRARY_FILTERS
        for chip in self.filter_chips.values():
            chip.pack_forget()
        for name in names:
            self.filter_chips[name].pack(side="left", padx=(0, 6))
        if self.filter_var.get() not in names:
            self.filter_var.set(names[0])

    # Chips under the title when narrow
    def _drop_filters(self, narrow: bool) -> None:
        self.filter_switch.grid_configure(row=int(narrow), column=0 if narrow else 1,
                                          columnspan=3 if narrow else 1,
                                          padx=(0 if narrow else 16, 0))

    # Chip colours follow filter
    def _paint_filters(self) -> None:
        chosen = self.filter_var.get()
        for name, chip in self.filter_chips.items():
            on = name == chosen
            chip.configure(fg_color=FILTER_ON if on else config.COLOR_BLUE_DEEP,
                           hover_color=FILTER_ON_HOVER if on else config.COLOR_BLUE_HOVER)

    def _on_filter(self) -> None:
        self._paint_filters()
        sidebar = getattr(self, "sidebar", None)
        if sidebar is not None and self.current_tab == "Library":
            sidebar.select(self.filter_var.get())
        self._fill_library()

    def _section(self, master, text: str) -> ui.SplitLabel:
        return ui.split_label(master, text, muted=False, font=config.FONT_CARD_TITLE)

    def _create_tile(self, master, source: str, mark: str, title: str, hint: str,
                     color: str, command=None) -> ctk.CTkFrame:
        tile = ctk.CTkFrame(master, fg_color=config.COLOR_BLUE, corner_radius=16, border_width=0,
                            border_color=ui.quiet_edge(color), cursor="hand2")
        card_face(tile)
        sketch(tile, width=1.2, hover=True, hover_color=config.COLOR_PURPLE)
        # Inked icon badge
        badge = ctk.CTkFrame(tile, width=46, height=46, corner_radius=14,
                             fg_color=config.COLOR_BLUE_DEEP)
        badge.pack(side="left", padx=(14, 10), pady=12)
        badge.pack_propagate(False)
        mark_icon = SketchIcon(badge, mark, size=28, color=color, width=2.2)
        mark_icon.place(relx=0.5, rely=0.5, anchor="center")
        words = ctk.CTkFrame(tile, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True, padx=(0, 14), pady=10)
        labels = [
            ctk.CTkLabel(words, text=title, font=(config.FONT_SANS_BOLD, 14, "bold"),
                         text_color=config.COLOR_TEXT, anchor="w", height=18),
            ctk.CTkLabel(words, text=hint, font=config.FONT_SMALL, anchor="w",
                         text_color=config.COLOR_TEXT_MUTED, height=16),
        ]
        for label in labels:
            label.pack(anchor="w")
        for widget in (tile, badge, mark_icon, words, *labels):
            widget.bind("<Button-1>", lambda _e: command() if command else self.new_set(source),
                        add="+")
        return tile

    def new_set(self, source: str = "notes") -> None:
        create = self.app.views["CreateStudySetView"]
        create.open_for(back_view="StudyView", source=source)

    def open_set(self, study_set: StudySet, mode: str = "") -> None:
        self.app.views["StudySetView"].open_for(study_set, back_view="StudyView", mode=mode)

    def add_set(self, study_set: StudySet) -> None:
        self.study_sets = [s for s in self.study_sets if s.id != study_set.id]
        self.study_sets.insert(0, study_set)
        self.sets_problem = ""

    def remove_set(self, study_set: StudySet) -> None:
        self.study_sets = [s for s in self.study_sets if s.id != study_set.id]
        self.item_progress = [p for p in self.item_progress if p.set_id != study_set.id]
        self.study_assignments = [a for a in self.study_assignments
                                  if a.set_id != study_set.id]

    def note_session(self, set_id: str, mode: str, answered: int, correct: int) -> None:
        if answered:
            self.session_days.add(date.today())

    def update_submissions(self, rows: list[dict]) -> None:
        for row in rows:
            if not isinstance(row, dict) or "assignment_id" not in row:
                continue
            fresh = StudySubmission.from_row(row)
            self.study_submissions = [
                s for s in self.study_submissions
                if not (s.assignment_id == fresh.assignment_id and s.student_id == fresh.student_id)
            ] + [fresh]

    def submission_for(self, assignment_id: str) -> StudySubmission | None:
        user_id = self._user_id()
        return next((s for s in self.study_submissions
                     if s.assignment_id == assignment_id and s.student_id == user_id), None)

    def _user_id(self) -> str:
        return (self.app.session or {}).get("user", {}).get("id", "")

    def _sync_progress_from_set_page(self) -> None:
        page = self.app.views.get("StudySetView")
        if page is None or page.study_set is None:
            return
        set_id = page.study_set.id
        kept = [p for p in self.item_progress if p.set_id != set_id]
        self.item_progress = kept + list(page.progress.values())
        for s in self.study_sets:
            if s.id == set_id:
                s.item_count = len(page.items) or s.item_count

    def _fill_sets(self) -> None:
        now = datetime.now().astimezone()
        if self.is_teacher:
            self._fill_materials()
            self._fill_assigned(now)
            self._fill_library()
            return
        streak = study_streak(self.session_days)
        due = due_for_review(self.item_progress, now)
        mastered, total = mastery_summary(self.study_sets, self.item_progress)
        open_assignments = [a for a in self.study_assignments
                            if assignment_status(a, self.submission_for(a.id), now) != "complete"]
        ui.show_stat(self.tile_values["streak"], str(streak))
        self.tile_notes["streak"].configure(
            text="Day Streak" if streak != 1 else "Day Streak, keep it going")
        ui.show_stat(self.tile_values["due"], str(len(due)),
                     text_color=config.COLOR_PURPLE if due else config.COLOR_TEXT_MUTED)
        ui.show_stat(self.tile_values["mastery"],
                     f"{round(100 * mastered / total)}%" if total else "–")
        self.tile_notes["mastery"].configure(text=f"{mastered} of {total} Terms Mastered"
                                             if total else "Terms Mastered")
        ui.show_stat(
            self.tile_values["assigned"], str(len(open_assignments)),
            text_color=config.COLOR_ERROR if any(
                assignment_status(a, self.submission_for(a.id), now) == "overdue"
                for a in open_assignments) else config.COLOR_ACCENT)
        self.tile_notes["assigned"].configure(text="Assignments to Finish")

        hour = datetime.now().hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        self.greeting_label.configure(text=f"Good {part}, {self.app.current_user or 'there'}")

        for frame in (self.jump_row, self.plans_row):
            for child in frame.winfo_children():
                child.destroy()
        for widget in (self.create_heading, self.create_row, self.jump_heading, self.jump_row,
                       self.plans_heading, self.plans_row):
            widget.pack_forget()
        self.set_cards = {}
        self.sets_message.configure(text=self.sets_problem)
        empty = "" if (self.study_sets or self.study_assignments or self.sets_problem) else (
            "No study sets yet. Write notes, open a file or name a topic, and you'll get "
            "flashcards, Learn mode and practice tests.")
        ui.show_body(self.sets_body._parent_frame, self.sets_empty, empty, self.sets_message)
        if self.sets_problem and not self.study_sets:
            self.sets_body._parent_frame.pack_forget()
            return

        self.create_heading.pack(anchor="w")
        self.create_row.pack(fill="x", pady=(4, 16))
        recent = self._recent_sets()
        if recent:
            self.jump_heading.configure(text=f"Jump back in | {len(recent)}")
            self.jump_heading.pack(anchor="w")
            self.jump_row.pack(fill="x", pady=(4, 16))
            for study_set in recent:
                self._jump_card(self.jump_row, study_set, now)
            self._flow_jump()
        self._fill_home_plans()
        focus = ("Start a focus timer", lambda: self.show_tab("Focus"))
        if due:
            self.home_fill.set("review", f"{len(due)} card{'' if len(due) == 1 else 's'} ready "
                               "to review", [("Review now", self.review_due), focus])
        else:
            self.home_fill.set("steady", "All caught up on reviews", [focus])

        self._fill_assigned(now)
        self._fill_library()

    def _fill_assigned(self, now: datetime) -> None:
        for child in self.assigned_list.winfo_children():
            child.destroy()
        self.assigned_note.pack_forget()
        self.assigned_heading.configure(
            text="Sets you've assigned" if self.is_teacher else "Assigned to you")
        library = ("Open the library", lambda: self.show_tab("Library"))
        still = any(assignment_status(a, self.submission_for(a.id), now) != "complete"
                    for a in self.study_assignments)
        self.assigned_fill.set(
            "clipboard" if self.is_teacher or still else "trophy",
            "Pick a set to assign" if self.is_teacher else
            "No other assignments" if still or not self.study_assignments else
            "Every assignment is done",
            [library] if self.is_teacher else [library, ("Review your cards", self.review_due)])
        if not self.study_assignments:
            self.assigned_note.configure(text="Nothing assigned yet." if not self.is_teacher else
                                         "Assign a set and it shows up here with its results.")
            self.assigned_note.pack(anchor="w", pady=6)
            return
        shown = self.study_assignments if self.is_teacher else sorted(
            self.study_assignments,
            key=lambda a: (assignment_status(a, self.submission_for(a.id), now) == "complete",
                           a.due_at))
        for a in shown:
            self._assignment_row(a, now)

    def _fill_home_plans(self) -> None:
        for child in self.plans_row.winfo_children():
            child.destroy()
        self.plans_heading.pack_forget()
        self.plans_row.pack_forget()
        if not self.create_row.winfo_manager():
            return  # Home body hidden
        today = datetime.now().date()
        running = [p for p in getattr(self, "plans", []) if p.due_date >= today]
        if not running:
            return
        self.plans_heading.configure(text=f"Your plans | {len(running)}")
        self.plans_heading.pack(anchor="w")
        self.plans_row.pack(fill="x", pady=(4, 16))
        for plan in running[:JUMP_LIMIT]:
            self._home_plan_card(self.plans_row, plan)
        self._flow_plans()

    def _home_plan_card(self, master, plan) -> ctk.CTkFrame:
        card = ctk.CTkFrame(master, fg_color=config.COLOR_BLUE_MID, corner_radius=16,
                            border_width=0, border_color=config.COLOR_PURPLE_EDGE, cursor="hand2")
        card_face(card)
        sketch(card, width=1.2, hover=True, hover_color=config.COLOR_PURPLE)
        total = len(plan.sessions)
        done = len(plan.done_sessions & set(range(total)))
        left = plan.days_left()
        tone = config.COLOR_ACCENT if left <= 3 else config.COLOR_ACCENT_SOFT
        head = ctk.CTkFrame(card, fg_color="transparent")
        badge = SketchIcon(head, "trophy" if done == total and total else "calendar", size=22,
                           color=config.COLOR_TROPHY if done == total and total
                           else config.COLOR_ACCENT, width=2.2)
        badge.pack(side="left", padx=(0, 10))
        title = ctk.CTkLabel(head, text=plan.title, font=(config.FONT_SANS_BOLD, 16, "bold"),
                             text_color=config.COLOR_TEXT, anchor="w", justify="left",
                             wraplength=200)
        title.pack(side="left", fill="x", expand=True)
        ui.wrap_to(title, card, 68)
        meta = ui.SplitLabel(card, text=f"Level {min(done + 1, total)} of {total}  |  "
                                        f"{plan.due_text()}" if total else plan.due_text(),
                             font=config.FONT_SMALL, text_color=tone, anchor="w")
        bar = SketchBar(card, height=8, fg_color=config.COLOR_BLUE_DEEP,
                        progress_color=config.COLOR_ACCENT)
        bar.set(plan.percent_done() / 100)
        go = ctk.CTkLabel(card, text="Continue  →" if done < total else "Review  →",
                          font=(config.FONT_SANS_BOLD, 14, "bold"),
                          text_color=config.COLOR_ACCENT, anchor="w")
        head.pack(fill="x", padx=16, pady=(14, 0))
        meta.pack(anchor="w", padx=16, pady=(4, 0))
        bar.pack(fill="x", padx=16, pady=(8, 6))
        go.pack(anchor="w", padx=16, pady=(0, 16))
        level = done if done < total else None
        for widget in (card, head, badge, title, meta, bar, go):
            widget.bind("<Button-1>", lambda _e, p=plan, n=level: self.open_plan(p, level=n),
                        add="+")
        return card

    # Most recently studied sets
    def _recent_sets(self) -> list[StudySet]:
        seen: dict[str, datetime] = {}
        for p in self.item_progress:
            if p.last_seen and (p.set_id not in seen or p.last_seen > seen[p.set_id]):
                seen[p.set_id] = p.last_seen
        studied = sorted((s for s in self.study_sets if s.id in seen),
                         key=lambda s: seen[s.id], reverse=True)
        return studied[:JUMP_LIMIT]

    def _jump_card(self, master, study_set: StudySet, now: datetime) -> ctk.CTkFrame:
        card = ctk.CTkFrame(master, fg_color=config.COLOR_BLUE_LIGHT, corner_radius=16,
                            border_width=0, border_color=config.COLOR_BORDER, cursor="hand2")
        card_face(card)
        sketch(card, width=1.2, hover=True, hover_color=config.COLOR_PURPLE)
        share = set_mastery(study_set, self.item_progress)
        due = sum(1 for p in self.item_progress if p.set_id == study_set.id and p.is_due(now))
        widgets = [
            ctk.CTkLabel(card, text=study_set.title, font=(config.FONT_SANS_BOLD, 15, "bold"),
                         text_color=config.COLOR_TEXT, anchor="w", justify="left",
                         wraplength=220),
            ui.SplitLabel(card, text=f"{study_set.item_count} terms  |  {share * 100:.0f}% mastered",
                         font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED, anchor="w"),
        ]
        bar = SketchBar(card, height=6, fg_color=config.COLOR_BLUE_DEEP,
                                 progress_color=config.COLOR_ACCENT)
        bar.set(share)
        go = ctk.CTkLabel(card, text=f"Review {due} due  →" if due else "Continue  →",
                          font=(config.FONT_SANS_BOLD, 13, "bold"),
                          text_color=config.COLOR_ACCENT, anchor="w")
        widgets[0].pack(anchor="w", fill="x", padx=16, pady=(12, 0))
        ui.wrap_to(widgets[0], card, 36)
        widgets[1].pack(anchor="w", padx=16)
        bar.pack(fill="x", padx=16, pady=(8, 6))
        go.pack(anchor="w", padx=16, pady=(0, 16))
        mode = "flashcards" if due else ""
        for widget in (card, *widgets, bar, go):
            widget.bind("<Button-1>", lambda _e, s=study_set, m=mode: self.open_set(s, m),
                        add="+")
        return card

    def _fill_library(self) -> None:
        if not hasattr(self, "mine_grid"):
            return
        now = datetime.now().astimezone()
        user_id = self._user_id()
        for grid in (self.mine_grid, self.shared_grid):
            for child in grid.winfo_children():
                child.destroy()
        for widget in (self.library_note, self.mine_heading, self.mine_grid,
                       self.shared_heading, self.shared_grid):
            widget.pack_forget()
        self.set_cards = {}
        typed = self.search_entry.get().strip()
        query = typed.lower()
        chosen = self.filter_var.get()
        due_sets = {p.set_id for p in due_for_review(self.item_progress, now)}

        def keep(study_set: StudySet) -> bool:
            if query and query not in f"{study_set.title} {study_set.description}".lower():
                return False
            if chosen == "To review":
                return study_set.id in due_sets
            if chosen in ("In courses", "Not shared"):
                return bool(study_set.course_ids) == (chosen == "In courses")
            return True

        mine = [s for s in self.study_sets if s.owned_by(user_id) and keep(s)]
        shared = [s for s in self.study_sets if not s.owned_by(user_id) and keep(s)]
        if chosen == "Mine":
            shared = []
        elif chosen == "From classes":
            mine = []
        if not mine and not shared:
            self.library_note.configure(
                text=f"No sets match \"{typed}\"." if query else
                "No cards to review yet." if chosen == "To review" else
                "All your sets are in a course." if chosen == "Not shared" and self.study_sets
                else "Nothing here yet.")
            self.library_note.pack(anchor="w", pady=(6, 10))
            return
        both = bool(mine) and bool(shared)
        for heading, grid, sets in ((self.mine_heading, self.mine_grid, mine),
                                    (self.shared_heading, self.shared_grid, shared)):
            if not sets:
                continue
            if both:
                heading.pack(anchor="w", pady=(8, 2))
            grid.pack(fill="x", pady=(6, 8))
            for study_set in sets:
                self.set_cards[study_set.id] = (
                    self._material_card(grid, study_set) if self.is_teacher
                    else self._set_card(grid, study_set, now))
            self._flow_library[grid]()

    def _set_card(self, master, study_set: StudySet, now: datetime) -> ctk.CTkFrame:
        mine = study_set.owned_by(self._user_id())
        card = ctk.CTkFrame(master, height=LIBRARY_CARD_HEIGHT, fg_color=config.COLOR_BLUE,
                            corner_radius=16, border_width=0,
                            border_color=config.COLOR_BORDER if mine else config.COLOR_PURPLE_EDGE,
                            cursor="hand2")
        card_face(card)
        sketch(card, width=1.2, hover=True, hover_color=config.COLOR_PURPLE)
        card.pack_propagate(False)
        due = sum(1 for p in self.item_progress if p.set_id == study_set.id and p.is_due(now))
        owner = "You" if mine else "Shared"
        kind = SOURCE_KINDS.get(study_set.source_kind, "")
        tag = ctk.CTkLabel(card, text=f" {kind.upper()} " if kind else "", height=18,
                           corner_radius=6, fg_color=config.COLOR_BLUE_DEEP if kind else "transparent",
                           text_color=config.COLOR_ACCENT_SOFT, font=(config.FONT_SANS_BOLD, 10, "bold"))
        widgets = [
            ctk.CTkLabel(card, text=study_set.title, font=(config.FONT_SANS_BOLD, 15, "bold"),
                         anchor="w", justify="left", wraplength=210,
                         text_color=config.COLOR_TEXT),
            ui.SplitLabel(card, text=f"{study_set.item_count} terms  |  {owner}",
                         font=config.FONT_SMALL, anchor="w", height=16,
                         text_color=config.COLOR_TEXT_MUTED),
        ]
        tag.pack(anchor="w", padx=16, pady=(12, 4))
        widgets[0].pack(anchor="w", fill="x", padx=16)
        ui.wrap_to(widgets[0], card, 36)
        widgets[1].pack(anchor="w", padx=16)
        share = set_mastery(study_set, self.item_progress)
        bar = SketchBar(card, height=6, fg_color=config.COLOR_BLUE_DEEP,
                                 progress_color=config.COLOR_ACCENT)
        bar.set(share)
        bar.pack(side="bottom", fill="x", padx=16, pady=(0, 14))
        caption = ui.SplitLabel(
            card, text=f"{due} to review  |  {share * 100:.0f}%" if due
            else f"{share * 100:.0f}% mastered",
            font=config.FONT_SMALL, anchor="w", height=16,
            text_color=config.COLOR_ACCENT_SOFT if due else config.COLOR_TEXT_MUTED)
        caption.pack(side="bottom", anchor="w", padx=16, pady=(0, 4))
        widgets += [tag, bar, caption]
        for widget in [card, *widgets]:
            widget.bind("<Button-1>", lambda _e, s=study_set: self.open_set(s), add="+")
        return card

    def _assignment_row(self, a: StudyAssignment, now: datetime) -> None:
        submission = self.submission_for(a.id)
        status = assignment_status(a, submission, now)
        row = ctk.CTkFrame(self.assigned_list, fg_color=config.COLOR_BLUE_MID,
                           corner_radius=14, border_width=0, border_color=STATUS_COLORS[status],
                           cursor="hand2")
        card_face(row)
        sketch(row, width=1.3, hover=True, hover_color=config.COLOR_PURPLE)
        row.pack(fill="x", pady=4)
        # Order matters, chip keeps its width
        chip_text = "Results →" if self.is_teacher else ASSIGNMENT_STATUSES[status]
        chip = ctk.CTkLabel(row, text=chip_text, font=(config.FONT_SANS_BOLD, 13, "bold"),
                            text_color=config.COLOR_ACCENT_SOFT if self.is_teacher
                            else STATUS_COLORS[status])
        chip.pack(side="right", padx=16)
        left = ctk.CTkFrame(row, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True, padx=(16, 0), pady=8)
        title = ctk.CTkLabel(left, text=a.title, font=(config.FONT_SANS_BOLD, 15, "bold"),
                             anchor="w", text_color=config.COLOR_TEXT)
        title.pack(anchor="w")
        detail = f"{a.course_title}  |  Due {format_due(a.due_at)}"
        if self.is_teacher:
            detail += f"  |  {self.finished_text(a)}"
        line = ui.SplitLabel(left, text=detail,
                             font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED)
        line.pack(anchor="w")
        widgets = [row, left, title, line, chip]
        if not self.is_teacher:
            needs = ui.body_label(left, a.requirement_text(), font=config.FONT_SMALL,
                                  anchor="w")
            needs.pack(anchor="w")
            ui.wrap_to(needs, left, 8)
            widgets.append(needs)
        for widget in widgets:
            widget.bind("<Button-1>", lambda _e, x=a: self.open_assignment(x), add="+")

    def open_assignment(self, a: StudyAssignment) -> None:
        study_set = next((s for s in self.study_sets if s.id == a.set_id), None) or StudySet(
            title=a.set_title or a.title, id=a.set_id)
        if self.is_teacher:
            # Set page under results
            self.open_set(study_set)
            self.app.views["StudyAnalyticsView"].open_for(study_set, assignment_id=a.id)
            return
        mode = "learn" if "learn" in a.modes else a.modes[0]
        self.open_set(study_set, mode)

    def review_due(self) -> None:
        now = datetime.now().astimezone()
        counts = Counter(p.set_id for p in due_for_review(self.item_progress, now))
        if not counts:
            self.app.set_status("No cards to review right now.")
            return
        set_id = counts.most_common(1)[0][0]
        study_set = next((s for s in self.study_sets if s.id == set_id), None)
        if study_set is not None:
            self.open_set(study_set, "flashcards")

    def replay_tutorial(self) -> None:
        self.app.coach.replay(("StudyView", "StudySetView", "CreateStudySetView",
                               "StudyAssignView", "StudyAnalyticsView"))
        self.show_tab("Sets")
        self.app.refresh_chrome()
