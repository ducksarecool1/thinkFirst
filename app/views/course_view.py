import random
from datetime import datetime

import customtkinter as ctk
from PIL import Image

from app import activity, config
from app.assignments import Assignment, Submission, format_due, format_number
from app.courses import MAX_FOLDER_NAME_LENGTH, Course, Folder
from app.posts import Post, post_problem
from app.services import (
    SupabaseError, create_folder, create_post, delete_post, fetch_all_submissions,
    fetch_assignments, fetch_class_plans, fetch_enrolled_student_ids, fetch_folders, fetch_posts, fetch_students,
    fetch_study_plans,
)
from app.services.at_once import at_once
from app.study import StudyPlan
from app.study_sets import StudyAssignment
from app.views.assignment_view import assignment_error_text
from app.views.base_view import BaseView
from app.views.class_plan_view import class_plan_error_text
from app.views.course_materials import CourseMaterials
from app.views.study_common import MISSING_TABLE, engine_ready
from app.views.study_plan_view import study_error_text
from app.widgets import ui
from app.widgets.composer import Composer
from app.widgets.sketch import SketchBar, TabBar, card_face, sketch

UPCOMING, CLASSWORK, PEOPLE = "Upcoming", "Classwork", "People"
MATERIALS = "Materials"
FOLDER_ICON_SIZE = (32, 32)
FOLDER_INDENT = 24
ASSIGNMENT_ICON_SIZE = (28, 32)
BANNER_ART = (104, 105)
BANNER_ART_SLIM = (40, 40)
SIDE_WIDTH = 280
UPCOMING_COUNT = 3
PLAN_COUNT = 3
STREAM_PAGE = 8
LOADING_PLANS = "Loading your plans"
LOADING_MATERIALS = "Loading classwork..."  # Pencil stand-in text
LOADING_STREAM = "Loading posts..."
FOLDER_COLORS = {
    "blue": (59, 130, 246),
    "red": (239, 68, 68),
    "orange": (249, 115, 22),
    "yellow": (234, 179, 8),
    "green": (34, 197, 94),
}


def _tint_folder(image: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
    # Recolour by brightness
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    gray = rgba.convert("L")
    max_l = max(1, gray.getextrema()[1])
    channels = [gray.point(lambda v, c=ch: int(c * v / max_l)) for ch in rgb]
    return Image.merge("RGBA", (*channels, alpha))


class SlimTabBar(TabBar):
    BIG = 30


# Clickable assignment card
class WorkRow(ctk.CTkFrame):

    def __init__(self, master, assignment: Assignment, icon, status: str, color: str,
                 command, share: float | None = None) -> None:
        super().__init__(master, fg_color=config.COLOR_BLUE_DEEP, corner_radius=16,
                         border_width=0, border_color=config.COLOR_BORDER, cursor="hand2")
        self.command = command
        card_face(self)
        sketch(self, width=1.3, hover=True, hover_color=config.COLOR_PURPLE)
        mark = ctk.CTkLabel(self, text="", image=icon)
        mark.pack(side="left", padx=(16, 12), pady=(10, 14))
        self.status_label = ui.SplitLabel(self, text=status, font=config.FONT_BODY,
                                          text_color=color)
        self.status_label.pack(side="right", padx=(10, 20), pady=(0, 4))
        parts = []
        if share is not None:
            bar = SketchBar(self, width=110, height=8, fg_color=config.COLOR_SURFACE_ALT)
            bar.set(share)
            bar.pack(side="right", pady=(0, 4))
            parts.append(bar)
        texts = ctk.CTkFrame(self, fg_color="transparent")
        texts.pack(side="left", fill="x", expand=True, pady=(8, 12))
        title = ui.body_label(texts, ui.clip(assignment.title, 60), anchor="w", height=22)
        title.pack(anchor="w")
        due = ctk.CTkLabel(texts, text=f"Due {format_due(assignment.due_at)}", height=16,
                           font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED)
        due.pack(anchor="w")
        for widget in (self, mark, self.status_label, texts, title, due, *parts):
            widget.bind("<Button-1>", lambda _e: self.invoke(), add="+")

    def invoke(self) -> None:
        self.command()


class CourseView(CourseMaterials, BaseView):
    def build(self) -> None:
        self.back_view = "DashboardView"
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        self.can_edit = False
        self.current_tab = UPCOMING
        self.selected_folder: Folder | None = None
        self.assignments: list[Assignment] = []
        self.submissions: list[Submission] = []
        self.posts: list[Post] = []
        self.names: dict[str, str] = {}
        self.roster: list[str] = []
        self.folders_message = ""
        self.assignments_message = ""
        self.stream_message = ""
        self.plans_message = ""
        self.class_plans: list[StudyPlan] = []  # Teacher's, this course
        self._activity_ready = False
        self._waiting: set[str] = set()  # Loads still out
        self._shown_look: str | None = None
        self._stream_room = STREAM_PAGE
        self._short = False
        self._all_plans = False
        self._load_id = 0
        self._activity_id = 0

        self._build_bar()
        self._build_banner()
        self.pages = ctk.CTkFrame(self, fg_color="transparent")
        self.pages.grid(row=2, column=0, sticky="nsew")
        self.tab_frames = {name: ctk.CTkFrame(self.pages, fg_color="transparent")
                           for name in (UPCOMING, CLASSWORK, MATERIALS, PEOPLE)}
        self._build_stream(self.tab_frames[UPCOMING])
        self._build_classwork(self.tab_frames[CLASSWORK])
        self._build_materials(self.tab_frames[MATERIALS])
        self._build_people(self.tab_frames[PEOPLE])
        self.tab_frames[UPCOMING].pack(fill="both", expand=True)
        ui.on_cramped(self, 560, self._squeeze)

    def _build_bar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.back_btn = ui.secondary_button(
            bar, "Back", lambda: self.app.show_view(self.back_view), width=90)
        self.back_btn.pack(side="left")
        self.back_btn.bind("<Return>", lambda _e: self.app.show_view(self.back_view))
        self.tab_shell = ctk.CTkFrame(bar, fg_color="transparent")
        self.tab_shell.pack(side="left", padx=(24, 0))
        self.tab_bar: SlimTabBar | None = None
        self._set_tabs((UPCOMING, CLASSWORK, MATERIALS))
        self.calendar_btn = ui.secondary_button(bar, "Calendar", self._on_calendar, width=110)
        self.calendar_btn.pack(side="right")
        self.grades_btn = ui.secondary_button(bar, "Grades", self._on_grades, width=100)
        self.grades_btn.pack(side="right", padx=(0, 10))

    def _set_tabs(self, names: tuple[str, ...]) -> None:
        if self.tab_bar is not None:
            if tuple(self.tab_bar.tabs) == names:
                return
            self.tab_bar.destroy()
        self.tab_bar = SlimTabBar(self.tab_shell, names, self._on_tab)
        self.tab_bar.pack()

    def _build_banner(self) -> None:
        self.banner = ui.panel(self, strokes=2, fg_color=ui.course_tint(""))
        self.banner.grid(row=1, column=0, sticky="ew", pady=(0, config.PADDING))
        self.image_label = ctk.CTkLabel(self.banner, text="", height=1)
        self.image_label.pack(side="right", padx=(12, 28), pady=(8, 12))
        self.banner_text = ctk.CTkFrame(self.banner, fg_color="transparent")
        self.banner_text.pack(side="left", fill="x", expand=True, padx=(26, 0), pady=(12, 16))
        self.title_label = ctk.CTkLabel(self.banner_text, text="", height=1, anchor="w",
                                        text_color=config.COLOR_TEXT)
        self.title_label.pack(anchor="w")
        self.desc_label = ui.body_label(self.banner_text, wraplength=420)
        ui.wrap_to(self.desc_label, self.banner_text, 0)
        self.stats_label = ui.SplitLabel(
            self.banner_text, text="", font=config.FONT_BODY,
            text_color=config.COLOR_ACCENT_SOFT)
        self.stats_label.pack(anchor="w")

    def _build_stream(self, page) -> None:
        page.columnconfigure(1, weight=1)
        page.rowconfigure(0, weight=1)
        side = ctk.CTkFrame(page, fg_color="transparent", width=SIDE_WIDTH)
        side.grid(row=0, column=0, sticky="ns", padx=(0, config.PADDING))
        side.pack_propagate(False)

        self.left_contrast_box = ui.panel(side)
        self.left_contrast_box.pack(fill="x")
        head = ctk.CTkFrame(self.left_contrast_box, fg_color="transparent")
        head.pack(fill="x", padx=(18, 10), pady=(10, 2))
        ctk.CTkLabel(head, text="Due Soon", font=config.FONT_CARD_TITLE,
                     text_color=config.COLOR_TEXT).pack(side="left")
        self.view_all_btn = ui.link_button(head, "View all", lambda: self.show_tab(CLASSWORK))
        self.view_all_btn.pack(side="right")
        self.upcoming_list = ctk.CTkFrame(self.left_contrast_box, fg_color="transparent")
        self.upcoming_list.pack(anchor="w", fill="x", padx=18, pady=(0, 14))
        self._build_plans(side)

        self.stream_panel = ctk.CTkFrame(page, fg_color="transparent")
        self.stream_panel.grid(row=0, column=1, sticky="nsew")
        self.composer = Composer(self.stream_panel, "Announce something to your class",
                                 self._post)
        self.stream_list = ui.scrollable(self.stream_panel)
        self.stream_empty = ui.EmptyState(self.stream_panel, config.CLASSROOM_FILE)
        self.stream_pencil = ui.loader(self.stream_panel, "Loading posts")
        self.stream_note = ui.body_label(self.stream_panel, muted=True, wraplength=480)
        self.stream_cards: list[ctk.CTkFrame] = []

    def _build_plans(self, side) -> None:
        self.plans_panel = ui.panel(side)
        self.plans_panel.pack(fill="x", pady=(config.PADDING, 0))
        head = ctk.CTkFrame(self.plans_panel, fg_color="transparent")
        head.pack(fill="x", padx=(18, 10), pady=(10, 2))
        self.plans_heading = ctk.CTkLabel(head, text="Your Plans", font=config.FONT_CARD_TITLE,
                                          text_color=config.COLOR_TEXT)
        self.plans_heading.pack(side="left")
        self.new_plan_btn = ui.link_button(head, "New plan", self._on_new_plan)
        self.new_plan_btn.pack(side="right")
        self.plan_list = ctk.CTkFrame(self.plans_panel, fg_color="transparent")
        self.plan_list.pack(fill="x", padx=14, pady=(0, 14))
        self.plan_rows: dict[str, ctk.CTkFrame] = {}

    def _build_classwork(self, page) -> None:
        self.contrast_box = ui.panel(page)
        self.contrast_box.pack(fill="both", expand=True)
        self.folder_controls = ctk.CTkFrame(self.contrast_box, fg_color="transparent")
        self.new_assignment_btn = ui.primary_button(
            self.folder_controls, "New assignment", self._on_new_assignment, width=150)
        self.new_assignment_btn.pack(side="left")
        self.folder_target_label = ui.body_label(self.folder_controls, muted=True)
        self.folder_target_label.pack(side="left", padx=(16, 0))
        self.add_folder_btn = ui.secondary_button(
            self.folder_controls, "Add folder", self._on_add_folder, width=110)
        self.add_folder_btn.pack(side="right")
        self.folder_name_var = ctk.StringVar()
        self.folder_entry = ui.entry(self.folder_controls, self.folder_name_var, width=170)
        self.folder_entry.pack(side="right", padx=(10, 8))
        self.folder_entry.bind("<Return>", lambda _e: self._on_add_folder())
        ui.body_label(self.folder_controls, "New folder", muted=True).pack(side="right")

        self.folder_list = ui.scrollable(self.contrast_box)
        self.folder_list.pack(fill="both", expand=True, padx=(20, 10), pady=(14, 14))
        self.classwork_fill = ui.fill_under(self.folder_list, "cards", size=46)
        self._folder_base_image = Image.open(config.ASSETS_DIR / "250px-Icons8_flat_folder.svg.png")
        self.folder_color = random.choice(list(FOLDER_COLORS))
        self.foldericon = self._make_folder_icon(self.folder_color)
        self.assignment_icon = ui.assignment_icon(ASSIGNMENT_ICON_SIZE)
        self.late_icon = ui.assignment_icon(ASSIGNMENT_ICON_SIZE, overdue=True)
        self.folder_buttons: dict[str, ctk.CTkButton] = {}
        self.assignment_buttons: dict[str, WorkRow] = {}

    def _build_people(self, page) -> None:
        self.people_panel = ui.panel(page)
        self.people_panel.pack(fill="both", expand=True)
        bar = ctk.CTkFrame(self.people_panel, fg_color="transparent")
        bar.pack(fill="x", padx=20, pady=(16, 10))
        self.people_heading = ui.split_label(bar, "Students", muted=False,
                                             font=config.FONT_CARD_TITLE)
        self.people_heading.pack(side="left")
        self.add_students_btn = ui.primary_button(
            bar, "Add students", lambda: self.app.show_view("AddStudentView"), width=130)
        self.people_note = ui.body_label(self.people_panel, muted=True)
        self.people_list = ui.scrollable(self.people_panel)
        self.people_list.pack(fill="both", expand=True, padx=(20, 10), pady=(0, 14))

    # Tab tours start on Upcoming
    def morph_target(self):
        return self.banner

    def coach_key(self) -> str:
        return f"CourseView:{self.current_tab}"

    # Short windows keep the title
    def _squeeze(self, short: bool) -> None:
        self._short = short
        self._shape_banner()
        self._refresh_plans()

    def _shape_banner(self) -> None:
        course = getattr(self, "course", None)
        if course is None:
            return
        slim = self._short or self.current_tab != UPCOMING
        size = BANNER_ART_SLIM if slim else BANNER_ART
        path = course.image_path or config.ASSETS_DIR / config.CLASSROOM_FILE
        self.image_label.configure(image=ctk.CTkImage(light_image=Image.open(path), size=size))
        self.title_label.configure(font=(config.FONT_HANDWRITTEN, 28 if slim else 44))
        self.banner_text.pack_configure(pady=(8, 12) if slim else (12, 16))
        self.desc_label.pack_forget()
        self.stats_label.pack_forget()
        if not slim:
            if course.description:
                self.desc_label.pack(anchor="w", pady=(4, 0))
            self.stats_label.pack(anchor="w", pady=(2, 0))

    def on_show(self) -> None:
        if hasattr(self, "course"):
            self._refresh_plans()
            self._load_activity()
            self._load_materials()

    def show_tab(self, name: str) -> None:
        self.tab_bar.select(self.tab_bar.tabs.index(name))

    def _on_tab(self, index: int) -> None:
        name = self.tab_bar.tabs[index]
        self.current_tab = name
        self.app.animator.swap(self._swap_page)
        self.app.set_status(f"{name}: {self.course.title}")

    def _swap_page(self) -> None:
        for frame in self.tab_frames.values():
            frame.pack_forget()
        self._shape_banner()
        self.tab_frames[self.current_tab].pack(fill="both", expand=True)

    def _make_folder_icon(self, color: str) -> ctk.CTkImage:
        tinted = _tint_folder(self._folder_base_image, FOLDER_COLORS[color])
        return ctk.CTkImage(light_image=tinted, size=FOLDER_ICON_SIZE)

    def set_course(self, course: Course, back_view: str = "DashboardView") -> None:
        old = getattr(self, "course", None)
        same = old is not None and bool(course.id) and old.id == course.id
        # Reopened course keeps its page while it refreshes
        keep = (same and self._activity_ready and self.selected_folder is None
                and self.back_view == back_view and not self._waiting
                and not (self.folders_message or self.assignments_message or self.stream_message))
        if keep:
            course.folders = old.folders
        self.course = course
        self.back_view = back_view
        # Teacher if from teacher dashboard
        self.can_edit = back_view == "TeacherDashboardView"
        self.title_label.configure(text=course.title)
        self.desc_label.configure(text=course.description)
        self.banner.configure(fg_color=ui.course_tint(course.title))

        tabs = (UPCOMING, CLASSWORK, MATERIALS)
        self._set_tabs((*tabs, PEOPLE) if self.can_edit else tabs)
        if not same or self.current_tab not in self.tab_bar.tabs:
            self.current_tab = UPCOMING
        self.tab_bar.select(self.tab_bar.tabs.index(self.current_tab), notify=False)
        self._swap_page()
        if self.can_edit and course.id:
            self.add_students_btn.pack(side="right")
        else:
            self.add_students_btn.pack_forget()

        if not keep:
            self.folder_color = random.choice(list(FOLDER_COLORS))
            self.foldericon = self._make_folder_icon(self.folder_color)
        self.selected_folder = None
        self._all_plans = False
        self.folder_name_var.set("")
        ui.set_enabled(self.add_folder_btn, True)
        ui.set_enabled(self.new_assignment_btn, bool(course.id))
        self.folder_controls.pack_forget()
        if not keep:
            self.composer.pack_forget()
        if self.can_edit:
            self.folder_controls.pack(fill="x", padx=20, pady=(16, 0),
                                      before=self.folder_list._parent_frame)
            self.composer.avatar.show(self.app.current_user or "")
            self.composer.cancel()
        if not same:
            self.submissions, self.posts, self.names, self.roster = [], [], {}, []
            self._activity_ready = False
            self._stream_room = STREAM_PAGE
        self._load_folders(keep)
        self._load_plans(keep)

    def _load_folders(self, keep: bool = False) -> None:
        self._load_id += 1
        load_id = self._load_id
        self.folders_message = ""
        self.assignments_message = ""
        self._waiting = set()
        if not keep:
            self.assignments = []
        if not self.course.id or not self.app.session:
            self._refresh_folders()
            return

        if not keep:
            self.course.folders = []
            self.folders_message = LOADING_MATERIALS
            self.stream_message = "" if self._activity_ready else LOADING_STREAM
            self._refresh_folders()
        self._waiting = {"folders", "assignments", "activity"}
        token = self.app.session["access_token"]
        course_id = self.course.id
        self.app.run_in_background(
            lambda: fetch_folders(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, course_id),
            lambda rows, error: self._on_folders_loaded(load_id, rows, error),
        )
        self.app.run_in_background(
            lambda: fetch_assignments(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, course_id
            ),
            lambda rows, error: self._on_assignments_loaded(load_id, rows, error),
        )

    # Posts, hand-ins and students
    def _load_activity(self) -> None:
        self._activity_id += 1
        load_id = self._activity_id
        self.composer.lock("")
        if not self.course.id or not engine_ready(self.app):
            self.stream_message = ""
            self._loaded("activity")
            return
        token = self.app.session["access_token"]
        course_id, is_teacher = self.course.id, self.can_edit

        def work() -> tuple:
            url, key = config.SUPABASE_URL, config.SUPABASE_ANON_KEY

            # Posts table may be missing
            def posts() -> list[dict] | None:
                try:
                    return fetch_posts(url, key, token, course_id)
                except SupabaseError as exc:
                    if exc.code not in MISSING_TABLE:
                        raise
                    return None

            return tuple(at_once(
                lambda: fetch_all_submissions(url, key, token),
                lambda: fetch_students(url, key, token) if is_teacher else [],
                lambda: (fetch_enrolled_student_ids(url, key, token, course_id) if is_teacher
                         else set()),
                posts))

        self.app.run_in_background(
            work, lambda result, error: self._on_activity_loaded(load_id, result, error))

    def _on_activity_loaded(self, load_id: int, result, error: SupabaseError | None) -> None:
        if load_id != self._activity_id:
            return
        if error is not None or result is None:
            self.stream_message = assignment_error_text(error, "see this course's posts")
        else:
            submissions, students, enrolled, posts = result
            self.submissions = [Submission.from_row(row) for row in submissions]
            self.names = {s["id"]: s["username"] for s in students}
            self.roster = sorted(enrolled)
            self.posts = [Post.from_row(row) for row in posts or []]
            self.stream_message = ""
            self._activity_ready = True
            if posts is None and self.can_edit:
                self.composer.lock("Posting isn't set up yet. Run supabase/create_posts_table.sql "
                                   "in Supabase.")
        self._loaded("activity")

    # Draw once, after every load
    def _loaded(self, name: str) -> None:
        self._waiting.discard(name)
        if not self._waiting and self._look() != self._shown_look:
            self._refresh_folders()

    # Everything the tabs show
    def _look(self) -> str:
        return repr((
            activity.time_mark(a.due_at for a in self.assignments), self.course, self.can_edit,
            self.assignments, self.submissions, self.names, self.roster, self.posts, self._activity_ready,
            self.folders_message, self.assignments_message, self.stream_message,
            self.selected_folder and self.selected_folder.name,
        ))

    def _load_plans(self, keep: bool = False) -> None:
        self.plans_message = ""
        if not keep:
            self.class_plans = []
        if not self.course.id or not engine_ready(self.app):
            self.plans_panel.pack_forget()
            return
        self.plans_panel.pack(fill="x", pady=(config.PADDING, 0))
        if not keep:
            self.plans_message = LOADING_PLANS
            self._refresh_plans()
        load_id = self._load_id
        token = self.app.session["access_token"]
        if self.can_edit:
            self._load_class_plans(load_id, token)
            return

        def done(rows: list[dict] | None, error: SupabaseError | None) -> None:
            if load_id != self._load_id:
                return
            if error is not None or rows is None:
                self.plans_message = study_error_text(error, "load your study plans")
            else:
                self.plans_message = ""
                self.app.views["StudyView"].adopt_plans(rows)
            self._refresh_plans()

        self.app.run_in_background(
            lambda: fetch_study_plans(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token), done)

    def _load_class_plans(self, load_id: int, token: str) -> None:
        course_id = self.course.id

        def done(rows: list[dict] | None, error: SupabaseError | None) -> None:
            if load_id != self._load_id:
                return
            if error is not None or rows is None:
                self.plans_message = class_plan_error_text(error, "load your class plans")
            else:
                self.plans_message = ""
                self.class_plans = [StudyPlan.from_row(r) for r in rows]
            self._refresh_plans()

        self.app.run_in_background(
            lambda: fetch_class_plans(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                                      course_id), done)

    # Just made, show it on return
    def add_class_plan(self, plan: StudyPlan) -> None:
        if hasattr(self, "course") and plan.course_id == self.course.id:
            self.class_plans.append(plan)

    # Ahead first, then latest past
    def course_plans(self) -> list[StudyPlan]:
        plans = self.class_plans if self.can_edit else [p for p in self.app.views["StudyView"].plans if p.course_id == self.course.id]
        return sorted(plans, key=lambda p: (p.days_left() < 0, abs(p.days_left())))

    def _refresh_plans(self) -> None:
        for child in self.plan_list.winfo_children():
            child.destroy()
        self.plan_rows = {}
        if not self.plans_panel.winfo_manager() or not hasattr(self, "course"):
            return
        name = "Class Plans" if self.can_edit else "Your Plans"
        if self.plans_message == LOADING_PLANS:
            self.plans_heading.configure(text=name)
            ui.loader(self.plan_list, LOADING_PLANS, small=True).show(anchor="w")
            return
        plans = self.course_plans()
        count = f"  |  {len(plans)}" if plans else ""
        self.plans_heading.configure(text=f"{name}{count}")
        if self.plans_message or not plans:
            ui.body_label(
                self.plan_list, self.plans_message or (
                    "Make a study plan and share it with this class." if self.can_edit
                    else "No plans for this course yet."), muted=True,
                wraplength=SIDE_WIDTH - 40,
            ).pack(anchor="w", padx=4)
        room = 1 if self._short else PLAN_COUNT
        if self.can_edit and self._all_plans:
            room = len(plans)
        for index, plan in enumerate(plans[:room]):
            self.plan_rows[plan.id or str(index)] = self._plan_row(plan)
        if len(plans) > room:
            more = ui.link_button(self.plan_list, "See all plans", self._on_all_plans)
            more.configure(height=24)
            more.pack(anchor="w")

    def _plan_row(self, plan: StudyPlan) -> ctk.CTkFrame:
        if self.can_edit:
            state = "Shared" if plan.shared else "Draft"
        else:
            state = f"{plan.percent_done()}% done"
        row = ctk.CTkFrame(self.plan_list, fg_color=config.COLOR_BLUE_MID, corner_radius=12,
                           border_width=0, border_color=config.COLOR_BORDER, cursor="hand2")
        sketch(row, width=1.2, hover=True, hover_color=config.COLOR_PURPLE)
        row.pack(fill="x", pady=(0, 5))
        title = ctk.CTkLabel(row, text=ui.clip(plan.title, 24), font=config.FONT_BODY, anchor="w",
                             text_color=config.COLOR_TEXT, height=20)
        title.pack(anchor="w", padx=12, pady=(5, 0))
        meta = ui.SplitLabel(
            row, text=f"{plan.due_text()}{ui.SEPARATOR}{state}",
            font=config.FONT_SMALL, text_color=config.COLOR_ACCENT_SOFT, height=16)
        meta.pack(anchor="w", padx=12, pady=(0, 6))
        for widget in (row, title, meta):
            widget.bind("<Button-1>", lambda _e: self._open_plan(plan), add="+")
        return row

    def _open_plan(self, plan: StudyPlan) -> None:
        if self.can_edit:
            self.app.views["ClassPlanView"].open_for(plan, self.course.title)
            return
        self.app.views["StudyPlanView"].open_for(plan, back_view="CourseView")

    def _on_new_plan(self) -> None:
        if self.can_edit:
            self.app.views["CreateStudyPlanView"].open_for(
                [self.course], "CourseView", self.course, for_class=True)
            return
        courses = self.app.views[self.app.home_dashboard].courses
        if not any(c.id == self.course.id for c in courses):
            courses = [self.course]
        self.app.views["CreateStudyPlanView"].open_for(courses, "CourseView", self.course)

    def _on_all_plans(self) -> None:
        # Teachers have no Plans tab
        if self.can_edit:
            self._all_plans = True
            self._refresh_plans()
            return
        self.app.views["StudyView"].open_for("CourseView", self.can_edit, tab="Plans")

    def _on_assignments_loaded(
        self, load_id: int, rows: list[dict] | None, error: SupabaseError | None
    ) -> None:
        if load_id != self._load_id:
            return
        if error is not None or rows is None:
            self.assignments = []
            self.assignments_message = assignment_error_text(error, "see these assignments")
        else:
            self.assignments = [Assignment.from_row(row) for row in rows]
            self.assignments_message = ""
        self._loaded("assignments")

    def _on_folders_loaded(
        self, load_id: int, rows: list[dict] | None, error: SupabaseError | None
    ) -> None:
        if load_id != self._load_id:
            return
        if error is not None or rows is None:
            self.folders_message = folder_error_text(error)
            self.app.set_status("Couldn't load folders")
        else:
            self.folders_message = ""
            self.course.load_folders(rows)
        self._loaded("folders")

    def _refresh_folders(self) -> None:
        for child in self.folder_list.winfo_children():
            child.destroy()
        self.folder_buttons = {}
        self.assignment_buttons = {}
        self._count_hand_ins()

        if self.folders_message == LOADING_MATERIALS:
            ui.loader(self.folder_list, "Loading classwork", small=True).show(anchor="w")
        elif self.folders_message:
            ui.body_label(self.folder_list, text=self.folders_message, muted=True).pack(anchor="w")
        elif not self.course.folders and not self.assignments and not self.assignments_message:
            empty = ui.EmptyState(self.folder_list, config.ASSIGNMENT_ICON_FILE)
            empty.set_text("No classwork yet. Make an assignment, or add a folder to sort work into."
                           if self.can_edit else
                           "No classwork yet. Assignments show up here when your teacher adds them.")
            empty.pack(pady=(40, 0))
        if self.assignments_message:
            ui.body_label(
                self.folder_list, text=self.assignments_message, muted=True, wraplength=420
            ).pack(anchor="w")
        known = {f.id for _, f in self.course.folder_paths() if f.id}
        # Unfiled work comes first
        loose = [a for a in self.assignments if a.folder_id not in known]
        self._add_assignment_rows(loose, depth=0, path="")
        self._add_folder_rows(self.course.folders, depth=0, path="")
        if self.can_edit and self.assignments:
            self.classwork_fill.set("cards", "Give them something to study",
                                    [("Pick a study set to assign", self._on_assign_set)])
        else:
            self.classwork_fill.set("cards", "")
        self._refresh_upcoming()
        self._refresh_stats()
        self._refresh_stream()
        self._refresh_people()

        if self.selected_folder is not None:
            target = f"Adds inside {self.selected_folder.name}"
        else:
            target = "Click a folder to add inside it" if self.course.folders else ""
        self.folder_target_label.configure(text=target)
        self._shown_look = self._look()

    def _add_folder_rows(self, folders: list[Folder], depth: int, path: str) -> None:
        for folder in folders:
            folder_path = f"{path}/{folder.name}"
            selected = folder is self.selected_folder
            inside = [a for a in self.assignments if folder.id and a.folder_id == folder.id]
            indent = depth * FOLDER_INDENT
            button = ctk.CTkButton(
                self.folder_list,
                text=f"{folder.name}  |  {len(inside)}" if inside else folder.name,
                image=self.foldericon, compound="left", anchor="w", font=config.FONT_CARD_TITLE,
                text_color=config.COLOR_ACCENT if selected else config.COLOR_TEXT,
                fg_color=config.COLOR_SURFACE if selected else "transparent",
                hover_color=config.COLOR_SURFACE,
                command=lambda f=folder: self._on_folder_click(f),
            )
            button.pack(anchor="w", padx=(indent, 0), pady=(10, 2))
            ui.hairline(self.folder_list).pack(fill="x", padx=(indent, 14), pady=(0, 8))
            self.folder_buttons[folder_path] = button
            self._add_assignment_rows(inside, depth, folder_path)
            self._add_folder_rows(folder.subfolders, depth + 1, folder_path)

    def _add_assignment_rows(self, assignments: list[Assignment], depth: int, path: str) -> None:
        for assignment in assignments:
            text, color = self._work_status(assignment)
            late = color == config.COLOR_ERROR
            row = WorkRow(self.folder_list, assignment,
                          self.late_icon if late else self.assignment_icon, text, color,
                          lambda a=assignment: self._open_assignment(a),
                          self._hand_in_share(assignment))
            row.pack(fill="x", padx=(depth * FOLDER_INDENT, 14), pady=(0, 8))
            self.assignment_buttons[f"{path}/{assignment.title}"] = row

    def _count_hand_ins(self) -> None:
        self._hand_ins = activity.by_assignment(self.submissions)

    def _hand_in_share(self, assignment: Assignment) -> float | None:
        if not self.can_edit or not self._activity_ready or not self.roster:
            return None
        done = len(self._hand_ins.get(assignment.id, []))
        return min(1, done / len(self.roster))

    # Status text and colour
    def _work_status(self, assignment: Assignment) -> tuple[str, str]:
        if not self._activity_ready:
            return "", config.COLOR_TEXT_MUTED
        work = self._hand_ins.get(assignment.id, [])
        if self.can_edit:
            waiting = sum(1 for s in work if s.grade is None)
            text = f"{len(work)} of {max(len(self.roster), len(work))} handed in"
            if waiting:
                return f"{text}{ui.SEPARATOR}{waiting} to score", config.COLOR_ACCENT_SOFT
            return text, config.COLOR_TEXT_MUTED
        mark = activity.mark_for(assignment, "", work[0] if work else None,
                                 datetime.now().astimezone())
        if mark.state == activity.GRADED:
            return (f"{format_number(mark.grade)}/{format_number(assignment.points)}",
                    config.COLOR_ACCENT)
        if mark.state == activity.TURNED_IN:
            return "Handed in late" if mark.late else "Handed in", config.COLOR_ACCENT_SOFT
        if mark.state == activity.MISSING:
            return "Missing", config.COLOR_ERROR
        return "Assigned", config.COLOR_TEXT_MUTED

    # Still open for this person
    def upcoming(self) -> list[Assignment | StudyAssignment]:
        done = set() if self.can_edit else set(self._hand_ins)
        work = [a for a in self.assignments if not a.is_past_due() and a.id not in done]
        return sorted([*work, *self.open_set_work()], key=lambda a: a.due_at)

    def _refresh_upcoming(self) -> None:
        for child in self.upcoming_list.winfo_children():
            child.destroy()
        if not hasattr(self, "course"):
            return
        upcoming = self.upcoming()[:UPCOMING_COUNT]
        if not upcoming:
            ui.body_label(self.upcoming_list, text="No work due soon.", muted=True).pack(anchor="w")
        for index, assignment in enumerate(upcoming):
            title = ui.body_label(self.upcoming_list, ui.clip(assignment.title, 27), anchor="w",
                                  cursor="hand2", height=22)
            title.pack(anchor="w", pady=(8 if index else 0, 0))
            when = ctk.CTkLabel(self.upcoming_list, text=format_due(assignment.due_at),
                                font=config.FONT_SMALL, text_color=config.COLOR_ACCENT_SOFT,
                                height=16, cursor="hand2")
            when.pack(anchor="w")
            for label in (title, when):
                label.bind("<Button-1>", lambda _e, a=assignment: self._open_upcoming(a))

    def _open_upcoming(self, work: Assignment | StudyAssignment) -> None:
        if isinstance(work, StudyAssignment):
            self.open_set_assignment(work)
        else:
            self._open_assignment(work)

    def _refresh_stats(self) -> None:
        if self.folders_message or self.assignments_message:
            self.stats_label.configure(text="")  # Clear while loading
            return
        assignments = len(self.assignments)
        parts = [f"{assignments} assignment{'' if assignments == 1 else 's'}"]
        if self.can_edit and self._activity_ready:
            students = len(self.roster)
            parts.append(f"{students} student{'' if students == 1 else 's'}")
        upcoming = self.upcoming()
        if upcoming:
            due = upcoming[0].due_at.astimezone()
            parts.append(f"next due {due:%a %b} {due.day}")
        self.stats_label.configure(text=ui.SEPARATOR.join(parts))

    def _refresh_stream(self) -> None:
        for child in self.stream_list.winfo_children():
            child.destroy()
        self.stream_cards = []
        self._shown_look = None
        self.composer.pack_forget()
        self.stream_note.pack_forget()
        loading = self.stream_message == LOADING_STREAM
        items = [] if loading else activity.course_stream(self.assignments, self.posts)
        if self.can_edit and self.course.id:
            self.composer.pack(fill="x", padx=(4, 24), pady=(0, 12))
        if self.stream_message and not loading:
            self.stream_note.configure(text=self.stream_message)
            self.stream_note.pack(anchor="w", pady=(0, 8))
        empty = ""
        if not items and not self.stream_message:
            empty = ("Nothing posted yet. Announcements and new assignments show up here."
                     if self.can_edit else
                     "Nothing posted yet. Your teacher's announcements show up here.")
        ui.show_body(self.stream_list._parent_frame, self.stream_empty, empty,
                     pencil=self.stream_pencil, loading=loading)
        for item in items[:self._stream_room]:
            self.stream_cards.append(self._stream_card(item))
        if len(items) > self._stream_room:
            ui.link_button(self.stream_list, "Show older posts", self._show_older).pack(anchor="w")

    def _show_older(self) -> None:
        self._stream_room += STREAM_PAGE
        self._refresh_stream()

    def _stream_card(self, item: activity.Update) -> ctk.CTkFrame:
        post, assignment = item.post, item.assignment
        card = ctk.CTkFrame(self.stream_list, fg_color=config.COLOR_BLUE_DEEP, corner_radius=18,
                            border_width=0, border_color=config.COLOR_BORDER)
        card_face(card)
        sketch(card, width=1.4, hover=assignment is not None, hover_color=config.COLOR_PURPLE)
        card.pack(fill="x", padx=(0, 14), pady=(0, 10))
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(12, 0 if post else 16))
        if assignment is not None:
            mark = ctk.CTkLabel(head, text="", image=self.assignment_icon, width=36)
            kicker = f"New assignment{ui.SEPARATOR}due {format_due(assignment.due_at)}"
        else:
            name = (self.app.current_user or "") if self.can_edit else "Teacher"
            mark = ui.Avatar(head, name, size=36)
            kicker = format_due(item.when)
        mark.pack(side="left", padx=(0, 12))
        texts = ctk.CTkFrame(head, fg_color="transparent")
        texts.pack(side="left", fill="x", expand=True)
        who = item.text if assignment else "You" if self.can_edit else "Your teacher"
        title = ctk.CTkLabel(texts, text=ui.clip(who, 52), height=20, anchor="w",
                             font=(config.FONT_SANS_BOLD, 16, "bold"), text_color=config.COLOR_TEXT)
        title.pack(anchor="w")
        when = ui.SplitLabel(texts, text=kicker, font=config.FONT_SMALL, height=16)
        when.pack(anchor="w")
        if post is not None:
            body = ui.body_label(card, post.body, wraplength=480, anchor="w")
            body.pack(anchor="w", padx=20, pady=(8, 18))
            ui.wrap_to(body, card, 44)
            if self.can_edit:
                delete = ui.link_button(head, "Delete", lambda: None, font=config.FONT_SMALL)
                ui.ask_twice(delete, lambda b=delete, p=post: self._delete_post(b, p))
                delete.pack(side="right", anchor="n")
        else:
            for widget in (card, head, mark, texts, title, when):
                widget.configure(cursor="hand2")
                widget.bind("<Button-1>", lambda _e: self._open_assignment(assignment), add="+")
        return card

    def _post(self) -> None:
        body = self.composer.text()
        problem = post_problem(body, self.course.id)
        if problem:
            self.composer.refuse(problem)
            return
        if not engine_ready(self.app):
            return
        self.composer.say("")
        ui.set_enabled(self.composer.post_btn, False)
        self.app.set_status("Posting...")
        token, course = self.app.session["access_token"], self.course

        def done(row: dict | None, error: SupabaseError | None) -> None:
            ui.set_enabled(self.composer.post_btn, True)
            if error is not None or row is None:
                self.composer.say(assignment_error_text(error, "post to this course"))
                self.app.set_status("Couldn't post")
                return
            self.app.set_status(f"Posted to {course.title}")
            if course is not self.course:
                return
            self.posts.insert(0, Post.from_row(row))
            self.composer.cancel()
            self._refresh_stream()

        self.app.run_in_background(
            lambda: create_post(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, course.id,
                                body), done)

    def _delete_post(self, button, post: Post) -> None:
        if not engine_ready(self.app):
            return
        ui.set_enabled(button, False)
        token = self.app.session["access_token"]

        def done(_result, error: SupabaseError | None) -> None:
            if error is not None:
                self.app.set_status(assignment_error_text(error, "delete this post"))
            else:
                self.posts = [p for p in self.posts if p.id != post.id]
                self.app.set_status("Post deleted")
            self._refresh_stream()

        self.app.run_in_background(
            lambda: delete_post(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token, post.id),
            done)

    def _refresh_people(self) -> None:
        for child in self.people_list.winfo_children():
            child.destroy()
        self.people_note.pack_forget()
        if not self.can_edit:
            return
        students = len(self.roster)
        self.people_heading.configure(text=f"Students | {students}" if students else "Students")
        if not students:
            note = self.stream_message or (
                "No students yet. Add them and the course appears on their dashboards.")
            self.people_note.configure(text=note)
            self.people_note.pack(anchor="w", padx=20, before=self.people_list._parent_frame)
            return
        ids = {a.id for a in self.assignments}
        book = activity.teacher_books(
            [(self.course.id, self.course.title)],
            [a for a in self.assignments if a.course_id == self.course.id],
            [s for s in self.submissions if s.assignment_id in ids],
            {self.course.id: self.roster}, self.names)[0]
        for column in range(2):
            self.people_list.columnconfigure(column, weight=1, uniform="student")
        enrolled = set(self.roster)
        people = [p for p in zip(book.students, book.marks, book.totals) if p[0][0] in enrolled]
        for index, ((_id, name), marks, total) in enumerate(people):
            missing = sum(1 for m in marks if m.state == activity.MISSING)
            self._person(index, name, total.text() or "No scores yet", missing)

    def _person(self, index: int, name: str, grade: str, missing: int) -> None:
        row = ctk.CTkFrame(self.people_list, fg_color=config.COLOR_BLUE_DEEP, corner_radius=16,
                           border_width=0, border_color=config.COLOR_BORDER)
        card_face(row)
        sketch(row, width=1.2)
        row.grid(row=index // 2, column=index % 2, sticky="ew", padx=(0, 12), pady=(0, 10))
        ui.Avatar(row, name, size=32).pack(side="left", padx=(16, 12), pady=(12, 16))
        ui.body_label(row, name, anchor="w").pack(side="left", pady=(0, 4))
        ctk.CTkLabel(row, text=grade, font=config.FONT_SMALL, text_color=config.COLOR_TEXT_MUTED
                     ).pack(side="right", padx=(10, 18), pady=(0, 4))
        if missing:
            ctk.CTkLabel(row, text=f"{missing} missing", font=config.FONT_SMALL,
                         text_color=config.COLOR_ERROR).pack(side="right", pady=(0, 4))

    def _open_assignment(self, assignment: Assignment) -> None:
        self.app.views["AssignmentView"].open_for(
            assignment, self.course, self.can_edit, back_view="CourseView"
        )

    def _on_new_assignment(self) -> None:
        if ui.is_disabled(self.new_assignment_btn):
            return
        self.app.views["CreateAssignmentView"].open_for(self.course, self.selected_folder)

    def _on_assign_set(self) -> None:
        self.show_tab(MATERIALS)

    def _on_calendar(self) -> None:
        self.app.views["CalendarView"].open_for(
            back_view="CourseView", is_teacher=self.can_edit, course=self.course
        )

    def _on_grades(self) -> None:
        self.app.views[self.back_view].open_grades(self.course)

    def _on_folder_click(self, folder: Folder) -> None:
        if not self.can_edit:
            return
        self.selected_folder = None if folder is self.selected_folder else folder
        self._refresh_folders()

    def _on_add_folder(self) -> None:
        name = self.folder_name_var.get().strip()
        if not name or len(name) > MAX_FOLDER_NAME_LENGTH:
            ui.mark_invalid(self.folder_entry)
            problem = "Type a folder name first" if not name else (
                f"Folder names can be at most {MAX_FOLDER_NAME_LENGTH} characters"
            )
            self.app.set_status(problem)
            return
        if ui.is_disabled(self.add_folder_btn):
            return

        course = self.course
        parent = self.selected_folder
        if not course.id:  # Unsaved course, skip
            course.add_folder(name, parent)
            self._on_folder_added(name)
            return
        if not self.app.session:
            self.app.set_status("Log in again to add folders")
            return

        token = self.app.session["access_token"]
        load_id = self._load_id
        ui.set_enabled(self.add_folder_btn, False)
        self.app.set_status(f"Adding folder {name}...")

        def on_done(row: dict | None, error: SupabaseError | None) -> None:
            ui.set_enabled(self.add_folder_btn, True)
            if load_id != self._load_id:
                return
            if error is not None or row is None:
                self.app.set_status(folder_error_text(error))
                return
            course.add_folder(row["name"], parent, str(row["id"]))
            self._on_folder_added(row["name"])

        self.app.run_in_background(
            lambda: create_folder(
                config.SUPABASE_URL, config.SUPABASE_ANON_KEY, token,
                course.id, name, parent.id if parent else "",
            ),
            on_done,
        )

    def _on_folder_added(self, name: str) -> None:
        self.folder_name_var.set("")
        self._refresh_folders()
        self.app.set_status(f"Added folder {name}")


def folder_error_text(error: SupabaseError | None) -> str:
    if error is None:
        return "Couldn't load the folders."
    if error.status == 401:
        return "Your session has expired. Log out and sign in again."
    if error.code in ("PGRST205", "42P01"):
        return "Folders aren't set up yet. Run supabase/create_folders_table.sql in Supabase."
    if error.code == "42501" or error.status == 403:
        return "Only the course's teacher can add folders to it."
    return str(error)
