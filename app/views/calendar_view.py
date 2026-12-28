import calendar
from datetime import date, datetime

import customtkinter as ctk

from app import config
from app.assignments import Assignment, format_due, format_time
from app.courses import Course
from app.services import SupabaseError, fetch_assignments
from app.views.assignment_view import assignment_error_text
from app.views.base_view import BaseView
from app.widgets import ui
from app.widgets.calendar import MonthCalendar

UPCOMING_COUNT = 6


class CalendarView(BaseView):

    def build(self) -> None:
        self.back_view = "DashboardView"
        self.is_teacher = False
        self.course: Course | None = None
        self.assignments: list[Assignment] = []
        self._load_id = 0

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, config.PADDING))
        self.heading_label = ui.title_label(header, "Calendar")
        self.heading_label.pack(side="left")
        self.back_btn = ui.secondary_button(
            header, "Back", lambda: self.app.show_view(self.back_view), width=90
        )
        self.back_btn.pack(side="right", anchor="n")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = ctk.CTkFrame(body, fg_color="transparent")
        left.grid(row=0, column=0, sticky="ns", padx=(0, config.PADDING))
        month_panel = ui.panel(left)
        month_panel.pack(fill="x")
        self.calendar = MonthCalendar(month_panel, on_pick=lambda _d: self._refresh_lists(),
                                      cell_size=40, on_month=lambda _y, _m: self._refresh_summary())
        self.calendar.pack(padx=18, pady=(16, 10))
        self.message_label = ui.body_label(month_panel, muted=True, wraplength=320)
        self.message_label.pack(anchor="w", padx=18, pady=(0, 16))
        self.pencil = ui.loader(month_panel, "Finding due dates", small=True)

        summary = self.summary_panel = ui.panel(left)
        summary.pack(fill="both", expand=True, pady=(config.PADDING, 0))
        ui.on_cramped(left, 420, self._squeeze)
        self.summary_heading = ctk.CTkLabel(
            summary, text="", font=config.FONT_CARD_TITLE, text_color=config.COLOR_TEXT
        )
        self.summary_heading.pack(anchor="w", padx=18, pady=(10, 2))
        counts = ctk.CTkFrame(summary, fg_color="transparent")
        counts.pack(fill="x", padx=18)
        self.summary_counts = {}
        for column, (key, label, color) in enumerate((
            ("total", "due", config.COLOR_TEXT),
            ("ahead", "still to come", config.COLOR_ACCENT_SOFT),
            ("past", "past due date", config.COLOR_TEXT_MUTED),
        )):
            counts.columnconfigure(column, weight=1)
            number = ctk.CTkLabel(counts, text="0", font=config.FONT_HEADING, text_color=color,
                                  height=30)
            number.grid(row=0, column=column, sticky="w")
            ui.body_label(counts, label, muted=True, font=config.FONT_SMALL).grid(
                row=1, column=column, sticky="nw"
            )
            self.summary_counts[key] = number
        self.summary_next = ui.body_label(summary, muted=True, wraplength=320)
        self.summary_next.pack(anchor="w", padx=18, pady=(6, 12))

        lists_panel = self.lists_panel = ui.panel(body)
        lists_panel.grid(row=0, column=1, sticky="nsew")
        lists = ui.scrollable(lists_panel)
        lists.pack(fill="both", expand=True, padx=12, pady=12)
        self.day_heading = ui.heading_label(lists)
        self.day_heading.pack(anchor="w", padx=8, pady=(4, 0))
        self.day_list = ctk.CTkFrame(lists, fg_color="transparent")
        self.day_list.pack(fill="x", padx=8)
        upcoming_heading = ui.heading_label(lists, "Coming up")
        upcoming_heading.pack(anchor="w", padx=8, pady=(12, 0))
        self.upcoming_list = ctk.CTkFrame(lists, fg_color="transparent")
        self.upcoming_list.pack(fill="x", padx=8, pady=(0, 8))

        self.assignment_buttons: dict[str, ctk.CTkButton] = {}
        self.icon = ui.assignment_icon((22, 22))

    # No room under the month
    def _squeeze(self, tight: bool) -> None:
        if tight:
            self.summary_panel.pack_forget()
        else:
            self.summary_panel.pack(fill="both", expand=True, pady=(config.PADDING, 0))

    def open_for(self, back_view: str, is_teacher: bool, course: Course | None = None) -> None:
        self.back_view = back_view
        self.is_teacher = is_teacher
        self.course = course
        today = date.today()
        self.calendar.today = today
        self.calendar.select(today)
        self.app.show_view("CalendarView")

    def on_show(self) -> None:
        title = f"Calendar: {self.course.title}" if self.course else "Calendar"
        self.heading_label.configure(text=title)
        self.app.set_status(title)
        self._load()

    def _load(self) -> None:
        self._load_id += 1
        load_id = self._load_id
        self.assignments = []
        self.calendar.set_marks([])
        self._refresh_lists()
        self.pencil.hide()
        if not self.app.session or self.app.session.get("offline"):
            self.message_label.configure(text="Log in with a real account to see due dates.")
            return
        self.message_label.configure(text="")
        self.pencil.show(before=self.message_label, anchor="w", padx=12, pady=(0, 8))
        token = self.app.session["access_token"]
        course_id = self.course.id if self.course else ""
        self.app.run_in_background(
            lambda: fetch_assignments(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, course_id
            ),
            lambda rows, error: self._on_loaded(load_id, rows, error),
        )

    def _on_loaded(self, load_id: int, rows: list[dict] | None, error: SupabaseError | None) -> None:
        if load_id != self._load_id:
            return
        self.pencil.hide()
        if error is not None or rows is None:
            self.message_label.configure(text=assignment_error_text(error, "see these assignments"))
            return
        self.assignments = [Assignment.from_row(row) for row in rows]
        if self.course is not None:
            for each in self.assignments:
                each.course_title = each.course_title or self.course.title
        count = len(self.assignments)
        self.message_label.configure(
            text="Outlined days have work due." if count else "No assignments yet."
        )
        self.calendar.set_marks(a.due_date for a in self.assignments)
        self._refresh_lists()

    def _refresh_lists(self) -> None:
        for frame in (self.day_list, self.upcoming_list):
            for child in frame.winfo_children():
                child.destroy()
        self.assignment_buttons = {}

        day = self.calendar.selected or date.today()
        self.day_heading.configure(text=f"Due {day:%A, %B} {day.day}")
        due_that_day = [a for a in self.assignments if a.due_date == day]
        if not due_that_day:
            ui.body_label(self.day_list, "Nothing due on this day.", muted=True).pack(anchor="w")
        for assignment in due_that_day:
            self._add_row(self.day_list, assignment)

        now = datetime.now().astimezone()
        upcoming = [a for a in self.assignments if a.due_at >= now][:UPCOMING_COUNT]
        if not upcoming:
            ui.body_label(self.upcoming_list, "Nothing coming up.", muted=True).pack(anchor="w")
        for assignment in upcoming:
            self._add_row(self.upcoming_list, assignment, show_day=True)
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        year, month = self.calendar.year, self.calendar.month
        self.summary_heading.configure(text=f"{calendar.month_name[month]} at a glance")
        now = datetime.now().astimezone()
        in_month = [a for a in self.assignments
                    if (a.due_date.year, a.due_date.month) == (year, month)]
        ahead = [a for a in in_month if a.due_at >= now]
        self.summary_counts["total"].configure(text=str(len(in_month)))
        self.summary_counts["ahead"].configure(text=str(len(ahead)))
        self.summary_counts["past"].configure(text=str(len(in_month) - len(ahead)))
        if ahead:
            first = min(ahead, key=lambda a: a.due_at)
            self.summary_next.configure(text=f"Next up: {first.title}, {format_due(first.due_at)}")
        elif in_month:
            self.summary_next.configure(text="Everything this month is past its due date.")
        else:
            self.summary_next.configure(text="Nothing is due this month.")

    def _add_row(self, frame, assignment: Assignment, show_day: bool = False) -> None:
        course = f"{assignment.course_title}: " if assignment.course_title and not self.course else ""
        row = ctk.CTkFrame(frame, fg_color="transparent")
        row.pack(anchor="w", fill="x", pady=2)
        button = ctk.CTkButton(
            row,
            text=f"{course}{assignment.title}",
            image=self.icon,
            compound="left",
            anchor="w",
            font=config.FONT_BODY,
            text_color=config.COLOR_TEXT,
            fg_color="transparent",
            hover_color=config.COLOR_SURFACE,
            width=10,
            command=lambda a=assignment: self._open(a),
        )
        button.pack(side="left")
        when = format_due(assignment.due_at) if show_day else format_time(assignment.due_at.astimezone())
        ui.body_label(row, when, muted=True, font=config.FONT_SMALL).pack(side="left", padx=(12, 0))
        self.assignment_buttons.setdefault(assignment.id, button)

    def _open(self, assignment: Assignment) -> None:
        course = self.course or Course(
            title=assignment.course_title, description="", id=assignment.course_id
        )
        self.app.views["AssignmentView"].open_for(
            assignment, course, self.is_teacher, back_view="CalendarView"
        )
