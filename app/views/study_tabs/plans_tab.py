import customtkinter as ctk

from app import config
from app.study import KINDS, StudyPlan
from app.widgets import ui
from app.widgets.sketch import SketchBar, card_face, sketch

PLAN_COLUMNS = 3
PLAN_CARD_SIZE = (214, 136)


class PlansTab:

    def _build_plans(self, tab) -> None:
        bar = ctk.CTkFrame(tab, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 8))
        ui.heading_label(bar, "Your study plans").pack(side="left")
        self.new_plan_btn = ui.primary_button(bar, "New plan", self.new_plan)
        self.new_plan_btn.pack(side="right")
        self.plans_message = ui.error_label(tab, wraplength=600)
        self.plans_grid = ui.scrollable(tab)
        self.plans_fill = ui.fill_under(
            self.plans_grid, "calendar", "Plan your next test or project",
            [("Plan for it", self.new_plan), ("Start a focus timer", lambda: self.show_tab("Focus"))])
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
            "No study plans yet. Pick a test or project and its date, and say what it covers. "
            "You'll get a roadmap, flashcards, a practice test and Learn mode, made from your "
            "course materials."
        )
        ui.show_body(self.plans_grid._parent_frame, self.plans_empty, empty, self.plans_message)
        # One New plan button
        if empty:
            self.new_plan_btn.pack_forget()
        elif not self.new_plan_btn.winfo_manager():
            self.new_plan_btn.pack(side="right")
        if self.plans_problem and not self.plans:
            self.plans_grid._parent_frame.pack_forget()
        for index, plan in enumerate(self.plans):
            card = self._plan_card(plan)
            row, column = divmod(index, PLAN_COLUMNS)
            card.grid(row=row, column=column, padx=(0, config.PADDING),
                      pady=(0, config.PADDING), sticky="nw")
            self.plan_cards[plan.id or str(index)] = card
        self._fill_home_plans()

    def _plan_card(self, plan: StudyPlan) -> ctk.CTkFrame:
        width, height = PLAN_CARD_SIZE
        card = ctk.CTkFrame(self.plans_grid, width=width, height=height,
                            fg_color=config.COLOR_BLUE_MID,
                            corner_radius=config.RADIUS_CARD, border_width=0,
                            border_color=config.COLOR_BORDER, cursor="hand2")
        card_face(card)
        sketch(card, width=1.4, hover=True, hover_color=config.COLOR_PURPLE)
        card.pack_propagate(False)
        left = plan.days_left()
        tone = config.COLOR_ERROR if left < 0 else (
            config.COLOR_ACCENT if left <= 3 else config.COLOR_ACCENT_SOFT)
        kind = KINDS.get(plan.kind, "Test")
        if plan.class_plan_id:
            kind = f"Class {kind.lower()}"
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
        bar = SketchBar(card, height=6, fg_color=config.COLOR_BLUE_DEEP,
                                 progress_color=config.COLOR_ACCENT, width=width - 36)
        bar.set(plan.percent_done() / 100)
        bar.pack(side="bottom", anchor="w", padx=18, pady=(0, 16))
        widgets.append(bar)
        for widget in [card, *widgets]:
            widget.bind("<Button-1>", lambda _e, p=plan: self.open_plan(p), add="+")
        return card

    def open_plan(self, plan: StudyPlan, mode: str = "", level: int | None = None) -> None:
        self.app.views["StudyPlanView"].open_for(plan, back_view="StudyView", mode=mode,
                                                 level=level)
