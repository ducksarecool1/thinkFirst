import time
from collections.abc import Callable
from datetime import timedelta

import customtkinter as ctk

from app import config
from app.mathtext import plain
from app.services import (
    SupabaseError, create_practice_test, create_study_items, delete_study_item,
    delete_study_set, fetch_item_progress, fetch_study_items, fetch_test_attempts,
    log_study_session, publish_study_set, save_item_progress, save_test_attempt,
    sync_study_assignment, unpublish_study_set, update_study_item,
)
from app.services.at_once import at_once
from app.study_sets import (
    MASTERY_LABELS, MODES, ItemProgress, QuestionResult, StudyAssignment, StudyItem, StudySet,
    TestQuestion, assignment_status, ASSIGNMENT_STATUSES, item_problem, missed_item_ids,
    now_utc, questions_from_engine, test_score, weak_topics,
)
from app.assignments import format_due
from app.views.base_view import BaseView
from app.views.study_common import (
    TEST_STAGES, engine_ready, run_engine, stage_detail, study_set_error_text,
)
from app.widgets import ui
from app.widgets.set_modes import MasteryBar, SetFlashcards, SetLearn, SetTest
from app.widgets.sketch import TabBar, sketch
from app.widgets.rich_text import RichText
from app.widgets.stage_loader import StageLoader

TERMS_WIDTH = 340
SAVE_MS = 700
DELETE_ARM_MS = 3000
MODE_NAMES = list(MODES)


# Build mode widgets on lookup
class LazyModes(dict):

    def __init__(self, factories: dict) -> None:
        super().__init__()
        self.factories = factories

    def __missing__(self, name: str):
        widget = self[name] = self.factories[name]()
        return widget


class StudySetView(BaseView):
    def build(self) -> None:
        self.study_set: StudySet | None = None
        self.items: list[StudyItem] = []
        self.progress: dict[str, ItemProgress] = {}
        self.assignments: list[StudyAssignment] = []
        self.last_score: float | None = None
        self.back_view = "StudyView"
        self.mode = "flashcards"
        self.modes: dict[str, ctk.CTkFrame] = {}
        self._dirty: dict[str, ItemProgress] = {}
        self._save_after: str | None = None
        self._load_id = 0
        self._editing_id: str | None = None
        self._armed: dict[str, str] = {}
        self._pending_test: tuple | None = None
        self._test_job = 0

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 8))
        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left", fill="x", expand=True)
        self.title_label = ui.title_label(titles, "Study set")
        self.title_label.pack(anchor="w")
        # Subtitle state, not shown
        self.subtitle_label = ui.split_label(titles)
        self.back_btn = ui.secondary_button(header, "Back", self._go_back, width=90)
        self.back_btn.pack(side="right", anchor="n")
        self.delete_btn = ui.secondary_button(header, "Delete set", self._on_delete, width=110)
        self.results_btn = ui.secondary_button(header, "Results", self._open_results, width=100)
        self.assign_btn = ui.primary_button(header, "Assign", self._open_assign, width=100)

        self.pencil = ui.loader(self, "Opening your set")

        body = self.body = ctk.CTkFrame(self, fg_color="transparent")
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        terms = self.terms_panel = ui.panel(body, width=TERMS_WIDTH)
        terms.grid(row=0, column=0, sticky="ns", padx=(0, config.PADDING))
        terms.pack_propagate(False)
        top = ctk.CTkFrame(terms, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(10, 0))
        self.terms_heading = ui.heading_label(top, "Terms")
        self.terms_heading.pack(side="left")
        self.add_btn = ui.link_button(top, "+ Add a term", self.add_term)
        self.mastery_bar = MasteryBar(terms, height=8)
        self.mastery_bar.pack(fill="x", padx=18, pady=(6, 0))
        self.mastery_label = ui.split_label(terms, font=config.FONT_SMALL)
        self.mastery_label.pack(anchor="w", padx=18)
        self.publish_panel = ctk.CTkFrame(terms, fg_color="transparent")
        ui.body_label(self.publish_panel, "Shared with", font=config.FONT_SMALL,
                      muted=True).pack(anchor="w")
        self.publish_list = ctk.CTkFrame(self.publish_panel, fg_color="transparent")
        self.publish_list.pack(fill="x")
        self.publish_boxes: dict[str, ctk.CTkCheckBox] = {}
        self.terms_list = ui.scrollable(terms)
        self.terms_list.pack(fill="both", expand=True, padx=8, pady=(6, 12))
        self.term_rows: dict[str, ctk.CTkFrame] = {}

        right = self.modes_panel = ui.panel(body, strokes=2)
        right.grid(row=0, column=1, sticky="nsew")
        self.assignment_banner = ctk.CTkFrame(right, fg_color="transparent",
                                              corner_radius=14, border_width=0,
                                              border_color=config.COLOR_ACCENT)
        sketch(self.assignment_banner, width=1.4, color=config.COLOR_ACCENT)
        self.banner_title = ui.SplitLabel(self.assignment_banner, text="",
                                         font=(config.FONT_SANS_BOLD, 14, "bold"),
                                         text_color=config.COLOR_ACCENT_SOFT, anchor="w")
        self.banner_title.pack(anchor="w", padx=16, pady=(10, 0))
        self.banner_text = ui.body_label(self.assignment_banner, "", font=config.FONT_SMALL,
                                         wraplength=560)
        self.banner_text.pack(anchor="w", padx=16, pady=(0, 10))
        ui.wrap_to(self.banner_text, self.assignment_banner, 40)
        ui.on_cramped(right, 440, self._squeeze_banner)
        tab_shell = self.tab_shell = ui.panel(right, radius=26)
        tab_shell.pack(anchor="w", padx=18, pady=(14, 8))
        self.tab_bar = TabBar(tab_shell, [MODES[m] for m in MODE_NAMES], self._on_tab)
        self.tab_bar.pack(padx=(22, 16), pady=(12, 9))
        self.mode_area = ctk.CTkFrame(right, fg_color="transparent")
        self.mode_area.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        self.test_loader = StageLoader(self.mode_area, TEST_STAGES, on_retry=self._retry_test,
                                       on_back=self._cancel_test)
        self.error_label = ui.error_label(right, font=config.FONT_SMALL, wraplength=600)
        self.error_label.pack(anchor="w", padx=20, pady=(0, 8))

        # Route keys to mode
        self.app.bind("<KeyPress>", self._on_key, add="+")

    # SetHost methods

    @property
    def can_edit(self) -> bool:
        return self.study_set is not None and self.study_set.owned_by(self._user_id())

    @property
    def ai_available(self) -> bool:
        return engine_ready(self.app)

    def _user_id(self) -> str:
        return (self.app.session or {}).get("user", {}).get("id", "")

    def _online(self) -> bool:
        session = self.app.session or {}
        return bool(session.get("access_token")) and not session.get("offline")

    def save_progress(self, progress: list[ItemProgress]) -> None:
        for p in progress:
            self._dirty[p.item_id] = p
        self._show_mastery()
        self._refresh_term_marks()
        if self._save_after is not None:
            self.after_cancel(self._save_after)
        self._save_after = self.after(SAVE_MS, self.flush)

    def flush(self, then: Callable[[], None] | None = None) -> None:
        if self._save_after is not None:
            self.after_cancel(self._save_after)
        self._save_after = None
        rows = [p.to_row(self._user_id()) for p in self._dirty.values() if p.item_id]
        self._dirty = {}
        if not rows or not self._online():
            if then:
                then()
            return
        token = self.app.session["access_token"]

        def done(_r, error: SupabaseError | None) -> None:
            if error is not None:
                self.error_label.configure(text=study_set_error_text(error, "save your progress"))
            if then:
                then()

        self.app.run_in_background(
            lambda: save_item_progress(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                       rows), done)

    def record_session(self, mode: str, answered: int, correct: int) -> None:
        study_set = self.study_set
        if study_set is None or not answered or not self._online():
            return
        token = self.app.session["access_token"]
        now = now_utc()
        row = {"set_id": int(study_set.id) if study_set.id.isdigit() else study_set.id,
               "mode": mode, "answered": answered, "correct": min(correct, answered),
               "started_at": now.isoformat(), "ended_at": now.isoformat()}
        study = self.app.views["StudyView"]
        study.note_session(study_set.id, mode, answered, correct)
        # Order matters, save before sync
        self.flush(lambda: self.app.run_in_background(
            lambda: log_study_session(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, row),
            lambda _r, _e: self.sync_assignments()))

    # Recheck student assignments
    def sync_assignments(self) -> None:
        study_set = self.study_set
        if study_set is None or not self._online() or self.app.views["StudyView"].is_teacher:
            return
        mine = [a for a in self.assignments if a.set_id == study_set.id and
                a.is_for(self._user_id())]
        if not mine:
            return
        token = self.app.session["access_token"]

        def work() -> list[dict]:
            return [sync_study_assignment(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                          a.id) for a in mine]

        def done(rows, error: SupabaseError | None) -> None:
            if error is None and rows:
                self.app.views["StudyView"].update_submissions(rows)
                self._show_banner()

        self.app.run_in_background(work, done)

    def edit_item(self, item: StudyItem, term: str, definition: str,
                  done: Callable[[str], None]) -> None:
        problem = item_problem(term, definition)
        if problem:
            done(problem)
            return
        if not self._online() or not item.id:
            item.term, item.definition = term, definition
            done("")
            self._fill_terms()
            return
        token = self.app.session["access_token"]

        def saved(row, error: SupabaseError | None) -> None:
            if error is not None:
                done(study_set_error_text(error, "edit this term"))
                return
            item.term, item.definition = row["term"], row["definition"]
            done("")
            self._fill_terms()
            self.app.set_status("Term saved")

        self.app.run_in_background(
            lambda: update_study_item(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                      item.id, {"term": term, "definition": definition}),
            saved)

    def ask_grade(self, prompt: str, expected: str, accepted: list[str], given: str,
                  done: Callable[[dict | None], None]) -> None:
        if not self.ai_available:
            done(None)
            return
        request = {"type": "grade", "prompt": prompt, "expected": expected,
                   "accepted": accepted, "given": given}
        run_engine(self.app, request, lambda result, error: done(None if error else result))

    def ask_explain(self, prompt: str, expected: str, given: str,
                    done: Callable[[str], None]) -> None:
        if not self.ai_available:
            return
        request = {"type": "explain", "prompt": prompt, "expected": expected, "given": given}
        run_engine(self.app, request, lambda result, error: done(
            "" if error or not result else str(result.get("explanation") or "")))

    def generate_test(self, options: dict, done: Callable[[list[TestQuestion] | None], None]) -> None:
        study_set = self.study_set
        if study_set is None or not self.ai_available:
            done(None)
            return
        request = {
            "type": "test", "set_id": int(study_set.id) if study_set.id.isdigit() else study_set.id,
            "options": {"count": options["count"], "types": options["types"],
                        "weak_topics": options.get("weak_topics") or [],
                        "language": study_set.language},
        }
        self._pending_test = (request, done)
        self._run_test_request()

    def _run_test_request(self) -> None:
        request, done = self._pending_test
        self._test_job += 1
        job = self._test_job
        test = self.modes.get("test")
        if test is not None:
            test.pack_forget()
        weak = request["options"]["weak_topics"]
        self.test_loader.reset("A test on your weak areas" if weak else "Writing a fresh test")
        self.test_loader.pack(fill="both", expand=True)

        def event(e: dict) -> None:
            if job == self._test_job:
                stage, detail, share = stage_detail(e)
                if stage == "writing" and share is not None:
                    detail = f"{detail} questions"
                self.test_loader.set_stage(stage, detail, share)

        def finished(result: dict | None, error: SupabaseError | None) -> None:
            if job != self._test_job:
                return
            questions = questions_from_engine(result) if result else []
            if error is not None or not questions:
                self.test_loader.fail(
                    (study_set_error_text(error, "write a test") if error else
                     "The study engine came back empty.")
                    + " Back makes a test from the set's terms instead.")
                return
            self.test_loader.pack_forget()
            self._pending_test = None
            self._show_test_widget()
            done(questions)

        run_engine(self.app, request, finished, on_event=event)

    def _retry_test(self) -> None:
        if self._pending_test is not None:
            self._run_test_request()

    # Fall back to term test
    def _cancel_test(self) -> None:
        self._test_job += 1
        self.test_loader.pack_forget()
        self._show_test_widget()
        if self._pending_test is not None:
            _request, done = self._pending_test
            self._pending_test = None
            done(None)

    def _show_test_widget(self) -> None:
        test = self.modes.get("test")
        if test is not None and self.mode == "test":
            test.pack(fill="both", expand=True)

    def finish_test(self, questions: list[TestQuestion], results: list[QuestionResult],
                    options: dict, started: float) -> None:
        study_set = self.study_set
        percent, right, total = test_score(results)
        self.last_score = percent
        missed = missed_item_ids(results)
        now = now_utc()
        changed = []
        for r in results:
            item_id = r.question.item_id
            if not item_id or item_id not in {i.id for i in self.items}:
                continue
            p = self.progress.setdefault(item_id, ItemProgress(item_id, study_set.id))
            if item_id in missed:
                p.wrong += 1
            else:
                p.correct += 1
            p.last_seen = now
            changed.append(p)
        if changed:
            self.save_progress(changed)
        self.app.set_status(f"Test done: {percent:.0f}%")
        if study_set is None or not self._online():
            return
        token = self.app.session["access_token"]
        set_id = int(study_set.id) if study_set.id.isdigit() else study_set.id
        weak = [{"topic": t, "right": got, "asked": asked} for t, got, asked in weak_topics(results)]
        answers = [{"response": r.response if not isinstance(r.response, dict) else
                    {str(k): v for k, v in r.response.items()},
                    "credit": r.credit, "feedback": r.feedback} for r in results]
        began = now - timedelta(seconds=max(0.0, time.monotonic() - started))
        settings_row = {k: v for k, v in options.items() if k != "focus_ids"}

        def work() -> None:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            test = create_practice_test(url, key, token, {
                "set_id": set_id, "title": f"{study_set.title} practice test",
                "settings": settings_row, "questions": [q.to_dict() for q in questions],
            })
            save_test_attempt(url, key, token, {
                "test_id": test["id"], "set_id": set_id, "answers": answers,
                "correct": right, "total": total, "score": percent, "weak_topics": weak,
                "started_at": began.isoformat(), "finished_at": now.isoformat(),
            })

        def done(_r, error: SupabaseError | None) -> None:
            if error is not None:
                self.error_label.configure(text=study_set_error_text(error, "save this test"))
                return
            self.record_session("test", total, right)

        self.flush(lambda: self.app.run_in_background(work, done))

    def open_mode(self, mode: str) -> None:
        if mode in MODE_NAMES:
            self.tab_bar.select(MODE_NAMES.index(mode))

    def open_for(self, study_set: StudySet, back_view: str = "StudyView", mode: str = "",
                 items: list[StudyItem] | None = None, editing: bool = False) -> None:
        self._leave_modes()
        self.study_set = study_set
        self.back_view = back_view
        self.mode = mode if mode in MODE_NAMES else "flashcards"
        study = self.app.views["StudyView"]
        self.assignments = [a for a in study.study_assignments if a.set_id == study_set.id]
        self.progress = {p.item_id: p for p in study.item_progress if p.set_id == study_set.id}
        self.last_score = None
        self.error_label.configure(text="")
        self._dirty = {}
        self._editing_id = None
        self._refresh_header()
        if items is not None:
            self.items = items
            self._show_body()
            if editing:
                self.add_term()
        else:
            self._load()
        self.app.show_view("StudySetView")

    def on_show(self) -> None:
        if self.study_set is not None:
            self.app.set_status(f"Studying {self.study_set.title}")

    def coach_key(self) -> str:
        if not self.body.winfo_manager():
            return ""
        role = "teacher" if self.app.views["StudyView"].is_teacher else "student"
        general = f"StudySetView:{role}"
        if general not in self.app.coach.dismissed:
            return general
        return f"StudySetView:{self.mode}"

    def _load(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        self.body.pack_forget()
        self.pencil.show(expand=True, pady=(0, 60))
        study_set = self.study_set
        if not self._online():
            self.items = []
            self._show_body()
            return
        token = self.app.session["access_token"]
        user_id = self._user_id()

        def work() -> tuple:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            return tuple(at_once(
                lambda: fetch_study_items(url, key, token, study_set.id),
                lambda: fetch_item_progress(url, key, token, user_id=user_id,
                                            set_id=study_set.id),
                lambda: fetch_test_attempts(url, key, token, study_set.id, user_id)))

        self.app.run_in_background(work, lambda r, e: self.pencil.after_lap(
            lambda: self._on_loaded(load_id, r, e)))

    def _on_loaded(self, load_id: int, result, error: SupabaseError | None) -> None:
        if load_id != self._load_id:
            return
        if error is not None or result is None:
            self.items = []
            self._show_body()
            self.error_label.configure(text=study_set_error_text(error, "open this set"))
            return
        item_rows, progress_rows, attempts = result
        self.items = [StudyItem.from_row(r) for r in item_rows]
        for row in progress_rows:
            p = ItemProgress.from_row(row)
            self.progress[p.item_id] = p
        self.last_score = float(attempts[0]["score"]) if attempts else None
        self._show_body()

    def _show_body(self) -> None:
        self.pencil.hide()
        if not self.body.winfo_manager():
            self.body.pack(fill="both", expand=True)
        self._fill_terms()
        self._fill_publish()
        self._show_banner()
        self._build_modes()
        if self.app.current_view == "StudySetView":
            self.app.refresh_chrome()

    def _refresh_header(self) -> None:
        study_set = self.study_set
        assert study_set is not None
        self.title_label.configure(text=study_set.title)
        study = self.app.views["StudyView"]
        parts = [f"{len(self.items) or study_set.item_count} terms", study_set.source_text()]
        shared = [c.title for c in study.courses if c.id in study_set.course_ids]
        if shared:
            parts.append("Shared with " + ", ".join(shared))
        if not study_set.owned_by(self._user_id()):
            parts.append("From your teacher" if not study.is_teacher else "Not yours to edit")
        self.subtitle_label.configure(text=ui.SEPARATOR.join(p for p in parts if p))
        for button in (self.delete_btn, self.results_btn, self.assign_btn):
            button.pack_forget()
        if self.can_edit:
            if study.is_teacher:
                self.assign_btn.pack(side="right", anchor="n", padx=(0, 8))
                self.results_btn.pack(side="right", anchor="n", padx=(0, 8))
            self.delete_btn.pack(side="right", anchor="n", padx=(0, 8))
        self._disarm("delete")

    def _show_mastery(self) -> None:
        total = len(self.items)
        levels = [(self.progress.get(i.id).mastery if i.id in self.progress else 0)
                  for i in self.items]
        mastered = sum(1 for lv in levels if lv >= 3)
        new = sum(1 for lv in levels if lv == 0)
        self.mastery_bar.set(new, total - new - mastered, mastered)
        self.mastery_label.configure(
            text=f"{mastered} of {total} mastered  |  {total - new - mastered} familiar")
        self.terms_heading.configure(text=f"Terms  |  {total}")

    def _fill_terms(self) -> None:
        for child in self.terms_list.winfo_children():
            child.destroy()
        self.term_rows = {}
        if self.can_edit:
            self.add_btn.pack(side="right")
        else:
            self.add_btn.pack_forget()
        self._show_mastery()
        if not self.items and self._editing_id is None:
            ui.body_label(self.terms_list, "No terms yet." + (
                " Add one, or make a set from notes with AI." if self.can_edit else ""),
                muted=True, font=config.FONT_SMALL, wraplength=TERMS_WIDTH - 60).pack(
                anchor="w", padx=6, pady=6)
        for item in self.items:
            if item.id and item.id == self._editing_id:
                self._editor_row(item)
            else:
                self._term_row(item)
        if self._editing_id == "new":
            self._editor_row(None)
        self._refresh_header()

    def _term_row(self, item: StudyItem) -> None:
        # One capsule per term
        row = ctk.CTkFrame(self.terms_list, fg_color=config.COLOR_BLUE, corner_radius=14)
        sketch(row, width=1.2, hover=True, hover_color=config.COLOR_PURPLE)
        row.pack(fill="x", pady=5, padx=(2, 6))
        p = self.progress.get(item.id)
        top = ctk.CTkFrame(row, fg_color="transparent")
        top.pack(fill="x", padx=8, pady=(8, 0))
        star = ctk.CTkButton(top, text="★" if p and p.starred else "☆", width=24, height=22,
                             font=(config.FONT_SANS, 15), fg_color="transparent",
                             hover_color=config.COLOR_PURPLE_HOVER, corner_radius=8,
                             text_color=config.COLOR_ACCENT if p and p.starred
                             else config.COLOR_TEXT_MUTED,
                             command=lambda i=item: self.toggle_star(i))
        star.pack(side="left")
        level = p.mastery if p else 0
        ctk.CTkLabel(top, text=MASTERY_LABELS[level], font=config.FONT_SMALL, height=1,
                     text_color=config.COLOR_ACCENT if level >= 3 else (
                         config.COLOR_ACCENT_SOFT if level else config.COLOR_TEXT_MUTED)
                     ).pack(side="left", padx=6)
        if self.can_edit:
            delete = ui.link_button(top, "Delete", lambda: None, font=config.FONT_SMALL)
            delete.configure(text_color=config.COLOR_TEXT_MUTED,
                             command=lambda i=item, b=delete: self._delete_term(i, b))
            delete.pack(side="right")
            ui.link_button(top, "Edit", lambda i=item: self.edit_term(i),
                           font=config.FONT_SMALL).pack(side="right")
        # Height 1 hugs text
        ctk.CTkLabel(row, text=plain(item.term), font=(config.FONT_SANS_BOLD, 14, "bold"),
                     text_color=config.COLOR_TEXT, anchor="w", justify="left", height=1,
                     wraplength=TERMS_WIDTH - 70).pack(anchor="w", padx=16, pady=(4, 2))
        ctk.CTkLabel(row, text=plain(item.definition), font=config.FONT_SMALL,
                     text_color=config.COLOR_TEXT_MUTED, anchor="w", justify="left", height=1,
                     wraplength=TERMS_WIDTH - 70).pack(anchor="w", padx=16, pady=(0, 12))
        row._star = star
        self.term_rows[item.id] = row

    def _refresh_term_marks(self) -> None:
        for item in self.items:
            row = self.term_rows.get(item.id)
            p = self.progress.get(item.id)
            if row is None or p is None:
                continue
            row._star.configure(text="★" if p.starred else "☆",
                                text_color=config.COLOR_ACCENT if p.starred
                                else config.COLOR_TEXT_MUTED)

    def toggle_star(self, item: StudyItem) -> None:
        p = self.progress.setdefault(item.id, ItemProgress(item.id, item.set_id or
                                                           (self.study_set.id if self.study_set else "")))
        p.starred = not p.starred
        self.save_progress([p])
        flash = self.modes.get("flashcards")
        if isinstance(flash, SetFlashcards) and flash.run and flash.run.current is item:
            flash.card.set_star(p.starred)

    def edit_term(self, item: StudyItem) -> None:
        self._editing_id = item.id
        self._fill_terms()

    def add_term(self) -> None:
        if self.can_edit:
            self._editing_id = "new"
            self._fill_terms()
            self.terms_list._parent_canvas.yview_moveto(1)

    def _editor_row(self, item: StudyItem | None) -> None:
        row = ctk.CTkFrame(self.terms_list, fg_color="transparent", corner_radius=12,
                           border_width=0, border_color=config.COLOR_ACCENT)
        sketch(row, width=1.4, color=config.COLOR_ACCENT)
        row.pack(fill="x", pady=4)
        term = RichText(row, 54)
        definition = RichText(row, 72)
        ui.body_label(row, "Term", muted=True, font=config.FONT_SMALL).pack(anchor="w", padx=12,
                                                                            pady=(8, 0))
        term.pack(fill="x", padx=10)
        ui.body_label(row, "Definition", muted=True, font=config.FONT_SMALL).pack(anchor="w",
                                                                                  padx=12)
        definition.pack(fill="x", padx=10)
        if item is not None:
            term.insert("1.0", item.term)
            definition.insert("1.0", item.definition)
        buttons = ctk.CTkFrame(row, fg_color="transparent")
        buttons.pack(fill="x", padx=10, pady=(6, 10))
        error = ui.error_label(row, font=config.FONT_SMALL, wraplength=TERMS_WIDTH - 60)
        save = ui.primary_button(buttons, "Save", lambda: None, width=70, height=32)
        save.configure(command=lambda: self._save_term(item, term, definition, error, save))
        save.pack(side="right")
        ui.secondary_button(buttons, "Cancel", self._cancel_edit, width=70, height=32).pack(
            side="right", padx=6)
        error.pack(anchor="w", padx=12)
        self.editor_term, self.editor_definition = term, definition
        term.focus_set()

    def _cancel_edit(self) -> None:
        self._editing_id = None
        self._fill_terms()

    def _save_term(self, item: StudyItem | None, term_box, definition_box, error, button) -> None:
        term = term_box.get("1.0", "end-1c").strip()
        definition = definition_box.get("1.0", "end-1c").strip()
        problem = item_problem(term, definition)
        if problem:
            error.configure(text=problem)
            ui.mark_invalid(term_box if "term" in problem.lower() and "definition" not in
                            problem.lower() else definition_box)
            return
        if item is not None:
            ui.set_enabled(button, False)

            def done(problem: str) -> None:
                if problem:
                    ui.set_enabled(button, True)
                    error.configure(text=problem)
                    return
                self._editing_id = None
                self._fill_terms()
                self._refresh_modes()

            self.edit_item(item, term, definition, done)
            return
        study_set = self.study_set
        new = StudyItem(term=term, definition=definition, set_id=study_set.id)
        if not self._online():
            self.items.append(new)
            self._after_items_changed()
            return
        ui.set_enabled(button, False)
        token = self.app.session["access_token"]
        row = new.to_row(study_set.id, max([i.position for i in self.items], default=-1) + 1)

        def saved(rows, err: SupabaseError | None) -> None:
            if err is not None or not rows:
                ui.set_enabled(button, True)
                error.configure(text=study_set_error_text(err, "add this term"))
                return
            self.items.append(StudyItem.from_row(rows[0]))
            self._after_items_changed()
            self.app.set_status("Term added")

        self.app.run_in_background(
            lambda: create_study_items(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, [row]),
            saved)

    def _after_items_changed(self) -> None:
        self._editing_id = None
        if self.study_set is not None:
            self.study_set.item_count = len(self.items)
        self._fill_terms()
        self._build_modes()

    def _delete_term(self, item: StudyItem, button) -> None:
        key = f"term-{item.id}"
        if key not in self._armed:
            button.configure(text="Sure?", text_color=config.COLOR_ERROR)
            self._armed[key] = self.after(DELETE_ARM_MS, lambda: self._disarm(key, button))
            return
        self._disarm(key)
        if not self._online() or not item.id:
            self.items.remove(item)
            self._after_items_changed()
            return
        token = self.app.session["access_token"]

        def done(_r, error: SupabaseError | None) -> None:
            if error is not None:
                self.error_label.configure(text=study_set_error_text(error, "delete this term"))
                return
            self.items = [i for i in self.items if i.id != item.id]
            self.progress.pop(item.id, None)
            self._after_items_changed()

        self.app.run_in_background(
            lambda: delete_study_item(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                      item.id), done)

    def _disarm(self, key: str, button=None) -> None:
        after = self._armed.pop(key, None)
        if after is not None:
            self.after_cancel(after)
        if key == "delete":
            self.delete_btn.configure(text="Delete set", text_color=config.COLOR_TEXT)
        elif button is not None and button.winfo_exists():
            button.configure(text="Delete", text_color=config.COLOR_TEXT_MUTED)

    def _fill_publish(self) -> None:
        for child in self.publish_list.winfo_children():
            child.destroy()
        self.publish_boxes = {}
        study = self.app.views["StudyView"]
        if not (self.can_edit and study.is_teacher and study.courses):
            self.publish_panel.pack_forget()
            return
        self.publish_panel.pack(fill="x", padx=18, pady=(8, 0), before=self.terms_list._parent_frame)
        for course in study.courses:
            var = ctk.BooleanVar(value=course.id in self.study_set.course_ids)
            box = ui.checkbox(self.publish_list, course.title, var)
            box.configure(command=lambda c=course, v=var: self.set_published(c.id, v.get()),
                          font=config.FONT_SMALL)
            box.pack(anchor="w", pady=1)
            self.publish_boxes[course.id] = box

    def set_published(self, course_id: str, shared: bool) -> None:
        study_set = self.study_set
        if study_set is None:
            return
        if not self._online():
            return
        token = self.app.session["access_token"]
        call = publish_study_set if shared else unpublish_study_set

        def done(_r, error: SupabaseError | None) -> None:
            if error is not None:
                self.error_label.configure(text=study_set_error_text(error, "share this set"))
                self._fill_publish()
                return
            ids = set(study_set.course_ids)
            (ids.add if shared else ids.discard)(course_id)
            study_set.course_ids = sorted(ids)
            self._refresh_header()
            self.app.set_status("Shared with the class" if shared else "No longer shared")

        self.app.run_in_background(
            lambda: call(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, study_set.id,
                         course_id), done)

    # Short windows keep the title
    def _squeeze_banner(self, tight: bool) -> None:
        self.banner_title.pack_configure(pady=10 if tight else (10, 0))
        if tight:
            self.banner_text.pack_forget()
        else:
            self.banner_text.pack(anchor="w", padx=16, pady=(0, 10))

    def _show_banner(self) -> None:
        study = self.app.views["StudyView"]
        mine = [a for a in self.assignments if a.is_for(self._user_id())]
        if study.is_teacher or not mine:
            self.assignment_banner.pack_forget()
            return
        a = min(mine, key=lambda x: x.due_at)
        submission = study.submission_for(a.id)
        status = assignment_status(a, submission)
        self.banner_title.configure(
            text=f"Assigned: {a.title}  |  {ASSIGNMENT_STATUSES[status]}",
            text_color=config.COLOR_ERROR if status == "overdue" else (
                config.COLOR_ACCENT if status == "complete" else config.COLOR_ACCENT_SOFT))
        progress = ""
        if submission is not None and submission.total:
            progress = f" So far: {submission.mastered} of {submission.total} mastered"
            if submission.best_score is not None:
                progress += f", best test {submission.best_score:.0f}%"
            progress += "."
        self.banner_text.configure(
            text=f"Due {format_due(a.due_at)}. {a.requirement_text()}{progress}")
        self.assignment_banner.pack(fill="x", padx=18, pady=(12, 0), before=self.tab_shell)

    def _leave_modes(self) -> None:
        for widget in self.modes.values():
            widget.leave()

    def _build_modes(self) -> None:
        self._leave_modes()
        for widget in self.modes.values():
            widget.destroy()
        # Build modes on first open
        self.modes = LazyModes({
            "flashcards": lambda: SetFlashcards(self.mode_area, self.items, self.progress, self),
            "learn": lambda: SetLearn(self.mode_area, self.items, self.progress, self),
            "test": lambda: SetTest(self.mode_area, self.items, self.progress, self,
                                    self.last_score),
        })
        self.show_mode(self.mode, notify_tab=True)

    def _refresh_modes(self) -> None:
        flash = self.modes.get("flashcards")
        if isinstance(flash, SetFlashcards) and flash.run is not None and not flash.editing:
            flash._show()

    def _on_tab(self, index: int) -> None:
        self.app.animator.swap(lambda: self.show_mode(MODE_NAMES[index]))

    def show_mode(self, mode: str, notify_tab: bool = False) -> None:
        if mode != self.mode and self.mode in self.modes:
            self.modes[self.mode].leave()
        self.mode = mode
        if notify_tab:
            self.tab_bar.select(MODE_NAMES.index(mode), notify=False)
        if self._pending_test is None:
            self.test_loader.pack_forget()
        for widget in self.modes.values():
            widget.pack_forget()
        if mode == "test" and self._pending_test is not None:
            self.test_loader.pack(fill="both", expand=True)
        else:
            shown = self.modes[mode]
            shown.pack(fill="both", expand=True)
        if self.app.current_view == "StudySetView":
            self.app.set_status(f"{MODES[mode]}: {self.study_set.title if self.study_set else ''}")
            self.app.refresh_chrome()

    @property
    def current_mode(self) -> ctk.CTkFrame | None:
        return self.modes.get(self.mode)

    def _on_key(self, event) -> None:
        if self.app.current_view != "StudySetView" or not self.body.winfo_manager():
            return
        focus = self.focus_get()
        # Skip keys while typing
        if focus is not None and focus.winfo_class() in ("Entry", "Text"):
            return
        mode = self.current_mode
        if mode is not None and mode.handle_key(event.keysym):
            return "break"

    def _go_back(self) -> None:
        self._leave_modes()
        self._load_id += 1
        self.flush()
        self.app.show_view(self.back_view)

    def _open_assign(self) -> None:
        if self.study_set is not None:
            self.app.views["StudyAssignView"].open_for(self.study_set)

    def _open_results(self) -> None:
        if self.study_set is not None:
            self.app.views["StudyAnalyticsView"].open_for(self.study_set, items=self.items)

    def _on_delete(self) -> None:
        if "delete" not in self._armed:
            self.delete_btn.configure(text="Click to confirm", text_color=config.COLOR_ERROR)
            self._armed["delete"] = self.after(DELETE_ARM_MS, lambda: self._disarm("delete"))
            return
        self._disarm("delete")
        study_set = self.study_set
        if study_set is None:
            return
        if not self._online():
            self._deleted(study_set, None)
            return
        token = self.app.session["access_token"]
        self.app.run_in_background(
            lambda: delete_study_set(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                     study_set.id),
            lambda _r, error: self._deleted(study_set, error))

    def _deleted(self, study_set: StudySet, error: SupabaseError | None) -> None:
        if error is not None:
            self.error_label.configure(text=study_set_error_text(error, "delete this set"))
            return
        self._dirty = {}
        self.app.views["StudyView"].remove_set(study_set)
        self.app.set_status(f"Deleted {study_set.title}")
        self.app.show_view(self.back_view)
