# New study set screen

import tkinter as tk
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from app import config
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
from app.widgets.markdown import Markdown
from app.widgets.stage_loader import StageLoader

SOURCES = {"notes": "Paste notes", "file": "Open a file", "topic": "Just a topic"}
COUNTS = ["10", "15", "20", "30", "40"]
LANGUAGES = ["Same as my notes", "English", "Spanish", "French", "German", "Italian",
             "Portuguese", "Chinese", "Japanese", "Korean", "Hindi", "Arabic"]
MAKES = {"learn": "Flashcards and Learn (with answer choices)", "flashcards": "Flashcards only"}
PREVIEW_CHARS = 3000


class CreateStudySetView(BaseView):
    def build(self) -> None:
        self.back_view = "StudyView"
        self.source_kind = "notes"
        self.file_text = ""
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
        self.body.columnconfigure(0, weight=3)
        self.body.columnconfigure(1, weight=2)
        self.body.rowconfigure(0, weight=1)

        form = self.form = ctk.CTkFrame(self.body, fg_color="transparent")
        form.grid(row=0, column=0, sticky="nsew", padx=(0, config.PADDING))

        self.source_var = tk.StringVar(value=SOURCES["notes"])
        self.source_switch = ctk.CTkSegmentedButton(
            form, values=list(SOURCES.values()), variable=self.source_var,
            command=lambda _v: self._sync_source(), font=config.FONT_BODY,
            selected_color=config.COLOR_ACCENT_HOVER,
            selected_hover_color=config.COLOR_ACCENT_HOVER,
            unselected_color=config.COLOR_SURFACE_ALT, unselected_hover_color=config.COLOR_HOVER,
            text_color=config.COLOR_TEXT, fg_color=config.COLOR_SURFACE_ALT, height=36,
        )
        self.source_switch.pack(anchor="w", pady=(0, 10))

        self.source_area = ctk.CTkFrame(form, fg_color="transparent")
        self.source_area.pack(fill="x")
        self.notes_box = ui.textbox(self.source_area, 170)
        self.notes_box.bind("<KeyRelease>", lambda _e: self._refresh_preview(), add="+")
        self.file_row = ctk.CTkFrame(self.source_area, fg_color="transparent")
        self.file_btn = ui.primary_button(self.file_row, "Choose a file…", self.choose_file,
                                          width=150)
        self.file_btn.pack(side="left")
        self.file_label = ui.body_label(self.file_row, "Markdown (.md), text, PDF or Word.",
                                        muted=True, wraplength=360)
        self.file_label.pack(side="left", padx=12)
        self.topic_var = tk.StringVar()
        self.topic_entry = ui.entry(self.source_area, self.topic_var)
        self.source_hint = ui.body_label(form, "", muted=True, font=config.FONT_SMALL,
                                         wraplength=520)
        self.source_hint.pack(anchor="w", pady=(4, 10))

        options = ctk.CTkFrame(form, fg_color="transparent")
        options.pack(fill="x")
        options.columnconfigure(1, weight=1)

        def label(row: int, text: str) -> None:
            ui.body_label(options, text).grid(row=row, column=0, sticky="w", padx=(0, 12),
                                              pady=5)

        label(0, "Title")
        self.title_var = tk.StringVar()
        self.title_entry = ui.entry(options, self.title_var)
        self.title_entry.grid(row=0, column=1, sticky="ew", pady=(5, 0))
        self.title_hint = ui.body_label(options, "Leave it blank to name the set from the source.",
                                        muted=True, font=config.FONT_SMALL)
        self.title_hint.grid(row=1, column=1, sticky="w", pady=(0, 4))
        label(2, "Make")
        self.make_var = tk.StringVar(value="learn")
        makes = ctk.CTkFrame(options, fg_color="transparent")
        makes.grid(row=2, column=1, sticky="w")
        for value, text in MAKES.items():
            ui.radio(makes, text, value, self.make_var).pack(anchor="w", pady=1)
        label(3, "Level")
        row = ctk.CTkFrame(options, fg_color="transparent")
        row.grid(row=3, column=1, sticky="w")
        self.difficulty_var = tk.StringVar(value="standard")
        for value, text in DIFFICULTIES.items():
            ui.radio(row, text, value, self.difficulty_var).pack(side="left", padx=(0, 12))
        label(4, "How many")
        row = ctk.CTkFrame(options, fg_color="transparent")
        row.grid(row=4, column=1, sticky="w")
        self.count_var = tk.StringVar(value="20")
        ui.option_menu(row, self.count_var, COUNTS).pack(side="left")
        ui.body_label(row, "terms", muted=True).pack(side="left", padx=8)
        self.language_var = tk.StringVar(value=LANGUAGES[0])
        ui.option_menu(row, self.language_var, LANGUAGES).pack(side="left", padx=(16, 0))
        label(5, "Focus on")
        self.focus_var = tk.StringVar()
        self.focus_entry = ui.entry(options, self.focus_var)
        self.focus_entry.grid(row=5, column=1, sticky="ew", pady=5)

        buttons = ctk.CTkFrame(form, fg_color="transparent")
        buttons.pack(fill="x", pady=(12, 0))
        self.submit_btn = ui.primary_button(buttons, "Make my set", self._on_submit, width=150)
        self.submit_btn.pack(side="right")
        self.manual_btn = ui.secondary_button(buttons, "Start empty and type my own",
                                              self._make_empty, width=220)
        self.manual_btn.pack(side="right", padx=8)
        self.feedback_label = ui.error_label(form, wraplength=520)
        self.feedback_label.pack(anchor="w", pady=(8, 0))

        preview = self.preview_panel = ui.panel(self.body)
        preview.grid(row=0, column=1, sticky="nsew")
        ui.heading_label(preview, "Preview").pack(anchor="w", padx=18, pady=(10, 0))
        self.preview_note = ui.body_label(preview, "", muted=True, font=config.FONT_SMALL,
                                          wraplength=320)
        self.preview_note.pack(anchor="w", padx=18)
        scroller = ui.scrollable(preview)
        scroller.pack(fill="both", expand=True, padx=(10, 4), pady=(6, 10))
        self.preview = Markdown(scroller, font=config.FONT_SMALL)
        self.preview.pack(fill="x", padx=8)
        self._sync_source()

    # Open the form

    def open_for(self, back_view: str = "StudyView", source: str = "notes") -> None:
        self.back_view = back_view
        self._job += 1
        self.notes_box.delete("1.0", "end")
        self.file_text = self.file_name = ""
        self.file_label.configure(text="Markdown (.md), text, PDF or Word.")
        for var in (self.topic_var, self.title_var, self.focus_var):
            var.set("")
        self.make_var.set("learn")
        self.difficulty_var.set("standard")
        self.count_var.set("20")
        self.language_var.set(LANGUAGES[0])
        self.source_var.set(SOURCES.get(source, SOURCES["notes"]))
        self.feedback_label.configure(text="")
        self._show_form()
        self._sync_source()
        self.app.show_view("CreateStudySetView")
        # Jump straight to the picker
        if source == "file":
            self.after(150, self.choose_file)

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

    # Notes source

    def _sync_source(self) -> None:
        chosen = self.source_var.get()
        self.source_kind = next(k for k, v in SOURCES.items() if v == chosen)
        for widget in (self.notes_box, self.file_row, self.topic_entry):
            widget.pack_forget()
        if self.source_kind == "notes":
            self.notes_box.pack(fill="x")
            hint = ("Paste class notes or a study guide. Markdown is fine: headings, lists, "
                    "tables, code and $maths$ all carry through.")
        elif self.source_kind == "file":
            self.file_row.pack(fill="x")
            hint = "A Markdown file keeps its formatting on every card and question."
        else:
            self.topic_entry.pack(fill="x")
            hint = ("Name the topic and the level, like Photosynthesis, 9th grade level. The "
                    "engine writes from standard material.")
        self.source_hint.configure(text=hint)
        self._refresh_preview()

    def source_text(self) -> str:
        if self.source_kind == "notes":
            return self.notes_box.get("1.0", "end-1c").strip()
        if self.source_kind == "file":
            return self.file_text
        return self.topic_var.get().strip()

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
            self.file_text = self.file_name = ""
            self.file_label.configure(text=str(exc), text_color=config.COLOR_ERROR)
            self._refresh_preview()
            return
        self.file_text, self.file_name = text, name
        words = len(text.split())
        note = f"{name}: {words:,} words."
        if cut:
            note += f" Only the first {MAX_SOURCE_CHARS:,} characters are used."
        self.file_label.configure(text=note, text_color=config.COLOR_TEXT)
        if not self.title_var.get().strip():
            self.title_hint.configure(
                text=f"Leave it blank to call it “{default_title('file', text, name)}”.")
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        text = self.source_text() if self.source_kind != "topic" else ""
        if not text:
            note = ("Your notes show here as they'll look on the cards." if self.source_kind != "topic"
                    else "No preview for a topic: the engine writes it from scratch.")
            self.preview_note.configure(text=note)
            self.preview.configure(text="")
            return
        shown = text[:PREVIEW_CHARS]
        more = len(text) - len(shown)
        self.preview_note.configure(
            text=f"{len(text.split()):,} words" + (", showing the start" if more else ""))
        self.preview.configure(text=shown)

    # Generate the set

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
        problem = set_form_problem(self.title_var.get(), self.source_kind, self.source_text())
        if problem:
            self.feedback_label.configure(text=problem)
            if self.source_kind == "notes":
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
        if self._pending is not None:
            self._generate()

    def _generate(self) -> None:
        study_set, request = self._pending
        self._job += 1
        job = self._job
        self._show_loader(study_set.title)

        def event(e: dict) -> None:
            if job == self._job:
                stage, detail, share = stage_detail(e)
                if stage == "writing" and detail:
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
        self._save(job, study_set, items)

    def _make_empty(self) -> None:
        session = self.app.session or {}
        if not session.get("access_token") or session.get("offline"):
            self.feedback_label.configure(text="Log in with a real account to make study sets.")
            return
        text = self.source_text()
        title = self.title_var.get().strip() or (
            default_title(self.source_kind, text, self.file_name) if text else "My study set")
        study_set = StudySet(title=title, source_kind="manual")
        self._job += 1
        self._show_loader(title)
        self.loader.set_stage("saving")
        self._save(self._job, study_set, [])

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
        self._pending = None
        self.app.views["StudyView"].add_set(study_set)
        self.app.set_status(f"Made {study_set.title}: {len(items)} terms")
        self._show_form()
        self.app.views["StudySetView"].open_for(study_set, back_view="StudyView", items=items,
                                                editing=not items)

    # Form and loader switch

    def _show_loader(self, title: str) -> None:
        self.body.pack_forget()
        self.loader.reset(f"Making “{title}”")
        self.loader.pack(fill="both", expand=True, pady=(10, 0))
        self.app.coach.show_for("")

    def _show_form(self) -> None:
        self.loader.pack_forget()
        if not self.body.winfo_manager():
            self.body.pack(fill="both", expand=True, pady=(config.PADDING, 0))
