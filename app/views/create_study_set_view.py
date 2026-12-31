import tkinter as tk
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from app import config
from app.courses import Course
from app.mathtext import plain
from app.richtext import Line
from app.services import SupabaseError, create_study_items, create_study_set
from app.study_import import FILE_TYPES, ImportProblem, read_notes
from app.study_sets import (
    DIFFICULTIES, MAX_SOURCE_CHARS, StudyItem, StudySet, default_title, items_from_engine,
    set_form_problem,
)
from app.views.base_view import BaseView
from app.views.study_common import (
    GENERATE_STAGES, engine_ready, run_engine, stage_detail, study_set_error_text,
)
from app.widgets import ui
from app.widgets.card_maker import CardMaker
from app.widgets.rich_text import FormatBar, RichText
from app.widgets.sketch import SketchIcon, mix
from app.widgets.stage_loader import StageLoader

SOURCES = {"notes": "Write notes", "file": "Open a file", "topic": "Just a topic",
           "cards": "Make cards"}
COUNTS = ["10", "15", "20", "30", "40"]
LANGUAGES = ["Same as my notes", "English", "Spanish", "French", "German", "Italian",
             "Portuguese", "Chinese", "Japanese", "Korean", "Hindi", "Arabic"]
MAKES = {"learn": "Flashcards and Learn", "flashcards": "Flashcards only"}
OPTIONS_WIDTH = 380
NO_COURSE = "Not in a course yet"
FILE_NOTE = "Word, PDF, text or Markdown. You can edit it here before you make the set."
TOPIC_IDEAS = ("Photosynthesis, 9th grade", "Causes of World War I", "Solving linear equations",
               "Parts of a cell", "The water cycle", "Themes in Romeo and Juliet")


class CreateStudySetView(BaseView):
    def build(self) -> None:
        self.back_view = "StudyView"
        self.source_kind = "notes"
        self.file_name = ""
        self._job = 0
        self._pending: tuple | None = None

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x")
        self.heading_label = ui.title_label(header, "New study set")
        self.heading_label.pack(side="left")
        self.back_btn = ui.secondary_button(header, "Back", self._go_back, width=90)
        self.back_btn.pack(side="right", anchor="n")

        self.loader = StageLoader(self, GENERATE_STAGES, on_retry=self._retry,
                                  on_back=self._show_form)

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, pady=(config.PADDING, 0))
        self.body.columnconfigure(0, weight=1)
        self.body.rowconfigure(1, weight=1)

        self.source_var = tk.StringVar(value=SOURCES["notes"])
        self.source_switch = ui.segmented(
            self.body, list(SOURCES.values()), self.source_var,
            command=lambda _v: self._pick_source(), height=38, font=config.FONT_BODY,
        )
        self.source_switch.grid(row=0, column=0, sticky="w", pady=(0, 10))

        work = self.work = ctk.CTkFrame(self.body, fg_color="transparent")
        work.grid(row=1, column=0, sticky="nsew", padx=(0, config.PADDING))

        # Notes page, like a document
        self.page = ctk.CTkFrame(work, fg_color="transparent")
        self.file_row = ctk.CTkFrame(self.page, fg_color="transparent")
        self.file_btn = ui.secondary_button(self.file_row, "Choose a file…", self.choose_file,
                                            width=150)
        self.file_btn.pack(side="left")
        self.file_label = ui.body_label(self.file_row, FILE_NOTE, muted=True, wraplength=520)
        self.file_label.pack(side="left", padx=12)
        self.notes_box = RichText(self.page, 300, on_change=self._count_words, padding=18,
                                  hint="Type or paste your notes here")
        self.format_bar = FormatBar(self.page, [self.notes_box])
        self.format_bar.pack(fill="x", pady=(0, 8))
        self.words_label = ui.split_label(self.page, font=config.FONT_SMALL)
        self.words_label.pack(side="bottom", anchor="w", pady=(6, 0))
        self.notes_box.pack(fill="both", expand=True)

        # Topic page with ideas
        self.topic_page = ctk.CTkFrame(work, fg_color="transparent")
        ui.heading_label(self.topic_page, "What do you want to learn?").pack(anchor="w")
        self.topic_var = tk.StringVar()
        self.topic_entry = ui.entry(self.topic_page, self.topic_var, height=54,
                                    font=(config.FONT_SANS, 20))
        self.topic_entry.pack(fill="x", pady=(6, 6))
        ui.body_label(self.topic_page, "Add the level too, like 9th grade.", muted=True,
                      font=config.FONT_SMALL).pack(anchor="w")
        ideas_box = ctk.CTkFrame(self.topic_page, fg_color="transparent")
        ideas_box.pack(fill="both", expand=True)
        self.ideas = ctk.CTkFrame(ideas_box, fg_color="transparent")
        self.ideas.place(relx=0.5, rely=0.45, anchor="center", relwidth=1)
        SketchIcon(self.ideas, "question", size=110, width=2.6,
                   color=mix(config.COLOR_ACCENT, config.COLOR_BG, 0.4)).pack(pady=(0, 14))
        choices = ctk.CTkFrame(self.ideas, fg_color="transparent")
        choices.pack(fill="x")
        self.idea_buttons = []
        for idea in TOPIC_IDEAS:
            button = ui.secondary_button(choices, idea, lambda i=idea: self.topic_var.set(i),
                                         width=200, height=44)
            self.idea_buttons.append(button)
        ui.flow(choices, 235, (3, 2, 1))()

        self.card_maker = CardMaker(work)

        # Options beside the page
        form = self.form = ui.panel(self.body, width=OPTIONS_WIDTH)
        form.grid(row=0, column=1, rowspan=2, sticky="ns")
        form.pack_propagate(False)
        ui.heading_label(form, "Your set").pack(anchor="w", padx=20, pady=(12, 4))

        def label(master, text: str) -> None:
            ui.body_label(master, text, muted=True, font=config.FONT_SMALL).pack(
                anchor="w", padx=14 if master is not form else 20, pady=(8, 2))

        label(form, "Title")
        self.title_var = tk.StringVar()
        self.title_entry = ui.entry(form, self.title_var)
        self.title_entry.pack(fill="x", padx=20)
        self.title_hint = ui.body_label(form, "", muted=True, font=config.FONT_SMALL,
                                        wraplength=OPTIONS_WIDTH - 50)
        self.title_hint.pack(anchor="w", padx=20)

        # Teachers can place it straight away
        self.courses: list[Course] = []
        self.course_box = ctk.CTkFrame(form, fg_color="transparent")
        ui.body_label(self.course_box, "Put it in", muted=True, font=config.FONT_SMALL).pack(
            anchor="w", pady=(8, 2))
        self.course_var = tk.StringVar(value=NO_COURSE)
        self.course_menu = ui.option_menu(self.course_box, self.course_var, [NO_COURSE])
        self.course_menu.pack(fill="x")

        options = self.options = ui.scrollable(form)
        label(options, "Make")
        self.make_var = tk.StringVar(value="learn")
        for value, text in MAKES.items():
            ui.radio(options, text, value, self.make_var).pack(anchor="w", padx=14, pady=2)
        label(options, "Level")
        row = ctk.CTkFrame(options, fg_color="transparent")
        row.pack(anchor="w", padx=14)
        self.difficulty_var = tk.StringVar(value="standard")
        for value, text in DIFFICULTIES.items():
            level = ui.radio(row, text, value, self.difficulty_var)
            level.configure(width=20)
            level.pack(side="left", padx=(0, 14))
        label(options, "How many terms, and in which language")
        row = ctk.CTkFrame(options, fg_color="transparent")
        row.pack(fill="x", padx=14)
        self.count_var = tk.StringVar(value="20")
        counts = ui.option_menu(row, self.count_var, COUNTS)
        counts.configure(width=80)
        counts.pack(side="left")
        self.language_var = tk.StringVar(value=LANGUAGES[0])
        ui.option_menu(row, self.language_var, LANGUAGES).pack(
            side="left", fill="x", expand=True, padx=(10, 0))
        label(options, "Focus on (optional)")
        self.focus_var = tk.StringVar()
        self.focus_entry = ui.entry(options, self.focus_var)
        self.focus_entry.pack(fill="x", padx=14)

        self.submit_btn = ui.primary_button(form, "Make my set", self._on_submit, height=48)
        self.submit_btn.pack(side="bottom", fill="x", padx=20, pady=(6, 20))
        self.feedback_label = ui.error_label(form, wraplength=OPTIONS_WIDTH - 50)
        self.feedback_label.pack(side="bottom", anchor="w", padx=20)
        self.options.pack(fill="both", expand=True, padx=6)
        # What typed cards become
        self.uses = ctk.CTkFrame(form, fg_color="transparent")
        ui.body_label(self.uses, "Your cards work in", muted=True, font=config.FONT_SMALL).pack(
            anchor="w", pady=(10, 4))
        for icon, text in (("cards", "Flashcards"), ("bolt", "Learn"),
                           ("clipboard", "Practice test")):
            line = ctk.CTkFrame(self.uses, fg_color="transparent")
            line.pack(anchor="w", pady=5)
            SketchIcon(line, icon, size=30, color=config.COLOR_ACCENT, width=2.2).pack(side="left")
            ui.body_label(line, text).pack(side="left", padx=12)

        self._drafts: dict[str, list[Line]] = {"notes": [], "file": []}
        self._cards_owner = ""
        self._again = None  # What Try again does
        self._sync_source()

    def open_for(self, back_view: str = "StudyView", source: str = "notes",
                 course: Course | None = None) -> None:
        self.back_view = back_view
        study = self.app.views["StudyView"]
        self.courses = study.courses if study.is_teacher else []
        self.course_menu.configure(values=[NO_COURSE, *(c.title for c in self.courses)])
        self.course_var.set(course.title if course else NO_COURSE)
        self.course_box.pack_forget()
        if self.courses:
            self.course_box.pack(fill="x", padx=20, after=self.title_hint)
        self._job += 1
        self._drafts = {"notes": [], "file": []}
        self.notes_box.set_markdown("")
        self.file_name = ""
        self.file_label.configure(text=FILE_NOTE, text_color=config.COLOR_TEXT_MUTED)
        for var in (self.topic_var, self.title_var, self.focus_var):
            var.set("")
        # Reset cards for new owner
        if self._cards_owner != (self.app.current_user or ""):
            self._cards_owner = self.app.current_user or ""
            self.card_maker.reset()
        self.make_var.set("learn")
        self.difficulty_var.set("standard")
        self.count_var.set("20")
        self.language_var.set(LANGUAGES[0])
        self.source_kind = source if source in SOURCES else "notes"
        self.source_var.set(SOURCES[self.source_kind])
        self.feedback_label.configure(text="")
        self._show_form()
        self._show_source()
        self.app.show_view("CreateStudySetView")
        # Jump straight to the picker
        if source == "file":
            self.after(900, lambda: self.app.current_view == "CreateStudySetView"
                       and self.app.winfo_viewable() and self.choose_file())

    def on_show(self) -> None:
        self.app.set_status("New study set")

    def coach_key(self) -> str:
        return "" if self.working else "CreateStudySetView"

    @property
    def working(self) -> bool:
        return bool(self.loader.winfo_manager())

    def _go_back(self) -> None:
        self._job += 1  # Drop pending set
        self._show_form()
        self.app.show_view(self.back_view)

    def _pick_source(self) -> None:
        self.app.animator.swap(self._sync_source)

    def _sync_source(self) -> None:
        kind = next(k for k, v in SOURCES.items() if v == self.source_var.get())
        # Separate notes and file text
        if self.source_kind in self._drafts:
            self._drafts[self.source_kind] = self.notes_box.lines()
        self.source_kind = kind
        if kind in self._drafts:
            self.notes_box.set_lines(self._drafts[kind])
        self._show_source()

    def _show_source(self) -> None:
        kind = self.source_kind
        for widget in (self.page, self.topic_page, self.card_maker, self.options, self.uses):
            widget.pack_forget()
        shown = {"topic": self.topic_page, "cards": self.card_maker}.get(kind, self.page)
        shown.pack(fill="both", expand=True)
        if kind == "file":
            self.file_row.pack(fill="x", pady=(0, 8), before=self.format_bar)
        else:
            self.file_row.pack_forget()
        if kind == "cards":
            self.uses.pack(anchor="w", padx=20)
        else:
            # Order matters, button keeps its room
            self.options.pack(fill="both", expand=True, padx=6)
        self.submit_btn.configure(text="Save my cards" if kind == "cards" else "Make my set")
        self.title_hint.configure(text="Leave it blank and ThinkFirst picks a name.")
        self.feedback_label.configure(text="")
        self._count_words()

    def _count_words(self) -> None:
        words = len(self.notes_box.text.get("1.0", "end").split())
        size = len(self.notes_box.text.get("1.0", "end-1c"))
        text = f"{words:,} word{'' if words == 1 else 's'}"
        if size > MAX_SOURCE_CHARS:
            text += f"  |  Only the first {MAX_SOURCE_CHARS:,} characters are used"
        self.words_label.configure(text=text)

    def source_text(self) -> str:
        if self.source_kind == "topic":
            return self.topic_var.get().strip()
        if self.source_kind == "cards":
            return "\n".join(plain(item.term) for item in self.card_maker.items())
        if self.source_kind == "file" and not self.file_name:
            return ""
        return self.notes_box.get().strip()

    def choose_file(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Choose your notes",
                                          filetypes=FILE_TYPES)
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        name = Path(path).name
        try:
            text, cut = read_notes(path)
        except ImportProblem as exc:
            self.file_label.configure(text=str(exc), text_color=config.COLOR_ERROR)
            return
        self.file_name = name
        self.notes_box.set_markdown(text)
        words = len(text.split())
        note = f"{name}: {words:,} words."
        if cut:
            note += f" Only the first {MAX_SOURCE_CHARS:,} characters are used."
        self.file_label.configure(text=note, text_color=config.COLOR_TEXT)
        if not self.title_var.get().strip():
            self.title_hint.configure(
                text=f"Leave it blank to call it “{default_title('file', text, name)}”.")

    def build_request(self) -> tuple[StudySet, dict]:
        text = self.source_text()
        title = self.title_var.get().strip() or default_title(self.source_kind, text,
                                                              self.file_name)
        language = self.language_var.get()
        study_set = StudySet(
            title=title,
            language="" if language == LANGUAGES[0] else language,
            source_kind=self.source_kind,
            source_name=self.file_name if self.source_kind == "file" else (
                text[:200] if self.source_kind == "topic" else ""),
        )
        request = {
            "type": self.make_var.get(),
            "source": {"kind": self.source_kind, "name": self.file_name, "text": text},
            "options": {
                "difficulty": self.difficulty_var.get(),
                "count": int(self.count_var.get()),
                "focus": self.focus_var.get().strip(),
                "language": study_set.language,
            },
        }
        return study_set, request

    def _on_submit(self) -> None:
        if self.source_kind == "cards":
            self._save_cards()
            return
        problem = set_form_problem(self.title_var.get(), self.source_kind, self.source_text())
        if problem:
            self.feedback_label.configure(text=problem)
            if self.source_kind in self._drafts:
                ui.mark_invalid(self.notes_box)
            elif self.source_kind == "topic":
                ui.mark_invalid(self.topic_entry)
            return
        if not engine_ready(self.app):
            self.feedback_label.configure(text="Log in with a real account to make study sets.")
            return
        self.feedback_label.configure(text="")
        study_set, request = self.build_request()
        self._pending = (study_set, request)
        self._generate()

    def _retry(self) -> None:
        if self._again is not None:
            self._again()

    def _generate(self) -> None:
        self._again = self._generate
        study_set, request = self._pending
        self._job += 1
        job = self._job
        self._show_loader(study_set.title)

        def event(e: dict) -> None:
            if job == self._job:
                stage, detail, share = stage_detail(e)
                if stage == "writing" and share is not None:
                    detail = f"{detail} terms"
                self.loader.set_stage(stage, detail, share)

        run_engine(self.app, request, lambda result, error: self._on_generated(
            job, study_set, result, error), on_event=event)

    def _on_generated(self, job: int, study_set: StudySet, result: dict | None,
                      error: SupabaseError | None) -> None:
        if job != self._job:
            return
        items = items_from_engine(result) if result else []
        if error is not None or not items:
            self.loader.fail(study_set_error_text(error, "make this set") if error else
                             "The study engine came back empty. Try again, or add more notes.")
            self.app.set_status("Couldn't make the set")
            return
        self.loader.set_stage("saving", f"{len(items)} terms")
        # Written already, only save again
        self._again = lambda: self._save_again(study_set, items)
        self._save(job, study_set, items)

    # Typed cards skip the engine
    def _save_cards(self) -> None:
        title = self.title_var.get().strip()
        problem = self.card_maker.problem() or set_form_problem(title, "cards", "x" * 40)
        if not problem and not engine_ready(self.app):
            problem = "Log in with a real account to make study sets."
        self.feedback_label.configure(text=problem)
        if problem:
            return
        items = self.card_maker.items()
        study_set = StudySet(title=title or f"{plain(items[0].term)[:60]} and more"
                             if len(items) > 1 or title else plain(items[0].term)[:60],
                             source_kind="manual")
        self._again = lambda: self._save_again(study_set, items)
        self._save_again(study_set, items)

    def _save_again(self, study_set: StudySet, items: list[StudyItem]) -> None:
        self._job += 1
        self._show_loader(study_set.title)
        self.loader.set_stage("saving", f"{len(items)} terms")
        self._save(self._job, study_set, items)

    def _save(self, job: int, study_set: StudySet, items: list[StudyItem]) -> None:
        token = self.app.session["access_token"]

        def work() -> tuple[dict, list[dict]]:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY
            row = create_study_set(url, key, token, study_set.to_row())
            rows = create_study_items(url, key, token, [
                item.to_row(str(row["id"]), position) for position, item in enumerate(items)
            ])
            return row, rows

        self.app.run_in_background(work, lambda result, error: self._on_saved(job, result, error))

    def _on_saved(self, job: int, result, error: SupabaseError | None) -> None:
        if job != self._job:
            return
        if error is not None or result is None:
            self.loader.fail(study_set_error_text(error, "save this set"))
            return
        self.loader.finish()
        row, item_rows = result
        row = {**row, "study_items": [{"count": len(item_rows)}]}
        study_set = StudySet.from_row(row)
        items = [StudyItem.from_row(r) for r in item_rows]
        self._pending = self._again = None
        if self.source_kind == "cards":
            self.card_maker.reset()
        self.app.views["StudyView"].add_set(study_set)
        self.app.set_status(f"Made {study_set.title}: {len(items)} terms")
        self._show_form()
        page = self.app.views["StudySetView"]
        page.open_for(study_set, items=items, editing=not items,
                      back_view="CourseView" if self.back_view == "CourseView" else "StudyView")
        course = next((c for c in self.courses if c.title == self.course_var.get()), None)
        if course is not None:
            page.set_published(course.id, True)

    def _show_loader(self, title: str) -> None:
        self.body.pack_forget()
        self.loader.reset(f"Making “{title}”")
        self.loader.pack(fill="both", expand=True, pady=(10, 0))
        self.app.coach.show_for("")

    def _show_form(self) -> None:
        self.loader.pack_forget()
        if not self.body.winfo_manager():
            self.body.pack(fill="both", expand=True, pady=(config.PADDING, 0))
