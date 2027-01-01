from copy import deepcopy
from datetime import date, timedelta

import customtkinter as ctk

from app import config
from app.mathtext import plain
from app.services import (
    SupabaseError, create_study_plan, delete_study_plan, generate_study_materials, save_study_materials,
    save_study_progress,
)
from app.study import MODES, PRACTICES, LevelStudy, StudyPlan, questions_request
from app.views.base_view import BaseView
from app.widgets import ui
from app.widgets.level_path import CURRENT, DONE, GOAL, LOCKED, Level, LevelPath
from app.widgets.markdown import Markdown
from app.widgets.sketch import SketchBar, TabBar, card_face, sketch
from app.widgets.study_modes import FlashcardDeck, LearnPanel, PracticeTest, ReadingPanel

ROADMAP_WIDTH = 350
PROGRESS_SAVE_MS = 800
DELETE_ARM_MS = 3000
SCROLL_MS = 520
CHEER_MS = 260  # After the page fades in
READING = "reading"
MODE_TITLES = {**MODES, READING: "Reading"}
MODE_MARKS = {"flashcards": "cards", "test": "clipboard", "learn": "bolt", READING: "letters"}


def study_error_text(error: SupabaseError | None, action: str = "do that") -> str:
    if error is None:
        return f"Couldn't {action}. Try again."
    if error.code in ("PGRST205", "42P01"):
        return ("Study plans need their table first. Run supabase/create_study_plans_table.sql "
                "in the Supabase SQL editor.")
    if error.status == 404 and "function" in str(error).lower():
        return ("The study engine isn't set up on the server yet. Deploy "
                "supabase/functions/study-engine (see the README).")
    if error.status == 401:
        return "Your login has expired. Log out and sign in again."
    # Supabase timeout codes
    if error.status in (504, 546):
        return "The study engine took too long. Try again in a minute."
    return str(error)


# Build study modes on open
class _Modes(dict):
    def __init__(self, make) -> None:
        super().__init__()
        self.make = make

    def __missing__(self, name: str):
        self[name] = widget = self.make(name)
        return widget


class StudyPlanView(BaseView):
    def build(self) -> None:
        self.plan: StudyPlan | None = None
        self.scope: StudyPlan | LevelStudy | None = None  # What the study modes show
        self.back_view = "StudyView"
        self.preview = False  # Teacher checking a class plan
        self.mode_widgets: dict[str, ctk.CTkFrame] = {}
        self.mode_names: list[str] = []
        self.tab_bar: TabBar | None = None
        self.session_vars: dict[int, ctk.BooleanVar] = {}
        self._save_after: str | None = None
        self._disarm_after: str | None = None

        self.current_level: int | None = None
        self._sections: list[tuple[str, str]] = []
        # Unsaved notice
        self.banner = ctk.CTkFrame(self, fg_color=config.COLOR_BLUE_MID, corner_radius=16)
        sketch(self.banner, width=1.3)
        self.banner_btn = ui.secondary_button(
            self.banner, "Save plan", lambda: self.plan and self.save_plan(self.plan), width=150)
        self.banner_btn.pack(side="right", padx=14, pady=10)
        self.banner_label = ui.body_label(self.banner, wraplength=640, anchor="w")
        self.banner_label.pack(side="left", padx=16, pady=10)

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True)

        # Path view, fills the window
        self.path_page = ctk.CTkFrame(self.body, fg_color="transparent")
        self.path_page.columnconfigure(0, weight=1)
        self.path_page.rowconfigure(1, weight=1)
        # Section sign, follows the scroll
        self.section_card = ctk.CTkFrame(self.path_page, fg_color=config.COLOR_BLUE_LIGHT,
                                         corner_radius=20, height=84)
        card_face(self.section_card)
        sketch(self.section_card, width=1.6, color=config.COLOR_ACCENT)
        self.section_card.grid(row=0, column=0, sticky="ew", padx=(0, config.PADDING),
                               pady=(0, 12))
        self.section_card.pack_propagate(False)
        self.back_btn = ui.secondary_button(self.section_card, "←", self._go_back, width=48)
        self.back_btn.pack(side="left", padx=(16, 14))
        words = ctk.CTkFrame(self.section_card, fg_color="transparent")
        words.pack(side="left", pady=8)
        self.section_title = ctk.CTkLabel(words, text="", font=config.FONT_HEADING, height=30,
                                          text_color=config.COLOR_TEXT, anchor="w")
        self.section_title.pack(anchor="w")
        self.section_detail = ui.SplitLabel(words, text="", font=config.FONT_SMALL, anchor="w",
                                            text_color=config.COLOR_ACCENT_SOFT)
        self.section_detail.pack(anchor="w")
        self.jump_btn = ui.secondary_button(self.section_card, "", self.jump_to_current, width=120)

        path_panel = ui.panel(self.path_page, strokes=2)
        path_panel.grid(row=1, column=0, sticky="nsew", padx=(0, config.PADDING))
        self.path_scroll = ui.scrollable(path_panel)
        self.path_scroll.pack(fill="both", expand=True, padx=8, pady=8)
        self.level_path = LevelPath(self.path_scroll, self.open_level)
        self.level_path.pack(fill="x")
        canvas = self.path_scroll._parent_canvas
        canvas.bind("<Configure>", lambda e: self.level_path.fit_height(e.height), add="+")
        self._shown_section: tuple | None = None
        self._jump_side = ""
        bar_set = self.path_scroll._scrollbar.set
        canvas.configure(yscrollcommand=lambda a, b: (bar_set(a, b), self._on_scroll()))

        self.roadmap_panel = ui.panel(self.path_page, width=ROADMAP_WIDTH)
        self.roadmap_panel.grid(row=0, column=1, rowspan=2, sticky="ns")
        self.roadmap_panel.pack_propagate(False)
        self.title_label = ctk.CTkLabel(
            self.roadmap_panel, text="Study plan", font=(config.FONT_HANDWRITTEN, 30),
            text_color=config.COLOR_TEXT, justify="left", anchor="w",
            wraplength=ROADMAP_WIDTH - 40)
        self.title_label.pack(anchor="w", padx=18, pady=(12, 0))
        self.subtitle_label = ui.split_label(self.roadmap_panel, font=config.FONT_SMALL)
        self.subtitle_label.pack(anchor="w", padx=18)
        self.course_label = ui.split_label(self.roadmap_panel, font=config.FONT_SMALL)
        self.course_label.pack(anchor="w", padx=18)
        self.roadmap_bar = SketchBar(self.roadmap_panel, height=10)
        self.roadmap_bar.pack(fill="x", padx=18, pady=(12, 0))
        self.roadmap_label = ui.body_label(self.roadmap_panel, muted=True, font=config.FONT_SMALL)
        self.roadmap_label.pack(anchor="w", padx=18)
        self.next_card = ctk.CTkFrame(self.roadmap_panel, fg_color=config.COLOR_BLUE_LIGHT,
                                      corner_radius=16)
        sketch(self.next_card, width=1.6, color=config.COLOR_ACCENT)
        self.next_card.pack(fill="x", padx=16, pady=(10, 6))
        self.next_kicker = ui.SplitLabel(self.next_card, text="", font=config.FONT_SMALL,
                                         text_color=config.COLOR_ACCENT, anchor="w")
        self.next_kicker.pack(anchor="w", padx=16, pady=(14, 2))
        self.next_title = ctk.CTkLabel(self.next_card, text="", anchor="w", justify="left",
                                       font=(config.FONT_SANS_BOLD, 16, "bold"), height=1,
                                       text_color=config.COLOR_TEXT,
                                       wraplength=ROADMAP_WIDTH - 80)
        self.next_title.pack(anchor="w", padx=16)
        self.next_tasks = ctk.CTkLabel(self.next_card, text="", anchor="w", justify="left",
                                       font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED,
                                       wraplength=ROADMAP_WIDTH - 80, height=1)
        self.next_tasks.pack(anchor="w", padx=16, pady=(6, 0))
        self.start_btn = ui.primary_button(self.next_card, "Start level", self._start_next)
        self.start_btn.pack(anchor="w", padx=16, pady=(10, 14))
        # Graphs shown as text
        self.summary_label = Markdown(self.roadmap_panel, font=config.FONT_SMALL,
                                      color=config.COLOR_TEXT_MUTED, pictures=False)
        self.delete_btn = ui.link_button(self.roadmap_panel, "Delete plan", self._on_delete,
                                         font=config.FONT_SMALL)
        self.delete_btn.pack(side="bottom", anchor="w", padx=12, pady=(0, 12))
        # Study any way, any time
        self.free_rows = ctk.CTkFrame(self.roadmap_panel, fg_color="transparent")
        self.free_rows.pack(side="bottom", fill="x", padx=16, pady=(4, 6))
        self.free_buttons: dict[str, ctk.CTkFrame] = {}
        self.free_row_height = 44
        ui.on_cramped(self.roadmap_panel, 580, self._squeeze_rows)
        self.summary_label.pack(anchor="w", fill="x", padx=18, pady=(4, 0))

        # Lesson view, one level
        self.modes_panel = ui.panel(self.body, strokes=2)
        lesson_bar = ctk.CTkFrame(self.modes_panel, fg_color="transparent")
        lesson_bar.pack(fill="x", padx=18, pady=(14, 0))
        self.path_btn = ui.secondary_button(lesson_bar, "←  Path", self._back_to_path, width=96)
        self.path_btn.pack(side="left")
        self.level_label = ui.SplitLabel(lesson_bar, text="", font=config.FONT_HEADING,
                                         text_color=config.COLOR_TEXT, anchor="w")
        self.level_label.pack(side="left", padx=14)
        self.finish_btn = ui.secondary_button(lesson_bar, "Mark level done", self._finish_level)
        self.tab_shell = ui.panel(self.modes_panel, radius=26)
        self.tab_shell.pack(anchor="w", padx=18, pady=(10, 8))
        self.mode_area = ctk.CTkFrame(self.modes_panel, fg_color="transparent")
        self.mode_area.pack(fill="both", expand=True, padx=20, pady=(0, 16))
        self.error_label = ui.error_label(self.modes_panel, font=config.FONT_SMALL)
        self.error_label.pack(anchor="w", padx=20, pady=(0, 8))
        self.path_page.pack(fill="both", expand=True)

    def open_for(self, plan: StudyPlan, back_view: str = "StudyView", mode: str = "",
                 level: int | None = None, preview: bool = False) -> None:
        self.plan = plan
        self.preview = preview
        self.back_view = back_view
        self._build_plan(mode)
        if level is not None:
            self.open_level(level)
        self.app.show_view("StudyPlanView")

    def on_show(self) -> None:
        if self.plan is not None:
            self.app.set_status(f"Studying {self.plan.title}")
            self._refresh_header()

    # Path and lessons fill window
    def show_header(self) -> bool:
        return False

    def _refresh_header(self) -> None:
        plan = self.plan
        assert plan is not None
        self.title_label.configure(text=plan.title)
        self.subtitle_label.configure(text=ui.SEPARATOR.join(
            (plan.due_text(), f"{plan.due_date:%a %b} {plan.due_date.day}")))
        source = "Preview" if self.preview else "From your teacher" if plan.class_plan_id else ""
        self.course_label.configure(text=ui.SEPARATOR.join(
            t for t in (source, plan.course_title, f"{plan.minutes} min a session") if t))
        # Only your own plans can go
        if self.preview or plan.class_plan_id:
            self.delete_btn.pack_forget()
        elif not self.delete_btn.winfo_manager():
            self.delete_btn.pack(side="bottom", anchor="w", padx=12, pady=(0, 12),
                                 before=self.free_rows)

    def _build_plan(self, mode: str) -> None:
        plan = self.plan
        assert plan is not None
        self._disarm()
        self.error_label.configure(text="")
        self._refresh_header()
        self._show_banner()
        self.summary_label.configure(text=plan.summary)
        self._fill_roadmap()

        self._clear_modes(plan)
        if self.tab_bar is not None:
            self.tab_bar.destroy()
        self.mode_names = [m for m in MODES if m in plan.open_modes]
        if plan.readings:
            self.mode_names.append(READING)
        labels = [MODE_TITLES[m] for m in self.mode_names]
        self.tab_bar = TabBar(self.tab_shell, labels, self._on_tab)
        self.tab_bar.pack(padx=(22, 16), pady=(12, 9))
        self._fill_free_rows()
        self._shown_section = None
        if mode in self.mode_names:
            self.show_mode(mode)
        else:
            self.show_path()
            self.after_idle(self._land)

    def _land(self) -> None:
        if self.plan is not None and self.level_path.levels:
            self.jump_to_current(slide=False)
            self.level_path.drop_in(self._next_level())

    def _clear_modes(self, scope: StudyPlan | LevelStudy) -> None:
        for widget in self.mode_widgets.values():
            widget.destroy()
        self.scope = scope
        self.mode_widgets = _Modes(self._make_mode)

    # Whole plan, or one level's own questions
    def _set_scope(self, level: int | None) -> None:
        if level is not None and isinstance(self.scope, LevelStudy) and self.scope.index == level:
            return
        scope = self.plan.study_level(level) if level is not None else None
        if (scope or self.plan) is not self.scope:
            self._clear_modes(scope or self.plan)

    def _studied(self) -> None:
        if isinstance(self.scope, LevelStudy):
            self.scope.share_learned()
        self._queue_save()

    def _make_mode(self, name: str) -> ctk.CTkFrame:
        if name not in self.mode_names:
            raise KeyError(name)
        area, plan, save = self.mode_area, self.scope, self._studied
        if name == READING:
            return ReadingPanel(area, self.plan, save)
        if name == "flashcards":
            return FlashcardDeck(area, plan, save)
        if name == "test":
            return PracticeTest(area, plan, save, on_new=self._new_questions)
        return LearnPanel(area, plan, save)

    def _squeeze_rows(self, short: bool) -> None:
        self.free_row_height = 34 if short else 44
        for row in self.free_buttons.values():
            row.configure(height=self.free_row_height)

    def _fill_free_rows(self) -> None:
        for child in self.free_rows.winfo_children():
            child.destroy()
        self.free_buttons: dict[str, ctk.CTkFrame] = {}
        plan = self.plan
        counts = {"flashcards": f"{len(plan.flashcards)} cards",
                  "test": f"{len(plan.questions)} questions",
                  "learn": f"{len(plan.flashcards)} to master",
                  READING: plan.readings[0].title if plan.readings else ""}
        ui.body_label(self.free_rows, "Pick a study mode", muted=True,
                      font=config.FONT_SMALL).pack(anchor="w", padx=4, pady=(0, 4))
        for name in self.mode_names:
            row = ctk.CTkFrame(self.free_rows, fg_color=config.COLOR_BLUE, corner_radius=14,
                               height=self.free_row_height, cursor="hand2")
            card_face(row)
            sketch(row, width=1.2, hover=True, hover_color=config.COLOR_PURPLE)
            row.pack(fill="x", pady=3)
            row.pack_propagate(False)
            mark = ui.icon_mark(row, MODE_MARKS[name], size=20, color=config.COLOR_ACCENT)
            mark.pack(side="left", padx=(12, 8))
            title = ui.body_label(row, MODE_TITLES[name], height=20)
            title.pack(side="left")
            count = ui.body_label(row, ui.clip(counts[name], 18), muted=True, height=16,
                                  font=config.FONT_SMALL)
            count.pack(side="right", padx=(0, 14))
            for widget in (row, mark, title, count):
                widget.bind("<Button-1>", lambda _e, n=name: self._study(n), add="+")
            self.free_buttons[name] = row

    def _study(self, name: str) -> None:
        def show() -> None:
            self.current_level = None
            self._set_scope(None)
            self.show_mode(name)
        self.app.animator.swap(show)

    def _on_tab(self, index: int) -> None:
        self.app.animator.swap(lambda: self.show_mode(self.mode_names[index]))

    def _back_to_path(self) -> None:
        self.app.animator.swap(self.show_path)

    def show_path(self) -> None:
        self.current_level = None
        self.modes_panel.pack_forget()
        if not self.path_page.winfo_manager():
            self.path_page.pack(fill="both", expand=True)
        self._fill_roadmap()

    # Level scrolled to the middle
    def jump_to_current(self, slide: bool = True) -> None:
        canvas = self.path_scroll._parent_canvas
        if self.plan is None or not self.level_path.levels:
            return
        self.update_idletasks()
        total = max(1, self.path_scroll.winfo_reqheight())
        _x, y = self.level_path.center(self._next_level())
        target = max(0.0, min(1.0, (y - canvas.winfo_height() / 2) / total))
        start = canvas.yview()[0]
        if not slide:
            canvas.yview_moveto(target)
            return
        self.app.animator.tween(
            SCROLL_MS, lambda t: canvas.yview("moveto", start + (target - start) * t),
            key="path-scroll")

    # Name the section on screen
    def _on_scroll(self) -> None:
        plan, path = self.plan, self.level_path
        if plan is None or not path.levels or not path._tops:
            return
        canvas = self.path_scroll._parent_canvas
        top = canvas.yview()[0] * max(1, self.path_scroll.winfo_reqheight())
        height = canvas.winfo_height()
        passed = [i for i, y in path.gates if y <= top + height * 0.25]
        section = self._sections[sum(1 for i in passed)] if self._sections else None
        if section and section != self._shown_section:
            self._shown_section = section
            self.section_title.configure(text=section[0])
            self.section_detail.configure(text=section[1])
        _x, y = path.center(self._next_level())
        side = "up" if y < top else "down" if y > top + height else ""
        if side != self._jump_side:
            self._jump_side = side
            if side:
                self.jump_btn.configure(text=f"{'↑' if side == 'up' else '↓'}  Your level")
                self.jump_btn.pack(side="right", padx=16)
            else:
                self.jump_btn.pack_forget()

    def open_level(self, index: int) -> None:
        self.app.animator.swap(lambda: self._open_level(index))

    def _open_level(self, index: int) -> None:
        plan = self.plan
        if plan is None:
            return
        self.current_level = index
        self._set_scope(index if index < len(plan.sessions) else None)
        if index >= len(plan.sessions):
            # Goal level, final practice test
            mode = "test" if "test" in self.mode_names else self.mode_names[0]
            self.show_mode(mode)
            self.level_label.configure(text=f"Mastery check  |  {MODES[mode]}")
            return
        session = plan.sessions[index]
        # Mode picked for the level
        mode = session.mode if session.mode in self.mode_names else self.mode_names[0]
        self.show_mode(mode)
        title = plain(session.title)
        parts = [f"Level {index + 1}", MODES[mode]]
        # Skip titles that only number
        if title and title != parts[0]:
            parts.append(title)
        self.level_label.configure(text="  |  ".join(parts))

    def _start_next(self) -> None:
        if self.plan is not None:
            self.open_level(self._next_level())

    def _finish_level(self) -> None:
        if self.current_level is not None and self.plan is not None \
                and self.current_level < len(self.plan.sessions):
            level = self.current_level
            self.set_session_done(level, True)
            self._back_to_path()
            self.after(CHEER_MS, lambda: self.level_path.celebrate(level))
            self.after(CHEER_MS + 900, self.jump_to_current)
            return
        self._back_to_path()

    def _next_level(self) -> int:
        plan = self.plan
        assert plan is not None
        done = plan.done_sessions
        return next((i for i in range(len(plan.sessions)) if i not in done), len(plan.sessions))

    def show_mode(self, name: str) -> None:
        for widget in self.mode_widgets.values():
            widget.pack_forget()
        if name not in self.mode_names:
            return
        # Switch to the lesson view
        if not self.modes_panel.winfo_manager():
            self.path_page.pack_forget()
            self.modes_panel.pack(fill="both", expand=True)
        # Tabs only outside levels
        if self.current_level is None:
            self.level_label.configure(text=MODE_TITLES[name])
            if not self.tab_shell.winfo_manager():
                self.tab_shell.pack(anchor="w", padx=18, pady=(10, 8), before=self.mode_area)
        else:
            self.tab_shell.pack_forget()
        if self.current_level is not None and self.current_level < len(self.plan.sessions):
            self.finish_btn.pack(side="right")
        else:
            self.finish_btn.pack_forget()
        if self.tab_bar is not None:
            self.tab_bar.select(self.mode_names.index(name), notify=False)
        shown = self.mode_widgets[name]
        shown.pack(fill="both", expand=True)

    @property
    def current_mode(self) -> str:
        return next((n for n, w in self.mode_widgets.items() if w.winfo_manager()), "")

    def _fill_roadmap(self) -> None:
        plan = self.plan
        assert plan is not None
        done = plan.done_sessions
        self.session_vars = {i: ctk.BooleanVar(value=i in done) for i in range(len(plan.sessions))}
        upcoming = self._next_level()
        levels, self._sections = [], []
        firsts = {}
        for title, first, last, members in self._path_sections():
            finished = sum(1 for i in members if i in done)
            sign = (title, f"{first:%b} {first.day} to {last:%b} {last.day}  |  "
                           f"{finished} of {len(members)} levels done")
            self._sections.append(sign)
            firsts[members[0]] = sign
        for index, session in enumerate(plan.sessions):
            state = DONE if index in done else CURRENT if index == upcoming else LOCKED
            when = "Today" if session.day == date.today() else f"{session.day:%a %b} {session.day.day}"
            levels.append(Level(plain(session.title) or f"Level {index + 1}",
                                f"{PRACTICES[session.practice]}  |  {when}",
                                session.mode, state, firsts.get(index) if index else None,
                                session.practice))
        finish = ("Finish line", f"{'Test' if plan.kind == 'test' else 'Due'}  |  "
                                 f"{plan.due_date:%a %b} {plan.due_date.day}")
        levels.append(Level("100% mastery", "Mastery check", "test", GOAL,
                            finish if len(self._sections) > 1 else None))
        if len(self._sections) > 1:
            self._sections.append(finish)
        self._shown_section = None
        self.level_path.set_levels(levels)
        self._on_scroll()
        self._show_roadmap_progress()

    # One per topic, or per week in older plans
    def _path_sections(self) -> list[tuple[str, date, date, list[int]]]:
        plan, groups = self.plan, {}
        start = plan.sessions[0].day if plan.sessions else plan.start_date
        for index, session in enumerate(plan.sessions):
            key = session.section or (session.day - start).days // 7
            groups.setdefault(key, []).append(index)
        found = []
        for number, (key, members) in enumerate(groups.items(), start=1):
            if isinstance(key, str):
                first, last = plan.sessions[members[0]].day, plan.sessions[members[-1]].day
                found.append((f"Section {number}: {plain(key)}", first, last, members))
            else:
                first = start + timedelta(days=7 * key)
                found.append((f"Week {number}", first,
                              min(first + timedelta(days=6), plan.due_date), members))
        return found

    def _show_roadmap_progress(self) -> None:
        plan = self.plan
        assert plan is not None
        percent = plan.percent_done()
        self.roadmap_bar.set(percent / 100)
        done = len(plan.done_sessions)
        self.roadmap_label.configure(
            text=f"{done} of {len(plan.sessions)} levels done ({percent}%)"
        )
        upcoming = self._next_level()
        if upcoming < len(plan.sessions):
            session = plan.sessions[upcoming]
            self.next_kicker.configure(text=f"LEVEL {upcoming + 1} OF {len(plan.sessions)}  |  "
                                            f"{MODES.get(session.mode, '').upper()}")
            self.next_title.configure(text=plain(session.title) or MODES.get(session.mode, ""))
            self.next_tasks.configure(text="\n".join(f"•  {plain(t)}" for t in session.tasks)
                                      or plain(session.focus))
            self.start_btn.configure(text="Start level")
        else:
            self.next_kicker.configure(text="EVERY LEVEL DONE")
            self.next_title.configure(text="Take the mastery check")
            self.next_tasks.configure(text="A practice test across the whole plan."
                                      if "test" in plan.open_modes else "Answer all your cards "
                                                                        "from memory.")
            self.start_btn.configure(text="Start check")

    def set_session_done(self, index: int, done: bool) -> None:
        if self.plan is None:
            return
        self.plan.set_session_done(index, done)
        if index in self.session_vars and self.session_vars[index].get() != done:
            self.session_vars[index].set(done)
        self._fill_roadmap()
        self._queue_save()

    def _show_banner(self) -> None:
        plan = self.plan
        self.banner.pack_forget()
        if plan is None or not plan.save_problem:
            return
        self.banner_label.configure(text=f"This plan isn't saved yet. {plan.save_problem}")
        ui.set_enabled(self.banner_btn, not plan.saving)
        self.banner.pack(fill="x", pady=(0, 12), before=self.body)

    def save_plan(self, plan: StudyPlan) -> None:
        session = self.app.session
        if not session or session.get("offline") or plan.saving or plan.dropped:
            return
        plan.saving = True
        token, plan_id = session["access_token"], plan.id
        materials, progress = dict(plan.materials), deepcopy(plan.progress)
        row = {**plan.to_row(materials), "progress": progress}
        url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY

        def work() -> str:
            if not plan_id:
                return str(create_study_plan(url, key, token, row)["id"])
            save_study_materials(url, key, token, plan_id, materials)
            save_study_progress(url, key, token, plan_id, progress)
            return plan_id

        def done(saved_id: str | None, error: SupabaseError | None) -> None:
            plan.saving = False
            plan.save_problem = "" if error is None else study_error_text(error, "save this plan")
            if error is None:
                plan.id = saved_id or ""
                if plan.dropped:
                    self.remove_saved(plan)
                    return
                # more changes came in while this save was running
                if plan.materials != materials or plan.progress != progress:
                    self.save_plan(plan)
            if self.plan is plan:
                self._show_banner()

        self.app.run_in_background(work, done)

    # Quietly delete a cancelled plan
    def remove_saved(self, plan: StudyPlan) -> None:
        session = self.app.session
        if not session or not plan.id:
            return
        token = session["access_token"]
        self.app.run_in_background(
            lambda: delete_study_plan(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                      plan.id),
            lambda _r, _error: None,
        )

    def _queue_save(self) -> None:
        if self._save_after is not None:
            self.after_cancel(self._save_after)
        self._save_after = self.after(PROGRESS_SAVE_MS, self.save_progress)

    def save_progress(self) -> None:
        self._save_after = None
        plan = self.plan
        session = self.app.session
        if plan is None or not plan.id or not session or session.get("offline"):
            return
        token = session["access_token"]
        plan_id, progress = plan.id, deepcopy(plan.progress)

        def done(_result, error: SupabaseError | None) -> None:
            if error is not None:
                self.error_label.configure(text=study_error_text(error, "save your progress"))
            else:
                self.error_label.configure(text="")

        self.app.run_in_background(
            lambda: save_study_progress(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                        plan_id, progress),
            done,
        )

    def _go_back(self) -> None:
        if self._save_after is not None:
            self.save_progress()
        self.app.show_view(self.back_view)

    def _new_questions(self, missed: list) -> None:
        plan, scope = self.plan, self.scope
        session = self.app.session
        test = self.mode_widgets.get("test")
        if plan is None or test is None:
            return
        if not session or session.get("offline"):
            test.new_questions_ready("Log in with a real account to get new questions.")
            return
        token = session["access_token"]
        request = questions_request(scope, missed)

        def done(result, error: SupabaseError | None) -> None:
            if self.scope is not scope or not test.winfo_exists():
                return
            if error is not None:
                test.new_questions_ready(study_error_text(error, "write new questions"))
                return
            if not scope.replace_questions((result or {}).get("practice_test") or []):
                test.new_questions_ready("The engine didn't send usable questions. Try again.")
                return
            # Drop best from old test
            scope.progress.pop("best", None)
            self._queue_save()
            test.new_questions_ready()
            if plan.id:
                materials = dict(plan.materials)
                self.app.run_in_background(
                    lambda: save_study_materials(config.SUPABASE_URL, config.SUPABASE_ANON_KEY,
                                                 token, plan.id, materials),
                    lambda _r, err: err is not None and self.error_label.configure(
                        text=study_error_text(err, "save the new questions")),
                )

        self.app.run_in_background(
            lambda: generate_study_materials(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                             request),
            done,
        )

    def _disarm(self) -> None:
        if self._disarm_after is not None:
            self.after_cancel(self._disarm_after)
            self._disarm_after = None
        self.delete_btn.configure(text="Delete plan", text_color=config.COLOR_TEXT_MUTED)

    def _on_delete(self) -> None:
        if self._disarm_after is None:
            self.delete_btn.configure(text="Click again to delete", text_color=config.COLOR_ERROR)
            self._disarm_after = self.after(DELETE_ARM_MS, self._disarm)
            return
        self._disarm()
        plan = self.plan
        session = self.app.session
        if plan is None or not session:
            return
        if not plan.id or session.get("offline"):
            self._deleted(plan, None)
            return
        token = session["access_token"]
        self.app.run_in_background(
            lambda: delete_study_plan(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                      plan.id),
            lambda _r, error: self._deleted(plan, error),
        )

    def _deleted(self, plan: StudyPlan, error: SupabaseError | None) -> None:
        if error is not None:
            self.error_label.configure(text=study_error_text(error, "delete this plan"))
            return
        plan.dropped = True
        study = self.app.views["StudyView"]
        study.plans = [p for p in study.plans if p is not plan and (not p.id or p.id != plan.id)]
        self.app.set_status(f"Deleted {plan.title}")
        self._save_after = None
        self.app.show_view(self.back_view)
