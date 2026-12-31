import tkinter as tk
from datetime import date, datetime

import customtkinter as ctk

from app import activity, config
from app.assignments import (
    Assignment, Submission, format_due, format_number, format_time, parse_grade,
)
from app.courses import Course
from app.posts import Post, post_problem
from app.services import (
    SupabaseError,
    create_post,
    delete_post,
    fetch_all_submissions,
    fetch_assignments,
    fetch_courses,
    fetch_enrollments,
    fetch_posts,
    fetch_students,
    save_grade,
)
from app.services.at_once import at_once
from app.views.assignment_view import assignment_error_text
from app.views.base_view import BaseView
from app.widgets import ui
from app.widgets.calendar import MonthCalendar
from app.widgets.composer import Composer
from app.widgets.gradebook import Cell, Column, Gradebook, Row
from app.widgets.nav_rail import NavRail
from app.widgets.sketch import mix, sketch

STUDY_TAB = "Study"
TABS = (STUDY_TAB, "Updates", "Courses", "Grades")  # Study tab first
TAB_ICONS = ("bolt", "note", "board", "star")
SIDE_WIDTH = 312
SIDE_UPCOMING = 4  # Upcoming items before scroll
BUBBLE_TAIL = 22
ROW_ICON = (30, 34)
MARK_COLORS = {
    "overdue": config.COLOR_ERROR, "due": config.COLOR_ACCENT, "done": config.COLOR_BORDER,
}
MISSING_TABLE = ("PGRST205", "42P01")
NO_COURSES = "No courses yet"
TEACHER_LEGEND = (
    "✓ needs a score    L late    M missing    · not due yet    Click a score to change it"
)
STUDENT_LEGEND = "L handed in late.  Your course grade counts scored work only."


class CourseListView(BaseView):

    is_teacher = False
    study_tab = (STUDY_TAB, "bolt")
    empty_text = "No courses yet."
    no_updates_text = "Nothing new yet."
    empty_picture = config.GRAD_CAP_FILE
    _loaded_for: tuple = ()  # Session behind the lists
    _filled_at: tuple = ()  # Time mark of the lists

    def build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self.columnconfigure(1, weight=1)
        self.columnconfigure(0, weight=0)
        # Left nav, main, calendar rail
        self.tab_bar = NavRail(self, "Dashboard", [self.study_tab, *list(zip(TABS, TAB_ICONS))[1:]],
                               self._on_tab,
                               selected=TABS.index("Updates"))
        self.tab_bar.grid(row=0, column=0, sticky="ns", padx=(0, config.PADDING))
        self.main = ui.panel(self, strokes=2)
        self.main.grid(row=0, column=1, sticky="nsew", padx=(0, config.PADDING))
        self.side = ui.panel(self, width=SIDE_WIDTH)
        self.side.grid(row=0, column=2, sticky="ns")
        self.side.pack_propagate(False)

        head = ctk.CTkFrame(self.main, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(18, 0))
        self.greeting_label = ui.title_label(head, "", font=config.FONT_HEADING)
        self.greeting_label.pack(anchor="w")
        self.summary_label = ui.split_label(head, "")
        self.summary_label.pack(anchor="w", pady=(2, 0))
        tiles = ctk.CTkFrame(self.main, fg_color="transparent")
        tiles.pack(fill="x", padx=24, pady=(14, 4))
        self.stat_values: dict[str, ctk.CTkLabel] = {}
        for (key, note, icon), color in zip(self.stat_cards(), ui.TILE_COLORS):
            tile, value, _note = ui.stat_tile(tiles, icon, note, icon_color=color,
                                              command=lambda k=key: self._open_stat(k))
            self.stat_values[key] = value
        ui.flow(tiles, 140)()
        self.tiles = tiles
        self._cramped = False
        ui.on_cramped(self.main, 540, self._squeeze)
        self.section_bar = ctk.CTkFrame(self.main, fg_color="transparent", height=44)
        self.section_bar.pack(fill="x", padx=24, pady=(6, 6))
        self.section_bar.pack_propagate(False)
        self.section_label = ui.split_label(self.section_bar, "Updates", muted=False,
                                            font=config.FONT_CARD_TITLE)
        self.section_label.pack(side="left")
        self.course_actions = ctk.CTkFrame(self.section_bar, fg_color="transparent")
        self.build_course_actions(self.course_actions)

        self.tab_area = ctk.CTkFrame(self.main, fg_color="transparent")
        self.tab_area.pack(fill="both", expand=True, padx=(24, 14), pady=(0, 16))
        # Study tab opens screen
        self.tab_frames = {
            name: ctk.CTkFrame(self.tab_area, fg_color="transparent")
            for name in TABS if name != STUDY_TAB
        }
        self._tab_index = TABS.index("Updates")

        updates = self.tab_frames["Updates"]
        if self.is_teacher:
            self._build_composer(updates)
        self.updates_message = ui.body_label(updates, muted=True)
        self.updates_message.pack(anchor="w")
        self.updates_list = ui.scrollable(updates)
        self.updates_list.pack(fill="both", expand=True)
        self.updates_empty = ui.EmptyState(updates, self.empty_picture)
        self.updates_pencil = ui.loader(updates, "Loading updates")

        courses_tab = self.tab_frames["Courses"]
        self.courses_message = ui.body_label(courses_tab, muted=True)
        self.courses_frame = ui.scrollable(courses_tab)
        self.courses_frame.pack(fill="both", expand=True)
        self.courses_fill = ui.fill_under(
            self.courses_frame, "board" if self.is_teacher else "stack",
            "Make something for your classes" if self.is_teacher else "Study for a class",
            [("Make a study set", lambda: self._new_study("CreateStudySetView")),
             ("Open Materials", self._open_study)] if self.is_teacher else
            [("Plan for a test", lambda: self._new_study("CreateStudyPlanView")),
             ("Make a study set", lambda: self._new_study("CreateStudySetView"))])
        self.courses_empty = ui.EmptyState(courses_tab, self.empty_picture, *self.empty_action())
        self.courses_pencil = ui.loader(courses_tab, "Loading courses")

        grades = self.tab_frames["Grades"]
        grades_bar = ctk.CTkFrame(grades, fg_color="transparent")
        grades_bar.pack(fill="x", pady=(0, 8))
        self.grades_course_var = tk.StringVar(value="")
        self.grades_picker = ui.option_menu(
            grades_bar, self.grades_course_var, [NO_COURSES], command=self._pick_book
        )
        self.grades_picker.pack(side="left")
        self.grades_summary = ui.split_label(grades_bar)
        self.grades_summary.pack(side="left", padx=(14, 0))
        self.grades_message = ui.body_label(grades, muted=True)
        self.grades_empty = ui.EmptyState(grades, config.ASSIGNMENT_ICON_FILE)
        self.grades_pencil = ui.loader(grades, "Adding up grades")
        self.gradebook = Gradebook(
            grades,
            corner="Student" if self.is_teacher else "Assignment",
            side_width=180 if self.is_teacher else 226,
            on_edit=self._on_grade_edit if self.is_teacher else None,
            on_column=self._open_assignment_id if self.is_teacher else None,
            on_row=None if self.is_teacher else self._open_assignment_id,
        )
        self.grades_footer = ctk.CTkFrame(grades, fg_color="transparent")
        self.grades_footer.pack(side="bottom", fill="x", pady=(6, 0))
        self.grades_error = ui.error_label(self.grades_footer, font=config.FONT_SMALL)
        self.grades_error.pack(anchor="w")
        legend = self.grades_legend = ui.body_label(
            self.grades_footer, TEACHER_LEGEND if self.is_teacher else STUDENT_LEGEND,
            muted=True, font=config.FONT_SMALL, anchor="w",
        )
        legend.pack(anchor="w")
        ui.wrap_to(legend, self.grades_footer, 8)

        self._build_side()
        self.tab_frames["Updates"].pack(fill="both", expand=True)

        self.courses: list[Course] = []
        self.assignments: list[Assignment] = []
        self.submissions: list[Submission] = []
        self.names: dict[str, str] = {}
        self.posts: list[Post] = []
        self.posts_missing = False
        self.roster: dict[str, list[str]] = {}
        self.books: list = []
        self._grades_pick = ""
        self._book_labels: dict[str, int] = {}
        self._activity_ready = False
        self._update_count = 0
        self._load_id = 0
        self._activity_id = 0

    def _build_composer(self, master) -> None:
        self.post_course_var = tk.StringVar(value=NO_COURSES)
        self.composer = Composer(master, "Announce something to a class", self._post_update,
                                 self.post_course_var)
        self.composer.pack(fill="x", padx=(0, 10), pady=(0, 12))
        self.post_course_menu = self.composer.course_menu
        self.post_box = self.composer.box
        self.post_btn = self.composer.post_btn
        self.post_error = self.composer.error
        self._post_courses: dict[str, Course] = {}

    # Short windows need the room
    def _squeeze(self, short: bool) -> None:
        self._cramped = short
        self._show_tiles()
        if short:
            self.grades_legend.pack_forget()
        else:
            self.grades_legend.pack(anchor="w")

    # Teacher gradebook takes the tile room
    def _show_tiles(self) -> None:
        if self._cramped or (self.is_teacher and TABS[self._tab_index] == "Grades"):
            self.tiles.pack_forget()
        else:
            self.tiles.pack(fill="x", padx=24, pady=(14, 4), before=self.section_bar)

    def _open_stat(self, key: str) -> None:
        if key == "upcoming":
            self._open_calendar()
            return
        if key == "to_score":
            self._pick_waiting_book()
        tab = {"courses": "Courses", "updates": "Updates"}.get(key, "Grades")
        self.tab_bar.select(TABS.index(tab))

    # First course with unscored work
    def _pick_waiting_book(self) -> None:
        label = next((name for name, index in self._book_labels.items()
                      if self.books[index].count(activity.TURNED_IN)), None)
        if label is not None:
            self.grades_course_var.set(label)
            self._pick_book(label)

    # Summary card key, note, icon
    def stat_cards(self) -> tuple:
        return (("courses", "Courses", "board"), ("upcoming", "Due Soon", "calendar"),
                ("overdue", "Overdue", "clipboard"), ("updates", "New Updates", "note"))

    def build_course_actions(self, bar) -> None:
        """New course action"""

    def empty_action(self) -> tuple:
        return ()

    def _build_side(self) -> None:
        title = ui.title_label(self.side, "Calendar", font=config.FONT_HEADING)
        title.configure(cursor="hand2")
        title.pack(anchor="w", padx=18, pady=(14, 0))
        title.bind("<Button-1>", lambda _e: self._open_calendar())

        self.side_calendar = MonthCalendar(
            self.side, on_pick=lambda _d: self._fill_day(), cell_size=33,
            title_font=config.FONT_CARD_TITLE,
        )
        self.side_calendar.pack(padx=8, pady=(2, 0))

        self.calendar_btn = ui.link_button(self.side, "Open the full calendar", self._open_calendar)
        self.calendar_btn.pack(side="bottom", anchor="w", padx=14, pady=(0, 12))
        events = ui.scrollable(self.side)
        events.pack(fill="both", expand=True, padx=8, pady=4)
        self.side_fill = ui.fill_under(events, "check", "Nothing else coming up", size=56,
                                       wrap=220)
        self.day_heading = ctk.CTkLabel(
            events, text="", font=config.FONT_CARD_TITLE, text_color=config.COLOR_TEXT, anchor="w",
        )
        self.day_heading.pack(anchor="w", padx=6)
        self.day_list = ctk.CTkFrame(events, fg_color="transparent")
        self.day_list.pack(fill="x")
        self.overdue_heading = ctk.CTkLabel(
            events, text="To Score" if self.is_teacher else "Overdue", font=config.FONT_CARD_TITLE,
            text_color=config.COLOR_TEXT if self.is_teacher else config.COLOR_ERROR, anchor="w",
        )
        self.overdue_heading.pack(anchor="w", padx=6, pady=(8, 0))
        self.overdue_list = ctk.CTkFrame(events, fg_color="transparent")
        self.overdue_list.pack(fill="x")
        self.upcoming_heading = ctk.CTkLabel(
            events, text="Coming Up", font=config.FONT_CARD_TITLE, text_color=config.COLOR_TEXT,
            anchor="w",
        )
        self.upcoming_list = ctk.CTkFrame(events, fg_color="transparent")
        self.assigned_icon = ui.assignment_icon(ROW_ICON)
        self.overdue_icon = ui.assignment_icon(ROW_ICON, overdue=True)
        self._calendar_message = ""

    def on_show(self) -> None:
        self.app.home_dashboard = type(self).__name__
        user = self.app.current_user or "Guest"
        self.app.set_status(f"Signed in as {user}")
        hour = datetime.now().hour
        part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
        self.greeting_label.configure(text=f"Good {part}, {self.app.current_user or 'there'}")
        # Same person keeps the page while it refreshes
        session = self.app.session or {}
        key = (self.app.current_user, session.get("access_token"))
        keep = bool(session) and self._loaded_for == key and self._activity_ready
        self._loaded_for = key
        self._load_courses(keep and bool(self.courses))
        self._load_activity(keep)

    # Everything the lists show
    def _look(self) -> str:
        return repr((self.courses, self.assignments, self.submissions, self.names, self.roster,
                     self.posts, self.posts_missing))

    def _open_study(self) -> None:
        self.app.views["StudyView"].open_for(type(self).__name__, self.is_teacher)

    # Straight into making something
    def _new_study(self, name: str) -> None:
        self.app.views["StudyView"].prime(self.is_teacher, self.courses)
        if name == "CreateStudyPlanView":
            self.app.views[name].open_for(self.courses, back_view=type(self).__name__)
        else:
            self.app.views[name].open_for(back_view=type(self).__name__)

    def _on_tab(self, index: int) -> None:
        if TABS[index] == STUDY_TAB:
            # Reset underline on return
            self.tab_bar.select(self._tab_index, notify=False)
            self._open_study()
            return
        self._tab_index = index

        def change() -> None:
            self._show_section_label()
            self._show_tiles()
            if TABS[index] == "Courses":
                self.course_actions.pack(side="right")
            else:
                self.course_actions.pack_forget()
            for frame in self.tab_frames.values():
                frame.pack_forget()
            self.tab_frames[TABS[index]].pack(fill="both", expand=True)

        self.app.animator.swap(change)
        self.app.set_status(TABS[index])

    # Grades with this course picked
    def open_grades(self, course: Course) -> None:
        self._grades_pick = course.title
        if self._activity_ready:
            self._fill_grades("")
        self.tab_bar.select(TABS.index("Grades"))
        self.app.show_view(type(self).__name__)

    def _open_calendar(self) -> None:
        self.app.views["CalendarView"].open_for(type(self).__name__, self.is_teacher)

    def _load_courses(self, keep: bool = False) -> None:
        self._load_id += 1
        load_id = self._load_id
        if not keep:
            self._show_courses([], "", loading=True)
        if not self.app.session:
            self.courses_message.configure(text="Log in again to see your courses.")
            return
        if self.app.session.get("offline"):
            self._show_courses([], OFFLINE_TEXT)
            return

        token = self.app.session["access_token"]
        self.app.run_in_background(
            lambda: fetch_courses(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token),
            lambda rows, error: self._on_courses_loaded(load_id, rows, error),
        )

    def _on_courses_loaded(
        self, load_id: int, rows: list[dict] | None, error: SupabaseError | None
    ) -> None:
        if load_id != self._load_id:  # Drop stale loads
            return
        if error is not None:
            self._show_courses([], course_error_text(error))
            self.app.set_status("Couldn't load courses")
            return
        courses = [Course.from_row(row) for row in rows or []]
        if courses and courses == self.courses:
            return
        self._show_courses(courses, "" if courses else self.empty_text)
        if self._activity_ready:
            self._fill_grades("")

    def _show_courses(self, courses: list[Course], message: str, loading: bool = False) -> None:
        self.courses = courses
        self.courses_message.configure(text=message)
        # Swap outer frame
        ui.show_body(self.courses_frame._parent_frame, self.courses_empty,
                     message if message == self.empty_text else "", self.courses_message,
                     pencil=self.courses_pencil, loading=loading)
        # One New course button
        button = getattr(self, "new_course_btn", None)
        if button is not None:
            if message == self.empty_text:
                button.pack_forget()
            elif not button.winfo_manager():
                button.pack(side="right")
        self._fill_courses()
        self._fill_stats()
        if self.is_teacher:
            self._sync_composer()

    def _fill_courses(self) -> None:
        ui.fill_course_grid(self.courses_frame, self.courses, self._on_open_course,
                            self._course_meta, self._course_due)

    def _open_work(self, course: Course) -> list[Assignment]:
        work = [a for a in self.assignments if a.course_id == course.id]
        return activity.calendar_lists(work, self.submissions, self.is_teacher, limit=None)[0]

    # Card headline, next deadline
    def _course_due(self, course: Course) -> str:
        if not self._activity_ready:
            return ""
        ahead = self._open_work(course)
        return ahead[0].title if ahead else "Nothing due"

    def _course_meta(self, course: Course) -> str:
        if not self._activity_ready:
            return ""
        ahead = self._open_work(course)
        waiting = sum(len(work) for a, work in self._to_score() if a.course_id == course.id)
        if waiting:
            when = f"Due {short_date(ahead[0])}{ui.SEPARATOR}" if ahead else ""
            return f"{when}{waiting} to score"
        if ahead:
            more = f"{ui.SEPARATOR}{len(ahead) - 1} more" if len(ahead) > 1 else ""
            return f"Due {format_due(ahead[0].due_at)}{more}"
        total = sum(1 for a in self.assignments if a.course_id == course.id)
        return f"{total} assignment{'' if total == 1 else 's'}"

    # Assignments with unscored hand-ins
    def _to_score(self) -> list[tuple[Assignment, list[Submission]]]:
        if not self.is_teacher:
            return []
        waiting = activity.by_assignment([s for s in self.submissions if s.grade is None])
        return [(a, waiting[a.id]) for a in self.assignments if a.id in waiting]

    def _on_open_course(self, course: Course) -> None:
        page = self.app.views["CourseView"]
        page.set_course(course, back_view=type(self).__name__)
        page.show_tab("Upcoming")
        self.app.show_view("CourseView")
        self.app.set_status(f"Opened {course.title}")

    def _load_activity(self, keep: bool = False) -> None:
        self._activity_id += 1
        load_id = self._activity_id
        if not keep:
            self.assignments, self.submissions, self.names = [], [], {}
            self.posts, self.roster, self.posts_missing = [], {}, False
            self._activity_ready = False
        session = self.app.session
        if not session or session.get("offline"):
            text = OFFLINE_TEXT if session else "Log in again to see updates."
            self._show_activity(text)
            return
        if not keep:
            self._show_activity(LOADING)
        token = session["access_token"]
        is_teacher = self.is_teacher

        def work() -> tuple:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY

            # older projects may not have the posts table yet
            def posts() -> list[dict] | None:
                try:
                    return fetch_posts(url, key, token)
                except SupabaseError as exc:
                    if exc.code not in MISSING_TABLE:
                        raise
                    return None

            return tuple(at_once(
                lambda: fetch_assignments(url, key, token),
                lambda: fetch_all_submissions(url, key, token),
                lambda: fetch_students(url, key, token) if is_teacher else [],
                lambda: fetch_enrollments(url, key, token) if is_teacher else [],
                posts))

        self.app.run_in_background(
            work, lambda result, error: self._on_activity_loaded(load_id, result, error)
        )

    def _on_activity_loaded(self, load_id: int, result, error: SupabaseError | None) -> None:
        if load_id != self._activity_id:
            return
        if error is not None or result is None:
            self._show_activity(assignment_error_text(error, "see these updates"))
            return
        rows, submission_rows, students, enrollments, post_rows = result
        before = (self._filled_at, self._look()) if self._activity_ready else None
        self.assignments = [Assignment.from_row(row) for row in rows]
        self.submissions = [Submission.from_row(row) for row in submission_rows]
        self.names = {s["id"]: s["username"] for s in students}
        self.roster = {}
        for row in enrollments:
            self.roster.setdefault(str(row["course_id"]), []).append(row["student_id"])
        self.posts_missing = post_rows is None
        self.posts = [Post.from_row(row) for row in post_rows or []]
        self._activity_ready = True
        self._filled_at = activity.time_mark(a.due_at for a in self.assignments)
        if before == (self._filled_at, self._look()):
            return
        self._show_activity("")
        self._fill_courses()
        if self.is_teacher:
            self._sync_composer()

    def _show_activity(self, message: str) -> None:
        self._fill_updates(message)
        self._fill_grades(message)
        self._fill_calendar(message)
        self._fill_stats()

    # Summary cards and counts
    def stat_numbers(self) -> dict[str, int]:
        assigned, overdue = activity.calendar_lists(
            self.assignments, self.submissions, self.is_teacher, limit=None
        )
        return {"courses": len(self.courses), "upcoming": len(assigned),
                "overdue": len(overdue), "updates": self._update_count,
                "to_score": sum(1 for s in self.submissions if s.grade is None)}

    def _fill_stats(self) -> None:
        ready = self._activity_ready
        numbers = self.stat_numbers()
        for key, label in self.stat_values.items():
            if key != "courses" and not ready:
                ui.show_stat(label, "–", text_color=config.COLOR_TEXT)
                continue
            value = numbers.get(key, 0)
            warn = key == "overdue" and value
            ui.show_stat(label, str(value), text_color=config.COLOR_ERROR if warn
                         else config.COLOR_ACCENT if value else config.COLOR_TEXT_MUTED)
        today = date.today()
        summary = [f"{today:%A}, {today:%B} {today.day}"]
        if ready and self.is_teacher and numbers["to_score"]:
            waiting = numbers["to_score"]
            summary.append(f"{waiting} hand-in{'' if waiting == 1 else 's'} to score")
        elif ready and not self.is_teacher and numbers["overdue"]:
            summary.append(f"{numbers['overdue']} overdue, start there")
        self.summary_label.configure(text=" | ".join(summary))
        self.tab_bar.set_count(TABS.index("Updates"), self._update_count if ready else None)
        self.tab_bar.set_count(TABS.index("Courses"), len(self.courses))
        self._show_section_label()

    def _show_section_label(self) -> None:
        name = TABS[self._tab_index]
        count = {"Updates": self._update_count if self._activity_ready else 0,
                 "Courses": len(self.courses)}.get(name)
        self.section_label.configure(text=f"{name} | {count}" if count else name)

    def _fill_updates(self, message: str) -> None:
        for child in self.updates_list.winfo_children():
            child.destroy()
        updates = [] if message else activity.build_updates(
            self.assignments, self.submissions, self.names, self.is_teacher, self.posts
        )
        self._update_count = len(updates)
        empty = "" if message or updates else self.no_updates_text
        loading = message == LOADING
        self.updates_message.configure(text="" if loading else message or empty)
        ui.show_body(self.updates_list._parent_frame, self.updates_empty, empty,
                     self.updates_message, label_pad=6, pencil=self.updates_pencil,
                     loading=loading)
        for index, update in enumerate(updates):
            self._add_bubble(index, update)

    def _add_bubble(self, index: int, update: activity.Update) -> None:
        post = update.post
        mine = post is not None and self.is_teacher
        base = config.COLOR_ACCENT if post else config.COLOR_ACCENT_SOFT
        color = mix(base, config.COLOR_BORDER, min(index / 5, 1) * 0.75)
        bubble = ctk.CTkFrame(
            self.updates_list, fg_color="transparent", corner_radius=config.RADIUS_CARD,
            border_width=0, border_color=color,
        )
        sketch(bubble, width=2.0, tail=BUBBLE_TAIL, tail_right=mine, color=color, hover=True,
               hover_color=config.COLOR_PURPLE)
        bubble.pack(fill="x", anchor="w", padx=(60, 0) if mine else (0, 60), pady=(0, 8))
        clickable = [bubble]
        top_pad = 18
        if post is not None:
            course = post.course_title or "your course"
            kicker = f"You posted to {course}" if mine else f"Your teacher posted in {course}"
            label = ctk.CTkLabel(
                bubble, text=kicker, font=(config.FONT_SANS_BOLD, 12, "bold"),
                text_color=config.COLOR_ACCENT_SOFT, anchor="w",
            )
            label.pack(anchor="w", padx=26, pady=(14, 0))
            clickable.append(label)
            top_pad = 2
        text = ctk.CTkLabel(
            bubble, text=update.text, font=(config.FONT_SANS, 17), text_color=config.COLOR_TEXT,
            justify="left", anchor="w", wraplength=520,
        )
        text.pack(anchor="w", padx=26, pady=(top_pad, 2))
        ui.wrap_to(text, bubble, 60)
        foot = ctk.CTkFrame(bubble, fg_color="transparent")
        foot.pack(fill="x", padx=26, pady=(0, 16 + BUBBLE_TAIL))
        when = ctk.CTkLabel(
            foot, text=format_due(update.when), font=config.FONT_SMALL,
            text_color=config.COLOR_TEXT_MUTED, anchor="w",
        )
        when.pack(side="left")
        clickable += [text, when, foot]
        if mine:
            # Set command after creation
            delete = ui.link_button(foot, "Delete", lambda: None, font=config.FONT_SMALL)
            ui.ask_twice(delete, lambda b=delete, p=post: self._delete_post(b, p))
            delete.pack(side="right")
        if update.assignment is not None:
            action = lambda _e, a=update.assignment: self._open_assignment(a)
        else:
            action = lambda _e, p=post: self._open_post_course(p)
        for widget in clickable:
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", action)

    def _open_post_course(self, post: Post) -> None:
        course = next((c for c in self.courses if c.id == post.course_id), None)
        if course is not None:
            self._on_open_course(course)

    # Sync course picker
    def _sync_composer(self) -> None:
        labels: dict[str, Course] = {}
        for course in self.courses:
            label = course.title
            # Unique menu labels
            while label in labels:
                label += " "
            labels[label] = course
        self._post_courses = labels
        values = list(labels) or [NO_COURSES]
        self.post_course_menu.configure(values=values)
        if self.post_course_var.get() not in labels:
            self.post_course_var.set(values[0])
        session = self.app.session or {}
        if session.get("offline"):
            reason = "Log in with a real account to post."
        elif self.posts_missing:
            reason = "Posting isn't set up yet. Run supabase/create_posts_table.sql in Supabase."
        elif not labels:
            reason = "Make a course first, then post updates to it."
        else:
            reason = ""
        self.composer.avatar.show(self.app.current_user or "")
        self.composer.lock(reason)

    def _post_update(self) -> None:
        body = self.composer.text()
        course = self._post_courses.get(self.post_course_var.get())
        problem = post_problem(body, course.id if course else "")
        if problem:
            self.composer.refuse(problem)
            return
        session = self.app.session
        if not session or session.get("offline"):
            return
        self.composer.say("")
        ui.set_enabled(self.post_btn, False)
        self.app.set_status("Posting...")
        token = session["access_token"]
        self.app.run_in_background(
            lambda: create_post(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, course.id, body),
            lambda row, error: self._on_posted(course, row, error),
        )

    def _on_posted(self, course: Course, row: dict | None, error: SupabaseError | None) -> None:
        ui.set_enabled(self.post_btn, True)
        if error is not None or row is None:
            self.composer.say(post_error_text(error, "post to this course"))
            self.app.set_status("Couldn't post")
            return
        post = Post.from_row(row)
        post.course_title = post.course_title or course.title
        self.posts.insert(0, post)
        self.composer.cancel()
        self.app.set_status(f"Posted to {course.title}")
        self._fill_updates("")

    def _delete_post(self, button, post: Post) -> None:
        session = self.app.session
        if not session or session.get("offline"):
            return
        ui.set_enabled(button, False)
        token = session["access_token"]
        self.app.run_in_background(
            lambda: delete_post(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, post.id),
            lambda _r, error: self._on_post_deleted(post, error),
        )

    def _on_post_deleted(self, post: Post, error: SupabaseError | None) -> None:
        if error is not None:
            self.app.set_status(post_error_text(error, "delete this update"))
            self._fill_updates("")
            return
        self.posts = [p for p in self.posts if p.id != post.id]
        self.app.set_status("Update deleted")
        self._fill_updates("")

    def _fill_grades(self, message: str) -> None:
        if not message and not self._activity_ready:
            return
        if message:
            self.books = []
        elif self.is_teacher:
            self.books = activity.teacher_books(
                [(c.id, c.title) for c in self.courses], self.assignments, self.submissions,
                self.roster, self.names,
            )
        else:
            user_id = (self.app.session or {}).get("user", {}).get("id", "")
            self.books = activity.student_books(
                self.assignments, self.submissions, user_id, [(c.id, c.title) for c in self.courses]
            )
        labels: dict[str, int] = {}
        for index, book in enumerate(self.books):
            label = book.title
            while label in labels:
                label += " "
            labels[label] = index
        self._book_labels = labels
        values = list(labels) or [NO_COURSES]
        self.grades_picker.configure(values=values)
        # Reloads keep the picked course
        if self._grades_pick in labels:
            self.grades_course_var.set(self._grades_pick)
        elif self.grades_course_var.get() not in labels:
            self.grades_course_var.set(values[0])
        ui.set_enabled(self.grades_picker, bool(labels))
        self._show_book(message)

    def _pick_book(self, label: str) -> None:
        self._grades_pick = label
        self._show_book()

    def current_book(self):
        index = self._book_labels.get(self.grades_course_var.get())
        return self.books[index] if index is not None else None

    def _show_book(self, message: str = "") -> None:
        book = self.current_book()
        empty = ""
        if not message:
            if book is None:
                empty = "No courses yet."
            elif self.is_teacher and not book.students:
                empty = "No students in this course yet. Add some from the course page."
            elif not self.is_teacher and not book.marks:
                empty = "No assignments in this course yet."
            elif self.is_teacher and not book.assignments:
                empty = "No assignments in this course yet."
        loading = message == LOADING
        self.grades_message.configure(text="" if loading else message or empty)
        ui.show_body(self.gradebook, self.grades_empty, empty, self.grades_message, label_pad=4,
                     pencil=self.grades_pencil, loading=loading)
        if message or empty:
            self.gradebook.pack_forget()
            self.grades_summary.configure(text="")
            return
        if self.is_teacher:
            self._show_teacher_book(book)
        else:
            self._show_student_book(book)

    def _show_teacher_book(self, book: activity.TeacherBook) -> None:
        # Few columns, room for full titles
        width = 160 if len(book.assignments) < 3 else 110
        columns = [
            Column(a.title, f"{short_date(a)}  |  {format_number(a.points)} pts", key=a.id,
                   width=width)
            for a in book.assignments
        ]
        columns.append(Column("Overall", "points earned", width=116, strong=True))
        rows = [
            Row(name, [teacher_cell(mark) for mark in marks] + [overall_cell(total)], key=student_id)
            for (student_id, name), marks, total in zip(book.students, book.marks, book.totals)
        ]
        footer_cells = []
        for index in range(len(book.assignments)):
            mean = book.column_average(index)
            footer_cells.append(Cell(f"{mean:.0f}%" if mean is not None else "", tone="muted"))
        overall = book.class_average
        footer_cells.append(Cell(
            f"{overall:.1f}% {activity.letter(overall)}" if overall is not None else "not scored",
            tone="" if overall is not None else "muted",
        ))
        self.gradebook.set_data(columns, rows, Row("Class average", footer_cells))
        waiting, missing = book.count(activity.TURNED_IN), book.count(activity.MISSING)
        self.grades_summary.configure(
            text=f"{waiting} to score  |  {missing} missing" if waiting or missing
            else "Nothing to score yet")

    def _show_student_book(self, book: activity.StudentBook) -> None:
        columns = [
            Column("Due", width=84), Column("Status", width=112),
            Column("Score", width=96), Column("Percent", width=92, strong=True),
        ]
        rows = [Row(mark.assignment.title, student_cells(mark), key=mark.assignment.id)
                for mark in book.marks]
        standing = book.standing
        possible = standing.possible
        footer = Row("Course grade", [
            Cell(""),
            Cell(f"{book.count(activity.MISSING)} missing", tone="muted"),
            Cell(f"{format_number(round(standing.earned, 2))}/{format_number(possible)}"
                 if possible else "", tone="muted"),
            overall_cell(standing),
        ])
        self.gradebook.set_data(columns, rows, footer)
        self.grades_summary.configure(
            text=f"Course grade {standing.text()}" if standing.text() else "No scores yet"
        )

    def _on_grade_edit(self, key, text: str):
        assignment_id, student_id = key
        assignment = next((a for a in self.assignments if a.id == assignment_id), None)
        submission = next(
            (s for s in self.submissions
             if s.assignment_id == assignment_id and s.student_id == student_id), None
        )
        session = self.app.session
        if assignment is None or submission is None or not session or session.get("offline"):
            return "That hand-in is gone. Reload the dashboard."
        grade = None
        if text:
            grade = parse_grade(text, assignment.points)
            if grade is None:
                problem = f"Enter a score from 0 to {format_number(assignment.points)}."
                self.grades_error.configure(text=problem)
                return problem
        self.grades_error.configure(text="")
        self.app.set_status(f"Saving {assignment.title}...")
        token = session["access_token"]
        self.app.run_in_background(
            lambda: save_grade(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                               assignment_id, student_id, grade),
            lambda _row, error: self._on_grade_saved(submission, grade, error),
        )
        # Show cell before save
        late = "L" if submission.is_late(assignment) else ""
        shown = format_number(grade) if grade is not None else "✓"
        return Cell(shown, tone="muted", badge=late, key=key,
                    edit_text=format_number(grade) if grade is not None else "")

    def _on_grade_saved(self, submission: Submission, grade, error: SupabaseError | None) -> None:
        if error is not None:
            self.grades_error.configure(text=assignment_error_text(error, "grade this work"))
            self.app.set_status("Couldn't save the score")
        else:
            submission.grade = grade
            self.app.set_status("Score saved")
        self._fill_grades("")

    def _open_assignment_id(self, assignment_id) -> None:
        assignment = next((a for a in self.assignments if a.id == assignment_id), None)
        if assignment is not None:
            self._open_assignment(assignment)

    # Outline due days
    def _fill_calendar(self, message: str) -> None:
        self._calendar_message = message
        if message:
            self.side_calendar.set_marks([])
        else:
            marks = activity.calendar_marks(self.assignments, self.submissions, self.is_teacher)
            self.side_calendar.set_marks(marks, {day: MARK_COLORS[state] for day, state in marks.items()})
        if self.side_calendar.selected is None:
            self.side_calendar.select(date.today())
        self._fill_day()

    def _fill_day(self) -> None:
        for frame in (self.day_list, self.overdue_list, self.upcoming_list):
            for child in frame.winfo_children():
                child.destroy()
        day = self.side_calendar.selected or date.today()
        when = "Today" if day == date.today() else f"{day:%a %b} {day.day}"
        self.day_heading.configure(text=f"Due {when}")
        if self._calendar_message:
            ui.body_label(self.day_list, "Nothing to show yet.", muted=True).pack(anchor="w", padx=6)
            self._show_section(self.overdue_heading, self.overdue_list, False)
            self._show_section(self.upcoming_heading, self.upcoming_list, False)
            return
        items = activity.due_on(day, self.assignments, self.submissions, self.is_teacher)
        if not items:
            ui.body_label(self.day_list, "Nothing due.", muted=True).pack(anchor="w", padx=6)
        for assignment, state in items:
            self._add_calendar_row(self.day_list, assignment, state)
        assigned, overdue = activity.calendar_lists(
            self.assignments, self.submissions, self.is_teacher
        )
        waiting = self._to_score()
        self._show_section(self.overdue_heading, self.overdue_list,
                           bool(waiting if self.is_teacher else overdue))
        if self.is_teacher:
            for assignment, work in waiting:
                self._add_calendar_row(self.overdue_list, assignment, "due",
                                       note=f"{len(work)} to score")
        else:
            for assignment in overdue:
                self._add_calendar_row(self.overdue_list, assignment, "overdue", with_date=True)
        # Skip picked day
        upcoming = [a for a in assigned if a.due_at.astimezone().date() != day][:SIDE_UPCOMING]
        self._show_section(self.upcoming_heading, self.upcoming_list, bool(upcoming))
        for assignment in upcoming:
            self._add_calendar_row(self.upcoming_list, assignment, "due", with_date=True)

    @staticmethod
    def _show_section(heading, rows, shown: bool) -> None:
        # Hide empty list frame
        for widget in (heading, rows):
            widget.pack_forget()
        if shown:
            heading.pack(anchor="w", padx=6, pady=(8, 0))
            rows.pack(fill="x")

    def _add_calendar_row(
        self, frame, assignment: Assignment, state: str, with_date: bool = False, note: str = ""
    ) -> None:
        late = state == "overdue"
        row = ctk.CTkFrame(frame, fg_color="transparent", corner_radius=10)
        row.pack(fill="x", pady=2)
        icon = ctk.CTkLabel(row, text="", image=self.overdue_icon if late else self.assigned_icon)
        icon.pack(side="left", padx=(4, 10))
        texts = ctk.CTkFrame(row, fg_color="transparent")
        texts.pack(side="left", fill="x", expand=True)
        if late:
            color = config.COLOR_ERROR
        elif state == "due":
            color = config.COLOR_TEXT
        else:
            color = config.COLOR_TEXT_MUTED
        title = ctk.CTkLabel(
            texts, text=("✓ " if not state else "") + assignment.title, font=config.FONT_BODY,
            anchor="w", text_color=color, height=22,
        )
        title.pack(anchor="w")
        line = ctk.CTkFrame(texts, fg_color="transparent")
        line.pack(anchor="w")
        parts = []
        if assignment.course_title:
            parts.append((assignment.course_title, config.COLOR_ACCENT_SOFT))
        due = assignment.due_at.astimezone()
        when = f"{due:%b} {due.day}  {format_time(due)}" if with_date else format_time(due)
        parts.append((note or when, config.COLOR_TEXT_MUTED))
        labels = []
        for index, (text, tone) in enumerate(parts):
            label = ctk.CTkLabel(line, text=text, font=config.FONT_SMALL, text_color=tone, height=16)
            label.pack(side="left", padx=(0 if index == 0 else 10, 0))
            labels.append(label)
        for widget in (row, icon, texts, title, line, *labels):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _e, a=assignment: self._open_assignment(a))
            widget.bind("<Enter>", lambda _e, r=row: r.configure(fg_color=config.COLOR_HOVER))
            widget.bind("<Leave>", lambda _e, r=row: r.configure(fg_color="transparent"))

    def _open_assignment(self, assignment: Assignment) -> None:
        course = next((c for c in self.courses if c.id == assignment.course_id), None) or Course(
            title=assignment.course_title, description="", id=assignment.course_id
        )
        self.app.views["AssignmentView"].open_for(
            assignment, course, self.is_teacher, back_view=type(self).__name__
        )


LOADING = "Loading..."  # Pencil stand-in text
OFFLINE_TEXT = "The testteach login is offline, so no courses load. Use a real account for data."


def course_error_text(error: SupabaseError) -> str:
    if error.status == 401:
        return "Your session has expired. Log out and sign in again."
    if error.code == "42501" or error.status == 403:
        return "Only teacher accounts can create courses."
    if error.code in ("PGRST205", "42P01"):
        return "The courses table is missing. Run supabase/create_courses_table.sql in Supabase."
    return str(error)


def post_error_text(error: SupabaseError | None, action: str) -> str:
    if error is not None and error.code in MISSING_TABLE:
        return "Posting isn't set up yet. Run supabase/create_posts_table.sql in Supabase."
    return assignment_error_text(error, action)


def short_date(assignment: Assignment) -> str:
    local = assignment.due_at.astimezone()
    return f"{local:%b} {local.day}"


def teacher_cell(mark: activity.Mark) -> Cell:
    late = "L" if mark.late else ""
    key = (mark.assignment.id, mark.student_id)
    if mark.state == activity.GRADED:
        score = format_number(mark.grade)
        return Cell(score, badge=late, key=key, edit_text=score)
    if mark.state == activity.TURNED_IN:
        return Cell("✓", tone="accent", badge=late, key=key)
    if mark.state == activity.MISSING:
        return Cell("M", tone="error")
    return Cell("·", tone="muted")


def overall_cell(standing: activity.Standing) -> Cell:
    text = standing.text()
    return Cell(text, tone="") if text else Cell("not scored", tone="muted")


def student_cells(mark: activity.Mark) -> list[Cell]:
    assignment = mark.assignment
    due = Cell(short_date(assignment), tone="muted")
    late = "L" if mark.late else ""
    points = format_number(assignment.points)
    if mark.state == activity.GRADED:
        percent = mark.submission.percent(assignment)
        return [
            due, Cell("Graded", badge=late),
            Cell(f"{format_number(mark.grade)}/{points}"),
            Cell(f"{percent:.1f}%" if percent is not None else ""),
        ]
    if mark.state == activity.TURNED_IN:
        return [due, Cell("Turned in", tone="soft", badge=late),
                Cell(f"out of {points}", tone="muted"), Cell("")]
    if mark.state == activity.MISSING:
        return [due, Cell("Missing", tone="error"), Cell(f"out of {points}", tone="muted"),
                Cell("")]
    return [due, Cell("Not due yet", tone="muted"), Cell(f"out of {points}", tone="muted"), Cell("")]

