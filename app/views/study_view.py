# Study dashboard

import time
import tkinter as tk
from collections import Counter
from datetime import date, datetime, timedelta

import customtkinter as ctk

from app import config
from app.assignments import Assignment, Submission, format_due, format_time
from app.mathtext import plain
from app.courses import Course
from app.notes import format_reminder, upcoming_reminders
from app.services import (
    SupabaseError, fetch_all_submissions, fetch_assignments, fetch_courses, fetch_item_progress,
    fetch_study_assignments, fetch_study_plans, fetch_study_sessions, fetch_study_sets,
    fetch_study_submissions,
)
from app.study import KINDS, StudyPlan, missed_sessions, sessions_between
from app.study_sets import (
    ASSIGNMENT_STATUSES, SOURCE_KINDS, ItemProgress, StudyAssignment, StudySet, StudySubmission,
    assignment_status, due_for_review, mastery_summary, set_mastery, study_streak,
)
from app.views.assignment_view import assignment_error_text
from app.views.base_view import BaseView
from app.views.study_common import study_set_error_text
from app.views.study_plan_view import study_error_text
from app.widgets import ui
from app.widgets.diagram_pad import DiagramPad
from app.widgets.focus_ring import FocusRing
from app.widgets.sketch import TabBar, sketch
from app.widgets.sticky_notes import NotesBoard
from app.widgets.study_intro import StudyIntro

TABS = ("Sets", "Plans", "Notes", "Focus", "Diagrams")
STREAK_DAYS = 60  # Streak lookback days
SIDE_REVIEW_SETS = 4
STATUS_COLORS = {
    "complete": config.COLOR_ACCENT, "in_progress": config.COLOR_ACCENT_SOFT,
    "not_started": config.COLOR_TEXT_MUTED, "overdue": config.COLOR_ERROR,
}
MODES = {"Focus": 25 * 60, "Break": 5 * 60}
UP_NEXT_LIMIT = 8
SIDE_WIDTH = 300
PLAN_COLUMNS = 3
PLAN_CARD_SIZE = (214, 136)
LIBRARY_COLUMNS = 4
LIBRARY_CARD_HEIGHT = 150
JUMP_LIMIT = 4
LIBRARY_FILTERS = ("All", "Mine", "From classes", "To review")
# Deep teal, white text stays readable
FILTER_ON = "#17676a"
FILTER_ON_HOVER = "#1f7c7f"
# Quick create tiles
CREATE_TILES = (
    ("notes", "Aa", "Paste notes", "Class notes into cards"),
    ("file", "↑", "Upload a file", ".md, .pdf, .docx or .txt"),
    ("topic", "?", "From a topic", "Name it, get the terms"),
    ("manual", "+", "Type your own", "Start an empty set"),
)
SIDE_REMINDERS = 3
# Minimum pencil time
MIN_LOADING_MS = 1100
PLAY_INTRO = True  # Tests switch this off


# Open work, late first
def open_work(
    assignments: list[Assignment], submissions: list[Submission], is_teacher: bool,
    now: datetime | None = None,
) -> list[tuple[Assignment, bool]]:
    now = now or datetime.now().astimezone()
    handed_in = {s.assignment_id for s in submissions}
    if is_teacher:
        todo = [a for a in assignments if a.due_at >= now]
    else:
        todo = [a for a in assignments if a.id not in handed_in]
    late = sorted((a for a in todo if a.due_at < now), key=lambda a: a.due_at)
    ahead = sorted((a for a in todo if a.due_at >= now), key=lambda a: a.due_at)
    return [(a, True) for a in late] + [(a, False) for a in ahead]


def format_clock(seconds: float) -> str:
    seconds = max(0, round(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class StudyView(BaseView):
    _loaded_for: tuple = ()

    def build(self) -> None:
        self.back_view = "DashboardView"
        self.is_teacher = False
        self.plans: list[StudyPlan] = []
        self.plans_problem = ""
        self.courses: list[Course] = []
        self.assignments: list[Assignment] = []
        self.submissions: list[Submission] = []
        self.study_sets: list[StudySet] = []
        self.sets_problem = ""
        self.item_progress: list[ItemProgress] = []
        self.study_assignments: list[StudyAssignment] = []
        self.study_submissions: list[StudySubmission] = []
        self.session_days: set[date] = set()
        self._intro: StudyIntro | None = None
        self._load_id = 0
        self._loading_since = 0.0
        self._reveal_after: str | None = None

        self.mode = "Focus"
        self.remaining = float(MODES["Focus"])
        self._deadline: float | None = None  # Countdown end time
        self._timer_after: str | None = None
        self.sessions: dict[date, int] = {}

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 10))
        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left")
        self.title_label = ui.title_label(titles, "Study")
        self.title_label.pack(anchor="w")
        self.stats_label = ui.split_label(titles)
        self.stats_label.pack(anchor="w")
        self.back_btn = ui.secondary_button(header, "Back", self._go_back, width=90)
        self.back_btn.pack(side="right", anchor="n")

        self.pencil = ui.loader(self, "Getting your desk ready")

        self.desk = ctk.CTkFrame(self, fg_color="transparent")
        self.desk.columnconfigure(0, weight=1)
        self.desk.rowconfigure(0, weight=1)
        self.main = ui.panel(self.desk, strokes=2)
        self.main.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))
        self.side = ui.panel(self.desk, width=SIDE_WIDTH)
        self.side.grid(row=0, column=1, sticky="ns")
        self.side.pack_propagate(False)

        tab_shell = ui.panel(self.main, radius=26)
        tab_shell.pack(anchor="w", padx=18, pady=(16, 10))
        self.tab_bar = TabBar(tab_shell, TABS, self._on_tab)
        self.tab_bar.pack(padx=(22, 16), pady=(10, 12))
        self.tab_area = ctk.CTkFrame(self.main, fg_color="transparent")
        self.tab_area.pack(fill="both", expand=True, padx=(20, 14), pady=(0, 16))
        self.tab_frames = {n: ctk.CTkFrame(self.tab_area, fg_color="transparent") for n in TABS}

        self._build_sets(self.tab_frames["Sets"])
        self._build_plans(self.tab_frames["Plans"])
        self.notes_board = NotesBoard(self.tab_frames["Notes"], self.app.notes_store,
                                      on_saved=self._fill_side)
        self.notes_board.pack(fill="both", expand=True)
        self._build_focus(self.tab_frames["Focus"])
        self.diagram_pad = DiagramPad(self.tab_frames["Diagrams"])
        self.diagram_pad.pack(fill="both", expand=True)
        self._build_side()
        self.tab_frames["Sets"].pack(fill="both", expand=True)

    # Sets tab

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
        # No textvariable, or CTk hides the placeholder
        self.search_entry = ctk.CTkEntry(
            top, width=260, height=38, corner_radius=config.RADIUS_FIELD,
            placeholder_text="Search your sets", font=config.FONT_BODY,
            fg_color=config.COLOR_SURFACE_ALT, border_color=config.COLOR_BORDER, border_width=1,
            text_color=config.COLOR_TEXT, placeholder_text_color=config.COLOR_TEXT_MUTED)
        self.search_entry.pack(side="right", anchor="n", padx=(0, 10))
        self.search_entry.bind("<KeyRelease>", lambda _e: self._fill_library(), add="+")

        # Stat chips
        tiles = self.stat_tiles = ctk.CTkFrame(tab, fg_color="transparent")
        tiles.pack(fill="x", pady=(0, 12))
        self.tile_values: dict[str, ctk.CTkLabel] = {}
        self.tile_notes: dict[str, ctk.CTkLabel] = {}
        for key, label in (("streak", "day streak"), ("due", "due for review"),
                           ("mastery", "terms mastered"), ("assigned", "assignments open")):
            tile = ctk.CTkFrame(tiles, fg_color=config.COLOR_SURFACE_ALT, corner_radius=16,
                                border_width=0, border_color=config.COLOR_BORDER)
            sketch(tile, width=1.2, hover=key == "due", hover_color=config.COLOR_ACCENT)
            tile.pack(side="left", padx=(0, 10), fill="x", expand=True)
            value = ctk.CTkLabel(tile, text="–", font=(config.FONT_SANS_BOLD, 24, "bold"),
                                 text_color=config.COLOR_ACCENT, anchor="w")
            value.pack(side="left", padx=(16, 8), pady=10)
            note = ctk.CTkLabel(tile, text=label, font=config.FONT_SMALL, anchor="w",
                                justify="left", text_color=config.COLOR_TEXT_MUTED,
                                wraplength=150)
            note.pack(side="left", padx=(0, 14))
            self.tile_values[key] = value
            self.tile_notes[key] = note
            if key == "due":
                for widget in (tile, value, note):
                    widget.configure(cursor="hand2")
                    widget.bind("<Button-1>", lambda _e: self.review_due(), add="+")

        self.sets_message = ui.error_label(tab, wraplength=620)
        self.sets_body = ui.scrollable(tab)
        self.sets_empty = ui.EmptyState(tab, config.GRAD_CAP_FILE, "+ Create", self.new_set)

        # Quick create tiles
        self.create_heading = self._section(self.sets_body, "Create from")
        self.create_row = ctk.CTkFrame(self.sets_body, fg_color="transparent")
        self.create_tiles: dict[str, ctk.CTkFrame] = {}
        for column, (source, mark, title, hint) in enumerate(CREATE_TILES):
            self.create_row.columnconfigure(column, weight=1, uniform="create")
            tile = self._create_tile(self.create_row, source, mark, title, hint)
            tile.grid(row=0, column=column, sticky="ew", padx=(0, 10))
            self.create_tiles[source] = tile

        self.jump_heading = self._section(self.sets_body, "Jump back in")
        self.jump_row = ctk.CTkFrame(self.sets_body, fg_color="transparent")
        self.assigned_heading = self._section(self.sets_body, "")
        self.assigned_list = ctk.CTkFrame(self.sets_body, fg_color="transparent")

        # Library and filters
        library = self.library_bar = ctk.CTkFrame(self.sets_body, fg_color="transparent")
        self._section(library, "Library").pack(side="left")
        self.filter_var = tk.StringVar(value=LIBRARY_FILTERS[0])
        self.filter_switch = ctk.CTkSegmentedButton(
            library, values=list(LIBRARY_FILTERS), variable=self.filter_var,
            command=lambda _v: self._fill_library(), font=config.FONT_SMALL, height=30,
            selected_color=FILTER_ON, selected_hover_color=FILTER_ON_HOVER,
            unselected_color=config.COLOR_SURFACE_ALT, unselected_hover_color=config.COLOR_HOVER,
            fg_color=config.COLOR_SURFACE_ALT, text_color=config.COLOR_TEXT,
            text_color_disabled=config.COLOR_TEXT_MUTED)
        self.filter_switch.pack(side="left", padx=(14, 0), pady=(6, 0))
        self.library_note = ctk.CTkLabel(self.sets_body, text="", font=config.FONT_SMALL,
                                         text_color=config.COLOR_TEXT_MUTED, anchor="w")
        self.mine_heading = ctk.CTkLabel(self.sets_body, text="Made by you",
                                         font=(config.FONT_SANS_BOLD, 13, "bold"),
                                         text_color=config.COLOR_TEXT_MUTED, anchor="w")
        self.mine_grid = ctk.CTkFrame(self.sets_body, fg_color="transparent")
        self.shared_heading = ctk.CTkLabel(self.sets_body, text="From your classes",
                                           font=(config.FONT_SANS_BOLD, 13, "bold"),
                                           text_color=config.COLOR_TEXT_MUTED, anchor="w")
        self.shared_grid = ctk.CTkFrame(self.sets_body, fg_color="transparent")
        for grid in (self.mine_grid, self.shared_grid):
            for column in range(LIBRARY_COLUMNS):
                grid.columnconfigure(column, weight=1, uniform="library")
        self.set_cards: dict[str, ctk.CTkFrame] = {}

    def _section(self, master, text: str) -> ctk.CTkLabel:
        return ctk.CTkLabel(master, text=text, font=config.FONT_CARD_TITLE,
                            text_color=config.COLOR_TEXT, anchor="w")

    def _create_tile(self, master, source: str, mark: str, title: str, hint: str) -> ctk.CTkFrame:
        tile = ctk.CTkFrame(master, fg_color=config.COLOR_SURFACE_ALT, corner_radius=16,
                            border_width=0, border_color=config.COLOR_BORDER, cursor="hand2")
        sketch(tile, width=1.2, hover=True, hover_color=config.COLOR_ACCENT)
        badge = ctk.CTkLabel(tile, text=mark, width=40, height=40, corner_radius=12,
                             fg_color=config.COLOR_ACCENT, text_color=config.COLOR_ON_ACCENT,
                             font=(config.FONT_SANS_BOLD, 18, "bold"))
        badge.pack(side="left", padx=(14, 10), pady=12)
        words = ctk.CTkFrame(tile, fg_color="transparent")
        words.pack(side="left", fill="x", expand=True, pady=10)
        labels = [
            ctk.CTkLabel(words, text=title, font=(config.FONT_SANS_BOLD, 14, "bold"),
                         text_color=config.COLOR_TEXT, anchor="w", height=18),
            ctk.CTkLabel(words, text=hint, font=config.FONT_SMALL, anchor="w",
                         text_color=config.COLOR_TEXT_MUTED, height=16),
        ]
        for label in labels:
            label.pack(anchor="w")
        for widget in (tile, badge, words, *labels):
            widget.bind("<Button-1>", lambda _e, s=source: self.new_set(s), add="+")
        return tile

    def new_set(self, source: str = "notes") -> None:
        create = self.app.views["CreateStudySetView"]
        create.open_for(back_view="StudyView", source="notes" if source == "manual" else source)
        if source == "manual":
            create._make_empty()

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

    # Count session toward streak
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

    # Sync progress from set page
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
        # Stat tiles
        streak = study_streak(self.session_days)
        due = due_for_review(self.item_progress, now)
        mastered, total = mastery_summary(self.study_sets, self.item_progress)
        open_assignments = [a for a in self.study_assignments
                            if assignment_status(a, self.submission_for(a.id), now) != "complete"]
        self.tile_values["streak"].configure(text=str(streak))
        self.tile_notes["streak"].configure(
            text="day streak" if streak != 1 else "day streak, keep it going")
        self.tile_values["due"].configure(text=str(len(due)),
                                          text_color=config.COLOR_ACCENT if due
                                          else config.COLOR_TEXT_MUTED)
        self.tile_values["mastery"].configure(
            text=f"{round(100 * mastered / total)}%" if total else "–")
        self.tile_notes["mastery"].configure(text=f"{mastered} of {total} terms mastered"
                                             if total else "terms mastered")
        if self.is_teacher:
            self.tile_values["assigned"].configure(text=str(len(self.study_assignments)))
            self.tile_notes["assigned"].configure(text="assignments made")
        else:
            self.tile_values["assigned"].configure(
                text=str(len(open_assignments)),
                text_color=config.COLOR_ERROR if any(
                    assignment_status(a, self.submission_for(a.id), now) == "overdue"
                    for a in open_assignments) else config.COLOR_ACCENT)
            self.tile_notes["assigned"].configure(text="assignments to finish")

        hour = datetime.now().hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        self.greeting_label.configure(text=f"Good {part}, {self.app.current_user or 'there'}")

        for frame in (self.assigned_list, self.jump_row):
            for child in frame.winfo_children():
                child.destroy()
        for widget in (self.create_heading, self.create_row, self.jump_heading, self.jump_row,
                       self.assigned_heading, self.assigned_list, self.library_bar,
                       self.library_note, self.mine_heading, self.mine_grid,
                       self.shared_heading, self.shared_grid):
            widget.pack_forget()
        self.set_cards = {}
        self.sets_message.configure(text=self.sets_problem)
        empty = "" if (self.study_sets or self.study_assignments or self.sets_problem) else (
            "No study sets yet. Paste your notes, open a Markdown file or name a topic, and "
            "you'll get flashcards, Learn mode and practice tests made from it.")
        ui.show_body(self.sets_body._parent_frame, self.sets_empty, empty, self.sets_message)
        if self.sets_problem and not self.study_sets:
            self.sets_body._parent_frame.pack_forget()
            return

        self.create_heading.pack(anchor="w")
        self.create_row.pack(fill="x", pady=(4, 16))
        recent = self._recent_sets()
        if recent:
            self.jump_heading.pack(anchor="w")
            self.jump_row.pack(fill="x", pady=(4, 16))
            for column in range(JUMP_LIMIT):
                self.jump_row.columnconfigure(column, weight=1, uniform="jump")
            for column, study_set in enumerate(recent):
                card = self._jump_card(self.jump_row, study_set, now)
                card.grid(row=0, column=column, sticky="ew", padx=(0, 10))

        if self.study_assignments:
            self.assigned_heading.configure(
                text="Your assignments" if self.is_teacher else "Assigned to you")
            self.assigned_heading.pack(anchor="w")
            self.assigned_list.pack(fill="x", pady=(4, 16))
            shown = self.study_assignments if self.is_teacher else sorted(
                self.study_assignments,
                key=lambda a: (assignment_status(a, self.submission_for(a.id), now) == "complete",
                               a.due_at))
            for a in shown[:8]:
                self._assignment_row(a, now)
        self.library_bar.pack(fill="x")
        self._fill_library()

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
        card = ctk.CTkFrame(master, fg_color=config.COLOR_SURFACE_ALT, corner_radius=16,
                            border_width=0, border_color=config.COLOR_BORDER, cursor="hand2")
        sketch(card, width=1.2, hover=True, hover_color=config.COLOR_ACCENT)
        share = set_mastery(study_set, self.item_progress)
        due = sum(1 for p in self.item_progress if p.set_id == study_set.id and p.is_due(now))
        widgets = [
            ctk.CTkLabel(card, text=study_set.title, font=(config.FONT_SANS_BOLD, 15, "bold"),
                         text_color=config.COLOR_TEXT, anchor="w", justify="left",
                         wraplength=220),
            ui.SplitLabel(card, text=f"{study_set.item_count} terms  |  {share * 100:.0f}% mastered",
                         font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED, anchor="w"),
        ]
        bar = ctk.CTkProgressBar(card, height=6, fg_color=config.COLOR_BG,
                                 progress_color=config.COLOR_ACCENT)
        bar.set(share)
        go = ctk.CTkLabel(card, text=f"Review {due} due  →" if due else "Continue  →",
                          font=(config.FONT_SANS_BOLD, 13, "bold"),
                          text_color=config.COLOR_ACCENT, anchor="w")
        widgets[0].pack(anchor="w", fill="x", padx=16, pady=(12, 0))
        widgets[1].pack(anchor="w", padx=16)
        bar.pack(fill="x", padx=16, pady=(8, 6))
        go.pack(anchor="w", padx=16, pady=(0, 12))
        mode = "flashcards" if due else ""
        for widget in (card, *widgets, bar, go):
            widget.bind("<Button-1>", lambda _e, s=study_set, m=mode: self.open_set(s, m),
                        add="+")
        return card

    # Filtered library grid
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
        if not self.library_bar.winfo_manager():
            return
        typed = self.search_entry.get().strip()
        query = typed.lower()
        chosen = self.filter_var.get()
        due_sets = {p.set_id for p in due_for_review(self.item_progress, now)}

        def keep(study_set: StudySet) -> bool:
            if query and query not in f"{study_set.title} {study_set.description}".lower():
                return False
            if chosen == "To review":
                return study_set.id in due_sets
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
                "Nothing here yet." if chosen != "To review" else "Nothing due for review.")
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
            for index, study_set in enumerate(sets):
                card = self._set_card(grid, study_set, now)
                row, column = divmod(index, LIBRARY_COLUMNS)
                card.grid(row=row, column=column, padx=(0, 10), pady=(0, 10), sticky="ew")
                self.set_cards[study_set.id] = card

    def _set_card(self, master, study_set: StudySet, now: datetime) -> ctk.CTkFrame:
        card = ctk.CTkFrame(master, height=LIBRARY_CARD_HEIGHT, fg_color=config.COLOR_SURFACE_ALT,
                            corner_radius=16, border_width=0, border_color=config.COLOR_BORDER,
                            cursor="hand2")
        sketch(card, width=1.2, hover=True, hover_color=config.COLOR_ACCENT)
        card.pack_propagate(False)
        due = sum(1 for p in self.item_progress if p.set_id == study_set.id and p.is_due(now))
        owner = "You" if study_set.owned_by(self._user_id()) else "Shared with your class"
        kind = SOURCE_KINDS.get(study_set.source_kind, "")
        tag = ctk.CTkLabel(card, text=f" {kind.upper()} " if kind else "", height=18,
                           corner_radius=6, fg_color=config.COLOR_BG if kind else "transparent",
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
        widgets[1].pack(anchor="w", padx=16)
        share = set_mastery(study_set, self.item_progress)
        bar = ctk.CTkProgressBar(card, height=6, fg_color=config.COLOR_BG,
                                 progress_color=config.COLOR_ACCENT)
        bar.set(share)
        bar.pack(side="bottom", fill="x", padx=16, pady=(0, 14))
        caption = ui.SplitLabel(
            card, text=f"{share * 100:.0f}% mastered" + (f"  |  {due} to review" if due else ""),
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
        row = ctk.CTkFrame(self.assigned_list, fg_color=config.COLOR_SURFACE_ALT,
                           corner_radius=14, border_width=0, border_color=STATUS_COLORS[status],
                           cursor="hand2")
        sketch(row, width=1.3, hover=True, hover_color=config.COLOR_ACCENT)
        row.pack(fill="x", pady=4)
        left = ctk.CTkFrame(row, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True, padx=16, pady=8)
        title = ctk.CTkLabel(left, text=a.title, font=(config.FONT_SANS_BOLD, 15, "bold"),
                             anchor="w", text_color=config.COLOR_TEXT)
        title.pack(anchor="w")
        detail = f"{a.course_title}  |  Due {format_due(a.due_at)}"
        if not self.is_teacher:
            detail += f"  |  {a.requirement_text()}"
        line = ui.SplitLabel(left, text=detail, font=config.FONT_SMALL, anchor="w",
                            justify="left", text_color=config.COLOR_TEXT_MUTED, wraplength=470)
        line.pack(anchor="w")
        chip_text = "Results →" if self.is_teacher else ASSIGNMENT_STATUSES[status]
        chip = ctk.CTkLabel(row, text=chip_text, font=(config.FONT_SANS_BOLD, 13, "bold"),
                            text_color=config.COLOR_ACCENT_SOFT if self.is_teacher
                            else STATUS_COLORS[status])
        chip.pack(side="right", padx=16)
        for widget in (row, left, title, line, chip):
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

    # Open most-due set
    def review_due(self) -> None:
        now = datetime.now().astimezone()
        counts = Counter(p.set_id for p in due_for_review(self.item_progress, now))
        if not counts:
            self.app.set_status("Nothing due for review right now.")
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

    # Plans tab

    def _build_plans(self, tab) -> None:
        bar = ctk.CTkFrame(tab, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 8))
        ui.heading_label(bar, "Your study plans").pack(side="left")
        self.new_plan_btn = ui.primary_button(bar, "New plan", self.new_plan)
        self.new_plan_btn.pack(side="right")
        self.plans_message = ui.error_label(tab, wraplength=600)
        self.plans_grid = ui.scrollable(tab)
        self.plans_empty = ui.EmptyState(tab, config.GRAD_CAP_FILE, "New plan", self.new_plan)
        self.plan_cards: dict[str, ctk.CTkFrame] = {}

    def new_plan(self) -> None:
        self.app.views["CreateStudyPlanView"].open_for(self.courses, back_view="StudyView")

    def _fill_plans(self) -> None:
        for child in self.plans_grid.winfo_children():
            child.destroy()
        self.plan_cards = {}
        self.plans_message.configure(text=self.plans_problem)
        empty = "" if self.plans or self.plans_problem else (
            "No study plans yet. Pick a test or project and its date, say what it covers, and "
            "you'll get a roadmap, flashcards, a practice test and Learn mode, all made from "
            "your course materials."
        )
        ui.show_body(self.plans_grid._parent_frame, self.plans_empty, empty, self.plans_message)
        if self.plans_problem and not self.plans:
            self.plans_grid._parent_frame.pack_forget()
        for index, plan in enumerate(self.plans):
            card = self._plan_card(plan)
            row, column = divmod(index, PLAN_COLUMNS)
            card.grid(row=row, column=column, padx=(0, config.PADDING),
                      pady=(0, config.PADDING), sticky="nw")
            self.plan_cards[plan.id or str(index)] = card

    def _plan_card(self, plan: StudyPlan) -> ctk.CTkFrame:
        width, height = PLAN_CARD_SIZE
        card = ctk.CTkFrame(self.plans_grid, width=width, height=height,
                            fg_color=config.COLOR_SURFACE_ALT,
                            corner_radius=config.RADIUS_CARD, border_width=0,
                            border_color=config.COLOR_BORDER, cursor="hand2")
        sketch(card, width=1.4, hover=True, hover_color=config.COLOR_ACCENT)
        card.pack_propagate(False)
        left = plan.days_left()
        tone = config.COLOR_ERROR if left < 0 else (
            config.COLOR_ACCENT if left <= 3 else config.COLOR_ACCENT_SOFT)
        kind = KINDS.get(plan.kind, "Test")
        meta = f"{kind}  |  {plan.course_title}" if plan.course_title else kind
        widgets = [
            ui.SplitLabel(card, text=meta, font=config.FONT_SMALL,
                         text_color=config.COLOR_TEXT_MUTED, anchor="w", height=16),
            ctk.CTkLabel(card, text=plan.title, font=config.FONT_CARD_TITLE,
                         text_color=config.COLOR_TEXT, anchor="w", justify="left",
                         wraplength=width - 36),
            ctk.CTkLabel(card, text=plan.due_text(), font=config.FONT_BODY, text_color=tone,
                         anchor="w", height=20),
        ]
        widgets[0].pack(anchor="w", padx=18, pady=(14, 0))
        widgets[1].pack(anchor="w", padx=18)
        widgets[2].pack(anchor="w", padx=18)
        bar = ctk.CTkProgressBar(card, height=6, fg_color=config.COLOR_SURFACE_ALT,
                                 progress_color=config.COLOR_ACCENT, width=width - 36)
        bar.set(plan.percent_done() / 100)
        bar.pack(side="bottom", anchor="w", padx=18, pady=(0, 16))
        widgets.append(bar)
        for widget in [card, *widgets]:
            widget.bind("<Button-1>", lambda _e, p=plan: self.open_plan(p), add="+")
        return card

    def open_plan(self, plan: StudyPlan, mode: str = "") -> None:
        self.app.views["StudyPlanView"].open_for(plan, back_view="StudyView", mode=mode)

    # Focus tab

    def _build_focus(self, tab) -> None:
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(0, weight=1)
        timer = self.timer_panel = ctk.CTkFrame(tab, fg_color="transparent")
        timer.grid(row=0, column=0, sticky="n", padx=(0, config.PADDING))
        ui.body_label(timer, "One thing at a time, then a short break.", muted=True,
                      font=config.FONT_SMALL).pack(anchor="w")
        self.ring = FocusRing(timer, size=200)
        self.ring.pack(pady=(8, 6))
        modes = ctk.CTkFrame(timer, fg_color="transparent")
        modes.pack(pady=(0, 6))
        self.mode_buttons = {}
        for name, seconds in MODES.items():
            button = ui.link_button(modes, f"{name} {seconds // 60}",
                                    lambda n=name: self.set_mode(n))
            button.pack(side="left", padx=4)
            self.mode_buttons[name] = button
        controls = ctk.CTkFrame(timer, fg_color="transparent")
        controls.pack(pady=(0, 6))
        self.start_btn = ui.primary_button(controls, "Start", self.toggle_timer, width=100)
        self.start_btn.pack(side="left", padx=(0, 8))
        self.reset_btn = ui.secondary_button(controls, "Reset", self.reset_timer, width=90)
        self.reset_btn.pack(side="left")
        self.sessions_label = ui.body_label(timer, muted=True, font=config.FONT_SMALL)
        self.sessions_label.pack(pady=(4, 0))

        work = self.up_next_panel = ui.panel(tab)
        work.grid(row=0, column=1, sticky="nsew")
        ui.heading_label(work, "Up next").pack(anchor="w", padx=18, pady=(10, 0))
        self.up_next_message = ui.body_label(work, muted=True, wraplength=380)
        self.up_next_message.pack(anchor="w", padx=18)
        self.up_next_list = ui.scrollable(work)
        self.up_next_buttons: dict[str, ctk.CTkFrame] = {}
        self.assigned_icon = ui.assignment_icon((24, 28))
        self.overdue_icon = ui.assignment_icon((24, 28), overdue=True)
        self._show_timer()

    # Side panel

    def _build_side(self) -> None:
        ctk.CTkLabel(self.side, text="Today", font=config.FONT_TITLE,
                     text_color=config.COLOR_TEXT).pack(anchor="w", padx=18, pady=(10, 0))
        self.next_due_label = ctk.CTkLabel(self.side, text="", font=config.FONT_BODY,
                                           text_color=config.COLOR_ACCENT_SOFT, anchor="w",
                                           justify="left", wraplength=SIDE_WIDTH - 40)
        self.next_due_label.pack(anchor="w", padx=18)
        self.side_list = ui.scrollable(self.side)
        self.side_list.pack(fill="both", expand=True, padx=(6, 4), pady=(6, 10))
        self.session_boxes: dict[tuple[str, int], ctk.CTkCheckBox] = {}

    def _fill_side(self) -> None:
        for child in self.side_list.winfo_children():
            child.destroy()
        self.session_boxes = {}
        today = date.today()
        running = [p for p in self.plans if p.due_date >= today]
        if running:
            soonest = min(running, key=lambda p: p.due_date)
            self.next_due_label.configure(text=f"{soonest.title}: {soonest.due_text().lower()}")
        else:
            self.next_due_label.configure(text="")

        def section(title: str, color: str = config.COLOR_TEXT) -> None:
            ctk.CTkLabel(self.side_list, text=title, font=config.FONT_CARD_TITLE,
                         text_color=color, anchor="w").pack(anchor="w", padx=6, pady=(6, 0))

        section("Due for review")
        now = datetime.now().astimezone()
        waiting = Counter(p.set_id for p in due_for_review(self.item_progress, now))
        by_id = {s.id: s for s in self.study_sets}
        shown = [(by_id[i], n) for i, n in waiting.most_common() if i in by_id]
        if not shown:
            ui.body_label(self.side_list, "All caught up. Cards come back here when it's time "
                          "to see them again." if self.study_sets else
                          "Make a study set and the cards to review show up here.",
                          muted=True, font=config.FONT_SMALL, wraplength=SIDE_WIDTH - 50).pack(
                anchor="w", padx=8)
        for study_set, count in shown[:SIDE_REVIEW_SETS]:
            row = ctk.CTkFrame(self.side_list, fg_color="transparent", corner_radius=10,
                               cursor="hand2")
            row.pack(fill="x", pady=1)
            labels = [
                ctk.CTkLabel(row, text=study_set.title, font=config.FONT_BODY, anchor="w",
                             text_color=config.COLOR_TEXT, height=20),
                ctk.CTkLabel(row, text=f"{count} card{'' if count == 1 else 's'} to review",
                             font=config.FONT_SMALL, anchor="w",
                             text_color=config.COLOR_ACCENT_SOFT, height=16),
            ]
            for label in labels:
                label.pack(anchor="w", padx=6)
            for widget in (row, *labels):
                widget.bind("<Button-1>", lambda _e, s=study_set: self.open_set(s, "flashcards"),
                            add="+")

        section("Study sessions")
        todays = sessions_between(self.plans, today, today)
        if not todays:
            ui.body_label(self.side_list, "Nothing planned today." if self.plans
                          else "Make a study plan and its sessions show up here.",
                          muted=True, font=config.FONT_SMALL, wraplength=SIDE_WIDTH - 50).pack(
                anchor="w", padx=8)
        for event in todays:
            self._session_row(event)
        missed = missed_sessions(self.plans, today)[:4]
        if missed:
            section("Catch up", config.COLOR_ERROR)
            for event in missed:
                self._session_row(event, with_date=True)

        section("Reminders")
        self.app.notes_store.use(self.app.current_user or "")
        coming = upcoming_reminders(self.app.notes_store.notes)[:SIDE_REMINDERS]
        if not coming:
            ui.body_label(self.side_list, "No reminders set. Add one to any note.", muted=True,
                          font=config.FONT_SMALL).pack(anchor="w", padx=8)
        for note in coming:
            row = ctk.CTkFrame(self.side_list, fg_color="transparent", corner_radius=10,
                               cursor="hand2")
            row.pack(fill="x", pady=1)
            labels = [
                ctk.CTkLabel(row, text=f"⏰ {note.label}", font=config.FONT_BODY, anchor="w",
                             text_color=config.COLOR_TEXT, height=20),
                ctk.CTkLabel(row, text=format_reminder(note.reminder), font=config.FONT_SMALL,
                             anchor="w", text_color=config.COLOR_ACCENT_SOFT, height=16),
            ]
            for label in labels:
                label.pack(anchor="w", padx=6)
            for widget in (row, *labels):
                widget.bind("<Button-1>", lambda _e: self.show_tab("Notes"), add="+")

    def _session_row(self, event, with_date: bool = False) -> None:
        plan, index, session = event.plan, event.index, event.session
        row = ctk.CTkFrame(self.side_list, fg_color="transparent")
        row.pack(fill="x", pady=2)
        var = ctk.BooleanVar(value=index in plan.done_sessions)
        box = ctk.CTkCheckBox(
            row, text="", variable=var, width=24, checkbox_width=20, checkbox_height=20,
            corner_radius=6, border_width=2, fg_color=config.COLOR_ACCENT,
            hover_color=config.COLOR_ACCENT_SOFT, border_color=config.COLOR_BORDER,
            checkmark_color=config.COLOR_ON_ACCENT,
            command=lambda: self.set_session_done(plan, index, var.get()),
        )
        box.pack(side="left", anchor="n", padx=(4, 6), pady=2)
        texts = ctk.CTkFrame(row, fg_color="transparent", cursor="hand2")
        texts.pack(side="left", fill="x", expand=True)
        when = f"{session.day:%a %b} {session.day.day}  |  " if with_date else ""
        labels = [
            ctk.CTkLabel(texts, text=plain(session.title), font=config.FONT_BODY, anchor="w",
                         justify="left", text_color=config.COLOR_TEXT, height=20,
                         wraplength=SIDE_WIDTH - 90),
            ui.SplitLabel(texts, text=f"{when}{plan.title}  |  {plan.minutes} min",
                         font=config.FONT_SMALL, anchor="w", text_color=config.COLOR_ACCENT_SOFT,
                         height=16),
        ]
        for label in labels:
            label.pack(anchor="w")
        for widget in (texts, *labels):
            widget.bind("<Button-1>", lambda _e: self.open_plan(plan, session.mode), add="+")
        self.session_boxes[(plan.id, index)] = box

    def set_session_done(self, plan: StudyPlan, index: int, done: bool) -> None:
        plan_view = self.app.views["StudyPlanView"]
        plan_view.plan = plan
        plan.set_session_done(index, done)
        plan_view.save_progress()
        self._fill_side()
        self._fill_plans()

    # Open and load

    def open_for(self, back_view: str, is_teacher: bool, tab: str = "") -> None:
        self.back_view = back_view
        self.is_teacher = is_teacher
        self._loaded_for = ()  # Fetch fresh from dashboard
        if tab:
            self.show_tab(tab)
        self.app.show_view("StudyView")

    def coach_key(self) -> str:
        # No tour while loading
        if self.pencil.winfo_manager() or self._intro is not None:
            return ""
        if self.current_tab == "Sets":
            return f"StudyView:{'teacher' if self.is_teacher else 'student'}"
        return "StudyView"

    def _session_key(self) -> tuple:
        session = self.app.session or {}
        return (self.app.current_user, session.get("access_token"))

    def on_show(self) -> None:
        self.app.set_status("Study")
        self.app.notes_store.use(self.app.current_user or "")
        self.notes_board.render()
        if self.desk.winfo_manager() and self._loaded_for == self._session_key():
            # Redraw on return
            self._sync_progress_from_set_page()
            self._fill_sets()
            self._fill_plans()
            self._fill_side()
            self._show_stats(open_work(self.assignments, self.submissions, self.is_teacher))
            return
        self._load()

    def reload(self) -> None:
        self._loaded_for = ()
        self._load()

    def show_tab(self, name: str) -> None:
        index = TABS.index(name)
        if self.tab_bar.selected != index:
            self.tab_bar.select(index)
        else:
            self._on_tab(index)

    @property
    def current_tab(self) -> str:
        return next((n for n, f in self.tab_frames.items() if f.winfo_manager()), "")

    def _on_tab(self, index: int) -> None:
        for frame in self.tab_frames.values():
            frame.pack_forget()
        shown = self.tab_frames[TABS[index]]
        shown.pack(fill="both", expand=True)
        if TABS[index] == "Notes":
            self.notes_board.render()  # Redraw for new reminders
        if self.app.current_view == "StudyView":
            self.app.animator.play_entrance(shown)
            self.app.set_status(f"Study: {TABS[index]}")
            self.app.refresh_chrome()  # Sets tab tour

    def _load(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        self._cancel_reveal()
        session = self.app.session
        self._loaded_for = self._session_key()
        if not session or session.get("offline"):
            self.plans, self.courses, self.assignments, self.submissions = [], [], [], []
            self._clear_sets()
            self.plans_problem = ("Log in with a real account to make study plans."
                                  if session else "Log in again to see your study plans.")
            self.sets_problem = ("Log in with a real account to make study sets."
                                 if session else "Log in again to see your study sets.")
            self._fill_all("Log in with a real account to see your work here."
                           if session else "Log in again to see your work.")
            self._reveal()
            return
        self.desk.pack_forget()
        self.pencil.show(expand=True, pady=(0, 60))
        self._loading_since = time.monotonic()
        token = session["access_token"]
        user_id = self._user_id()
        since = (datetime.now().astimezone() - timedelta(days=STREAK_DAYS)).isoformat()

        # Load study sets
        def sets_work(url: str, key: str) -> tuple:
            try:
                return (fetch_study_sets(url, key, token),
                        fetch_item_progress(url, key, token, user_id=user_id),
                        fetch_study_assignments(url, key, token),
                        fetch_study_submissions(url, key, token),
                        fetch_study_sessions(url, key, token, user_id, since), "")
            except SupabaseError as exc:
                return [], [], [], [], [], study_set_error_text(exc, "load your study sets")

        def work() -> tuple:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            try:
                plans, problem = fetch_study_plans(url, key, token), ""
            except SupabaseError as exc:
                plans, problem = [], study_error_text(exc, "load your study plans")
            return (plans, problem, fetch_courses(url, key, token),
                    fetch_assignments(url, key, token), fetch_all_submissions(url, key, token),
                    sets_work(url, key))

        self.app.run_in_background(
            work, lambda result, error: self._on_loaded(load_id, result, error)
        )

    def _on_loaded(self, load_id: int, result, error: SupabaseError | None) -> None:
        if load_id != self._load_id:
            return
        if error is not None or result is None:
            self.plans, self.courses, self.assignments, self.submissions = [], [], [], []
            self._clear_sets()
            self.plans_problem = study_error_text(error, "load your study plans")
            self.sets_problem = study_set_error_text(error, "load your study sets")
            self._fill_all(assignment_error_text(error, "see your work"))
            self.app.set_status("Could not load your work")
            self._loaded_for = ()
        else:
            plan_rows, self.plans_problem, course_rows, rows, submission_rows, sets = result
            self._take_sets(*sets)
            self.plans = []
            for row in plan_rows:
                try:
                    self.plans.append(StudyPlan.from_row(row))
                except (KeyError, ValueError, TypeError):
                    continue  # Skip damaged row
            self.courses = [Course.from_row(r) for r in course_rows]
            self.assignments = [Assignment.from_row(r) for r in rows]
            self.submissions = [Submission.from_row(r) for r in submission_rows]
            self._fill_all("")
        waited = (time.monotonic() - self._loading_since) * 1000
        if waited >= MIN_LOADING_MS:
            self._reveal()
        else:
            self._reveal_after = self.after(round(MIN_LOADING_MS - waited), self._reveal)

    def _clear_sets(self) -> None:
        self.study_sets, self.item_progress = [], []
        self.study_assignments, self.study_submissions = [], []
        self.session_days = set()

    def _take_sets(self, set_rows, progress_rows, assignment_rows, submission_rows,
                   session_rows, problem: str) -> None:
        def parse(rows, make) -> list:
            parsed = []
            for row in rows:
                try:
                    parsed.append(make(row))
                except (KeyError, ValueError, TypeError):
                    continue  # Skip damaged row
            return parsed

        self.sets_problem = problem
        self.study_sets = parse(set_rows, StudySet.from_row)
        self.item_progress = parse(progress_rows, ItemProgress.from_row)
        user_id = self._user_id()
        assignments = parse(assignment_rows, StudyAssignment.from_row)
        # Student's own assignments only
        self.study_assignments = assignments if self.is_teacher else [
            a for a in assignments if a.is_for(user_id)]
        self.study_submissions = parse(submission_rows, StudySubmission.from_row)
        self.session_days = set()
        for row in session_rows:
            stamp = row.get("started_at") or row.get("ended_at") if isinstance(row, dict) else None
            try:
                self.session_days.add(datetime.fromisoformat(
                    str(stamp).replace("Z", "+00:00")).astimezone().date())
            except ValueError:
                continue

    def _fill_all(self, work_message: str) -> None:
        self._fill_sets()
        self._fill_plans()
        self._fill_up_next(work_message)
        self._fill_side()

    def _cancel_reveal(self) -> None:
        if self._reveal_after is not None:
            self.after_cancel(self._reveal_after)
            self._reveal_after = None

    def _reveal(self) -> None:
        self._reveal_after = None
        self.pencil.hide()
        if not self.desk.winfo_manager():
            self.desk.pack(fill="both", expand=True)
        if self.app.current_view == "StudyView":
            if PLAY_INTRO and not getattr(self.app, "study_intro_played", False):
                self.app.study_intro_played = True  # Once per session
                self._intro = StudyIntro(self, on_done=self._intro_done)
                self._intro.play()
                return
            self.app.animator.play_entrance(self.desk)
            self.app.refresh_chrome()  # Tour after desk

    def _intro_done(self) -> None:
        self._intro = None
        if self.app.current_view == "StudyView":
            self.app.animator.play_entrance(self.desk)
            self.app.refresh_chrome()

    def _go_back(self) -> None:
        self._load_id += 1  # Drop pending loads
        self._cancel_reveal()
        if self.pencil.winfo_manager():
            self._loaded_for = ()  # Reload next time
        self.notes_board.save_now()
        self.app.show_view(self.back_view)

    # Work list

    def _fill_up_next(self, message: str) -> None:
        for child in self.up_next_list.winfo_children():
            child.destroy()
        self.up_next_buttons = {}
        items = [] if message else open_work(self.assignments, self.submissions, self.is_teacher)
        if not message and not items:
            message = ("Nothing due coming up. A good time to plan the next unit."
                       if self.is_teacher else "Nothing left to hand in. Nice work.")
        self.up_next_message.configure(text=message)
        # Hide empty scroll frame
        outer = self.up_next_list._parent_frame
        if items:
            outer.pack(fill="both", expand=True, padx=(8, 4), pady=(4, 10))
        else:
            outer.pack_forget()
        for assignment, late in items[:UP_NEXT_LIMIT]:
            self._add_row(assignment, late)
        self._show_stats(items)

    def _add_row(self, assignment: Assignment, late: bool) -> None:
        row = ctk.CTkFrame(self.up_next_list, fg_color="transparent", corner_radius=10)
        row.pack(fill="x", pady=2)
        icon = ctk.CTkLabel(row, text="", image=self.overdue_icon if late else self.assigned_icon)
        icon.pack(side="left", padx=(6, 12))
        texts = ctk.CTkFrame(row, fg_color="transparent")
        texts.pack(side="left", fill="x", expand=True)
        title = ctk.CTkLabel(texts, text=assignment.title, font=config.FONT_BODY, anchor="w",
                             text_color=config.COLOR_ERROR if late else config.COLOR_TEXT,
                             height=22)
        title.pack(anchor="w")
        due = assignment.due_at.astimezone()
        when = f"{'Was due' if late else 'Due'} {due:%a %b} {due.day}, {format_time(due)}"
        detail = ui.SEPARATOR.join(p for p in (assignment.course_title, when) if p)
        line = ui.SplitLabel(texts, text=detail, font=config.FONT_SMALL, anchor="w",
                            text_color=config.COLOR_TEXT_MUTED, height=16)
        line.pack(anchor="w")
        for widget in (row, icon, texts, title, line):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _e, a=assignment: self._open_assignment(a))
            widget.bind("<Enter>", lambda _e, r=row: r.configure(fg_color=config.COLOR_HOVER))
            widget.bind("<Leave>", lambda _e, r=row: r.configure(fg_color="transparent"))
        self.up_next_buttons[assignment.id] = row

    def _show_stats(self, items: list[tuple[Assignment, bool]]) -> None:
        today = date.today()
        week_end = datetime.now().astimezone() + timedelta(days=7)
        late = sum(1 for _a, overdue in items if overdue)
        this_week = sum(1 for a, overdue in items if not overdue and a.due_at <= week_end)
        sessions_today = len(sessions_between(self.plans, today, today))
        focus = self.sessions.get(today, 0)
        parts = [f"{this_week} due this week"]
        if late:
            parts.append(f"{late} overdue")
        streak = study_streak(self.session_days)
        if streak:
            parts.append(f"{streak} day streak")
        due = len(due_for_review(self.item_progress))
        if due:
            parts.append(f"{due} card{'' if due == 1 else 's'} to review")
        if self.plans:
            parts.append(f"{sessions_today} study session{'' if sessions_today == 1 else 's'} "
                         "today")
        parts.append(f"{focus} focus session{'' if focus == 1 else 's'} done")
        self.stats_label.configure(text=ui.SEPARATOR.join(parts))

    def _open_assignment(self, assignment: Assignment) -> None:
        course = next((c for c in self.courses if c.id == assignment.course_id), None) or Course(
            title=assignment.course_title, description="", id=assignment.course_id
        )
        self.app.views["AssignmentView"].open_for(
            assignment, course, self.is_teacher, back_view="StudyView"
        )

    # Timer

    def set_mode(self, mode: str) -> None:
        self._pause()
        self.mode = mode
        self.remaining = float(MODES[mode])
        self._show_timer()

    def toggle_timer(self) -> None:
        if self._deadline is None:
            self._deadline = time.monotonic() + self.remaining
            self._tick()
        else:
            self._pause()
        self._show_timer()

    def reset_timer(self) -> None:
        self.set_mode(self.mode)

    def _pause(self) -> None:
        if self._deadline is not None:
            self.remaining = max(0.0, self._deadline - time.monotonic())
            self._deadline = None
        if self._timer_after is not None:
            self.after_cancel(self._timer_after)
            self._timer_after = None

    def _tick(self) -> None:
        self._timer_after = None
        if self._deadline is None:
            return
        self.remaining = max(0.0, self._deadline - time.monotonic())
        if self.remaining <= 0:
            self._finish()
            return
        self._show_timer()
        # Wake after whole second
        self._timer_after = self.after(int((self.remaining % 1) * 1000) + 20, self._tick)

    def _finish(self) -> None:
        self._deadline = None
        if self.mode == "Focus":
            today = date.today()
            self.sessions[today] = self.sessions.get(today, 0) + 1
            self.app.set_status("Focus session done. Take a break.")
            next_mode = "Break"
        else:
            self.app.set_status("Break's over. Ready for another one?")
            next_mode = "Focus"
        self.bell()
        self.set_mode(next_mode)
        self._show_stats(open_work(self.assignments, self.submissions, self.is_teacher))

    def _show_timer(self) -> None:
        running = self._deadline is not None
        if running:
            caption = "focusing" if self.mode == "Focus" else "on a break"
        else:
            caption = "paused" if self.remaining < MODES[self.mode] else "ready"
        self.ring.set(self.remaining / MODES[self.mode], format_clock(self.remaining), caption)
        self.start_btn.configure(text="Pause" if running else "Start")
        for name, button in self.mode_buttons.items():
            button.configure(text_color=config.COLOR_ACCENT if name == self.mode
                             else config.COLOR_TEXT_MUTED)
        done = self.sessions.get(date.today(), 0)
        self.sessions_label.configure(
            text=f"{done} focus session{'' if done == 1 else 's'} today"
        )
