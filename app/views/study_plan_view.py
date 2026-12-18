"""One study plan: its roadmap down the left, and flashcards, the practice test and Learn on
the right"""

from datetime import date

import customtkinter as ctk

from app import config
from app.mathtext import plain
from app.services import SupabaseError, delete_study_plan, save_study_progress
from app.study import MODES, StudyPlan
from app.views.base_view import BaseView
from app.widgets import ui
from app.widgets.markdown import Markdown
from app.widgets.sketch import TabBar, sketch
from app.widgets.study_modes import FlashcardDeck, LearnPanel, PracticeTest

ROADMAP_WIDTH = 350
PROGRESS_SAVE_MS = 800
DELETE_ARM_MS = 3000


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
    # Supabase's own "ran out of time" status; its text talks about compute resources
    if error.status in (504, 546):
        return "The study engine took too long this time. Try again in a minute."
    return str(error)


class StudyPlanView(BaseView):
    def build(self) -> None:
        self.plan: StudyPlan | None = None
        self.back_view = "StudyView"
        self.mode_widgets: dict[str, ctk.CTkFrame] = {}
        self.mode_names: list[str] = []
        self.tab_bar: TabBar | None = None
        self.session_vars: dict[int, ctk.BooleanVar] = {}
        self._save_after: str | None = None
        self._disarm_after: str | None = None

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 10))
        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left", fill="x", expand=True)
        self.title_label = ui.title_label(titles, "Study plan")
        self.title_label.pack(anchor="w")
        self.subtitle_label = ui.body_label(titles, muted=True)
        self.subtitle_label.pack(anchor="w")
        self.back_btn = ui.secondary_button(header, "Back", self._go_back, width=90)
        self.back_btn.pack(side="right", anchor="n")
        self.delete_btn = ui.secondary_button(header, "Delete plan", self._on_delete, width=120)
        self.delete_btn.pack(side="right", anchor="n", padx=8)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        self.roadmap_panel = ui.panel(body, width=ROADMAP_WIDTH)
        self.roadmap_panel.grid(row=0, column=0, sticky="ns", padx=(0, config.PADDING))
        self.roadmap_panel.pack_propagate(False)
        ui.heading_label(self.roadmap_panel, "Roadmap").pack(anchor="w", padx=18, pady=(10, 0))
        # the roadmap column is too narrow for a graph: those show as "(graph)" here
        self.summary_label = Markdown(self.roadmap_panel, font=config.FONT_SMALL,
                                      color=config.COLOR_TEXT_MUTED, pictures=False)
        self.summary_label.pack(anchor="w", fill="x", padx=18)
        self.roadmap_bar = ctk.CTkProgressBar(
            self.roadmap_panel, height=8, fg_color=config.COLOR_SURFACE_ALT,
            progress_color=config.COLOR_ACCENT,
        )
        self.roadmap_bar.pack(fill="x", padx=18, pady=(8, 0))
        self.roadmap_label = ui.body_label(self.roadmap_panel, muted=True, font=config.FONT_SMALL)
        self.roadmap_label.pack(anchor="w", padx=18)
        self.roadmap_list = ui.scrollable(self.roadmap_panel)
        self.roadmap_list.pack(fill="both", expand=True, padx=(8, 4), pady=(6, 10))

        self.modes_panel = ui.panel(body, strokes=2)
        self.modes_panel.grid(row=0, column=1, sticky="nsew")
        self.tab_shell = ui.panel(self.modes_panel, radius=26)
        self.tab_shell.pack(anchor="w", padx=18, pady=(14, 8))
        self.mode_area = ctk.CTkFrame(self.modes_panel, fg_color="transparent")
        self.mode_area.pack(fill="both", expand=True, padx=20, pady=(0, 16))
        self.error_label = ui.error_label(self.modes_panel, font=config.FONT_SMALL)
        self.error_label.pack(anchor="w", padx=20, pady=(0, 8))

    # opening

    def open_for(self, plan: StudyPlan, back_view: str = "StudyView", mode: str = "") -> None:
        self.plan = plan
        self.back_view = back_view
        self._build_plan(mode)
        self.app.show_view("StudyPlanView")

    def on_show(self) -> None:
        if self.plan is not None:
            self.app.set_status(f"Studying {self.plan.title}")
            self._refresh_header()

    def _refresh_header(self) -> None:
        plan = self.plan
        assert plan is not None
        self.title_label.configure(text=plan.title)
        parts = [plan.due_text(), f"{plan.due_date:%a %b} {plan.due_date.day}"]
        if plan.course_title:
            parts.insert(0, plan.course_title)
        parts.append(f"{len(plan.sessions)} sessions of {plan.minutes} min")
        self.subtitle_label.configure(text="  ·  ".join(parts))

    def _build_plan(self, mode: str) -> None:
        plan = self.plan
        assert plan is not None
        self._disarm()
        self.error_label.configure(text="")
        self._refresh_header()
        self.summary_label.configure(text=plan.summary)
        self._fill_roadmap()

        for widget in self.mode_widgets.values():
            widget.destroy()
        if self.tab_bar is not None:
            self.tab_bar.destroy()
        self.mode_names = [m for m in MODES if m in plan.modes]
        self.mode_widgets = {}
        for name in self.mode_names:
            if name == "flashcards":
                widget = FlashcardDeck(self.mode_area, plan, self._queue_save)
            elif name == "test":
                widget = PracticeTest(self.mode_area, plan, self._queue_save)
            else:
                widget = LearnPanel(self.mode_area, plan, self._queue_save)
            self.mode_widgets[name] = widget
        labels = [MODES[m] for m in self.mode_names]
        self.tab_bar = TabBar(self.tab_shell, labels, self._on_tab)
        self.tab_bar.pack(padx=(22, 16), pady=(10, 12))
        start = self.mode_names.index(mode) if mode in self.mode_names else 0
        self.show_mode(self.mode_names[start] if self.mode_names else "")

    def _on_tab(self, index: int) -> None:
        self.show_mode(self.mode_names[index])

    def show_mode(self, name: str) -> None:
        for widget in self.mode_widgets.values():
            widget.pack_forget()
        if name not in self.mode_widgets:
            return
        if self.tab_bar is not None:
            self.tab_bar.select(self.mode_names.index(name), notify=False)
        shown = self.mode_widgets[name]
        shown.pack(fill="both", expand=True)
        self.app.animator.play_entrance(shown)

    @property
    def current_mode(self) -> str:
        return next((n for n, w in self.mode_widgets.items() if w.winfo_manager()), "")

    # roadmap

    def _fill_roadmap(self) -> None:
        plan = self.plan
        assert plan is not None
        for child in self.roadmap_list.winfo_children():
            child.destroy()
        self.session_vars = {}
        today = date.today()
        done = plan.done_sessions
        for index, session in enumerate(plan.sessions):
            is_today = session.day == today
            row = ctk.CTkFrame(self.roadmap_list, fg_color="transparent",
                               corner_radius=14, border_width=0,
                               border_color=config.COLOR_ACCENT if is_today
                               else config.COLOR_SURFACE_ALT)
            if is_today:
                sketch(row, width=1.6, color=config.COLOR_ACCENT)
            row.pack(fill="x", pady=(0, 6))
            top = ctk.CTkFrame(row, fg_color="transparent")
            top.pack(fill="x", padx=10, pady=(8, 0))
            var = ctk.BooleanVar(value=index in done)
            self.session_vars[index] = var
            when = "Today" if is_today else f"{session.day:%a %b} {session.day.day}"
            box = ctk.CTkCheckBox(
                top, text=when, variable=var, font=config.FONT_SMALL,
                text_color=config.COLOR_ACCENT if is_today else config.COLOR_TEXT_MUTED,
                fg_color=config.COLOR_ACCENT, hover_color=config.COLOR_ACCENT_SOFT,
                border_color=config.COLOR_BORDER, checkmark_color=config.COLOR_ON_ACCENT,
                corner_radius=6, border_width=2, checkbox_width=20, checkbox_height=20,
                command=lambda i=index: self.set_session_done(i, self.session_vars[i].get()),
            )
            box.pack(side="left")
            if session.mode in self.plan.modes:
                ui.link_button(top, f"{MODES[session.mode]} →",
                               lambda m=session.mode: self.show_mode(m)).pack(side="right")
            title_color = config.COLOR_TEXT_MUTED if index in done else config.COLOR_TEXT
            ctk.CTkLabel(row, text=plain(session.title), font=(config.FONT_SANS_BOLD, 14, "bold"),
                         text_color=title_color, anchor="w", justify="left",
                         wraplength=ROADMAP_WIDTH - 70).pack(anchor="w", padx=14)
            if session.focus:
                ui.body_label(row, plain(session.focus), muted=True, font=config.FONT_SMALL,
                              wraplength=ROADMAP_WIDTH - 70).pack(anchor="w", padx=14)
            for task in session.tasks:
                ui.body_label(row, f"•  {plain(task)}", font=config.FONT_SMALL,
                              wraplength=ROADMAP_WIDTH - 80).pack(anchor="w", padx=(20, 14))
            ctk.CTkFrame(row, fg_color="transparent", height=6).pack()
        self._show_roadmap_progress()

    def _show_roadmap_progress(self) -> None:
        plan = self.plan
        assert plan is not None
        percent = plan.percent_done()
        self.roadmap_bar.set(percent / 100)
        done = len(plan.done_sessions)
        self.roadmap_label.configure(
            text=f"{done} of {len(plan.sessions)} sessions done ({percent}%)"
        )

    def set_session_done(self, index: int, done: bool) -> None:
        if self.plan is None:
            return
        self.plan.set_session_done(index, done)
        if index in self.session_vars and self.session_vars[index].get() != done:
            self.session_vars[index].set(done)
        self._show_roadmap_progress()
        self._queue_save()

    # saving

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
        plan_id, progress = plan.id, dict(plan.progress)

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

    # deleting

    def _disarm(self) -> None:
        if self._disarm_after is not None:
            self.after_cancel(self._disarm_after)
            self._disarm_after = None
        self.delete_btn.configure(text="Delete plan", text_color=config.COLOR_TEXT)

    def _on_delete(self) -> None:
        if self._disarm_after is None:
            self.delete_btn.configure(text="Click to confirm", text_color=config.COLOR_ERROR)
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
        study = self.app.views["StudyView"]
        study.plans = [p for p in study.plans if p is not plan and (not p.id or p.id != plan.id)]
        self.app.set_status(f"Deleted {plan.title}")
        self._save_after = None
        self.app.show_view(self.back_view)
