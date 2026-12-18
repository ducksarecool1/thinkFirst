"""The guided walkthrough: a step-by-step tour of each screen, like the product tours in
other apps. The rest of the window dims, the thing being explained stays lit inside a
hand-drawn outline, and a bubble beside it walks through the screen one step at a time

How the dimming works, since Tk has no see-through widgets: the shade is a borderless window
of its own laid over the app at 60% opacity. The lit hole in it is painted in KEY, a colour
Windows is told to treat as fully transparent, and transparent pixels let clicks through. So
the lit control still works (clicking it moves the tour on to the next screen) while
everything under the shade is greyed out and can't be clicked
"""

import sys
import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from app import config, settings
from app.widgets import ui
from app.widgets.sketch import (
    Animator, Stroke, _CanvasDrawable, ease_out_expo, resample, rounded_outline, sketch,
    stroke_points,
)

# never drawn on purpose anywhere else in the shade or the bubble. Near-black, so the
# anti-aliased edge of anything drawn over it fades to dark rather than to a pink fringe
KEY = "#010203"
SHADE = "#000000"
SHADE_ALPHA = 0.6
HOLE_PAD = 8  # px of breathing room between the lit control and the edge of the hole
OUTLINE_GAP = 5  # the drawn outline sits this far outside the hole, over the shade
GAP = 16  # between the hole and the bubble
BUBBLE_WIDTH = 340
START_DELAY_MS = 260  # lets a new screen finish laying out before the spotlight measures it
MOVE_MS = 320

Target = Callable[[object, object], object]


def view_attr(name: str) -> Target:
    return lambda app, view: getattr(view, name, None)


def app_attr(name: str) -> Target:
    return lambda app, view: getattr(app, name, None)


def field(name: str) -> Target:
    return lambda app, view: getattr(view, "fields", {}).get(name)


CALENDAR_STEPS = [
    (view_attr("side_calendar"), "Calendar",
     "If a task is due, that day gets a ring around it. Pink means something due that day is "
     "already late."),
    (view_attr("day_heading"), "What's due",
     "Click a day to see what's due then. Below that you'll see anything overdue plus the next "
     "four assignments."),
    (view_attr("calendar_btn"), "The full calendar",
     "Opens a bigger calendar with due dates pulled from all your courses."),
]

# each screen's steps: (what to light up, title, text). A step whose target isn't on screen
# right now (a teacher-only button seen by a student, say) is left out of the tour
TOURS: dict[str, list[tuple[Target, str, str]]] = {
    "HomeView:choose": [
        (view_attr("student_btn"), "I'm a student",
         "Pick this if you turn in work and get a grade for it."),
        (view_attr("teacher_btn"), "I'm a teacher",
         "If you hand out assignments and grade them, choose this one."),
        (view_attr("walkthrough_switch"), "This tour",
         "To stop the tours, turn this off. Guided walkthrough in the View menu does the same "
         "thing."),
    ],
    "HomeView:login": [
        (view_attr("email_entry"), "Your email", "Use the address you signed up with to log in."),
        (view_attr("password_entry"), "Password", "Pressing Enter in this box logs you in."),
        (view_attr("remember_box"), "Keep me signed in",
         "Tick this and ThinkFirst will sign you in automatically the next time you open it."),
        (view_attr("signup_btn"), "New here?",
         "Create an account to start. To confirm the address, we'll email you a 6-digit code."),
        (view_attr("login_btn"), "Log in", "Fill in both boxes, then click here."),
    ],
    "SignUpView": [
        (view_attr("student_radio"), "Student or teacher",
         "Choose which kind of account you're making."),
        (field("username"), "Username",
         "Shown at the top of the screen, and it also shows next to the work you hand in."),
        (field("email"), "Email", "We'll send a 6-digit code to this address."),
        (field("password"), "Password",
         "Your password needs to be at least 6 characters. Enter it the same way in both boxes."),
        (view_attr("submit_btn"), "Create account",
         "Once you click this, check your inbox for the code."),
    ],
    "VerifyEmailView": [
        (view_attr("code_entry"), "The code",
         "Once you've entered the last of the 6 digits from the email, the code gets checked "
         "right away. Just type them in."),
        (view_attr("resend_btn"), "No email at all?",
         "Check your spam folder first. Still not there? Click here for a new code."),
        (view_attr("confirm_btn"), "Confirm", "Click here if the code isn't checked on its own."),
    ],
    "DashboardView": [
        (view_attr("tab_bar"), "Your dashboard",
         "Updates shows what's new: assignments, grades. Your classes live in Courses. Your "
         "scores live in Grades. Study opens your study plans, notes and focus timer."),
        *CALENDAR_STEPS,
        (app_attr("logout_btn"), "Log out",
         "Signs you out. Next time you open ThinkFirst, you'll need your password."),
    ],
    "TeacherDashboardView": [
        (view_attr("tab_bar"), "Your dashboard",
         "Updates is where you see what students turned in. Over in Courses you set up your "
         "classes. And Grades? That's your gradebook."),
        (view_attr("composer"), "Share an update",
         "Once you've picked a course, write your note and hit Post. Then it shows up in "
         "Updates for everyone enrolled in that course."),
        *CALENDAR_STEPS,
        (app_attr("logout_btn"), "Log out",
         "Signs you out. Next time you open ThinkFirst, you'll need your password."),
    ],
    "StudyView": [
        (view_attr("tab_bar"), "Your study desk",
         "Plans holds a study plan for each test or project. Notes is your sticky-note board. "
         "Focus has the timer and the work you still have to hand in. Diagrams is where you "
         "write graphs and diagrams as text and see them drawn."),
        (view_attr("new_plan_btn"), "New plan",
         "Tell it what the test covers and when it is. You get a day-by-day roadmap, "
         "flashcards, a practice test and Learn mode, made from your course materials."),
        (view_attr("side"), "Today",
         "Today's study sessions, ones you missed, and your next reminders. Tick a session off "
         "when it's done."),
        (view_attr("back_btn"), "Back", "Takes you back to your dashboard."),
    ],
    "StudyPlanView": [
        (view_attr("roadmap_panel"), "Roadmap",
         "One session per study day up to the date. Tick each one off; the arrow jumps to the "
         "right way to study for it."),
        (view_attr("tab_bar"), "Ways to study",
         "Flashcards to flip through, a practice test that marks itself, and Learn, which "
         "quizzes you until every card sticks."),
        (view_attr("back_btn"), "Back", "Your progress saves as you go."),
    ],
    "CreateStudyPlanView": [
        (view_attr("topic_box"), "What's on it",
         "Chapters, units, ideas you're unsure about. Your course materials fill in the rest."),
        (view_attr("pick_switch"), "Dates",
         "Pick the test date on the calendar. Switch to Start date to begin later than today."),
        (view_attr("submit_btn"), "Make my plan",
         "Takes up to a minute. The pencil writes while it works."),
    ],
    "CourseView": [
        (view_attr("title_label"), "The course",
         "The line under the title tallies up the assignments and folders for this course, and "
         "it shows you when the next one is due."),
        (view_attr("contrast_box"), "Materials",
         "Your course folders and assignments live here. Open an assignment to submit work; if "
         "you're the teacher, that's where you check what came in."),
        (view_attr("folder_controls"), "Adding material",
         "Click a folder first to select it. Whatever you add lands inside that folder."),
        (view_attr("left_contrast_box"), "Due soon", "The next few assignments in this course."),
        (view_attr("calendar_btn"), "Calendar",
         "Click this and a calendar opens showing just the due dates for this course."),
        (view_attr("add_students_btn"), "Add students",
         "Pick who gets this course. Add them, and it shows up on their dashboard."),
    ],
    "AssignmentView": [
        (view_attr("title_label"), "The assignment", "The instructions and the deadline."),
        (view_attr("panel"), "Hand-ins",
         "Students hand in their work here by uploading a file or writing a comment. Every "
         "student's submission shows up for the teacher, who can download it and put in a "
         "grade."),
        (view_attr("back_btn"), "Back", "Returns you to the page you opened this assignment from."),
    ],
    "CalendarView": [
        (view_attr("calendar"), "Pick a day",
         "Any day with work due gets a ring around it. Click that day and you'll see what's due."),
        (view_attr("summary_panel"), "This month",
         "How many assignments are due in the month on screen, and when the next deadline is."),
        (view_attr("lists_panel"), "What's due",
         "Pick a day and you'll see what's due then, plus what's coming next. Click any "
         "assignment to open it."),
    ],
    "CreateCourseView": [
        (view_attr("title_entry"), "Title",
         "The title is the one thing a course needs before you build it."),
        (view_attr("description_box"), "Description",
         "Optional. A sentence or two about what the course covers."),
        (view_attr("preview_card"), "Preview",
         "Here's what the course card looks like on dashboards, and it updates while you type."),
        (view_attr("submit_btn"), "Create course",
         "After it's created, open it to add students and assignments."),
    ],
    "CreateAssignmentView": [
        (view_attr("title_entry"), "Title",
         "The name students will see under Materials and on their calendar."),
        (view_attr("instructions_box"), "Instructions",
         "What students are supposed to do. It shows on the assignment page."),
        (view_attr("calendar"), "Due date", "Click the day it's due."),
        (view_attr("time_entry"), "Due time", "In 24-hour time, like 17:30."),
        (view_attr("folder_menu"), "Folder", "Which folder under Materials it belongs in."),
        (view_attr("submit_btn"), "Create assignment",
         "Students in the course can see it the moment you click this."),
    ],
    "AddStudentView": [
        (view_attr("list_frame"), "Students",
         "Every student with an account is listed. Next to each one who needs to join this "
         "course, click Add."),
        (view_attr("done_btn"), "Done", "Takes you back to the course page."),
    ],
}


def keep_above(window: tk.Toplevel, owner) -> None:
    """Have Windows keep `window` above `owner` for good, even when the owner is clicked

    `wm transient` is meant to do this, but a borderless (overrideredirect) window loses it
    and drops behind the app the moment the app is raised. Setting the Win32 owner directly
    is what transient would have done
    """
    if sys.platform != "win32":
        return
    import ctypes

    gwlp_hwndparent = -8
    set_long = ctypes.windll.user32.SetWindowLongPtrW
    set_long.restype = ctypes.c_ssize_t
    set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
    set_long(int(window.frame(), 16), gwlp_hwndparent, int(owner.frame(), 16))


def tour_for(key: str) -> list:
    return TOURS.get(key) or TOURS.get(key.split(":")[0]) or []


class Coach:
    """Runs the tour for whichever screen is showing. Each screen's tour plays once a session;
    turning the walkthrough back on plays them all again"""

    def __init__(self, app) -> None:
        self.app = app
        self.dismissed: set[str] = set()
        self.key = ""
        self.steps: list[tuple[object, str, str]] = []
        self.index = 0
        self.active = False
        self._present_after: str | None = None
        self._following = False
        self.shade = Shade(app)
        self.bubble = Bubble(app, self)
        # bindings on the window also fire for every widget inside it, hence the checks
        app.bind("<Configure>", lambda e: self._follow_window() if e.widget is app else None,
                 add="+")
        app.bind("<Unmap>", lambda e: self._hide_windows() if e.widget is app else None, add="+")
        app.bind("<Map>", lambda e: self._present(animate=False) if e.widget is app else None,
                 add="+")
        app.bind("<Escape>", lambda _e: self.skip() if self.active else None, add="+")

    # what the tests and the bubble's buttons read
    @property
    def step_title(self) -> str:
        return self.steps[self.index][1] if self.active else ""

    def target(self):
        return self.steps[self.index][0] if self.active else None

    def show_for(self, key: str) -> None:
        if key == self.key and self.active:
            self._present(animate=False)  # same screen redrawn: just follow it
            return
        if self.active:
            # left partway through, most likely by clicking the lit control. Don't replay it
            # from the start on the way back
            self.dismissed.add(self.key)
        self._stop()
        self.key = key
        if not settings.current.walkthrough or key in self.dismissed:
            return
        view = self.app.views.get(self.app.current_view or "")
        steps = []
        for target, title, text in tour_for(key):
            widget = target(self.app, view)
            if widget is not None and self._on_screen(widget):
                steps.append((widget, title, text))
        if not steps:
            return
        self.steps, self.index, self.active = steps, 0, True
        self._present_after = self.app.after(START_DELAY_MS, self._present)

    def reset(self) -> None:
        """Play every screen's tour again"""
        self.dismissed.clear()
        self.key = ""

    def next(self) -> None:
        if not self.active:
            return
        if self.index + 1 >= len(self.steps):
            self.finish()
            return
        self.index += 1
        self._present()

    def back(self) -> None:
        if self.active and self.index > 0:
            self.index -= 1
            self._present()

    def finish(self) -> None:
        """Done with this screen, or skipped it: it doesn't come back this session"""
        self.dismissed.add(self.key)
        self._stop()

    skip = finish

    def turn_off(self) -> None:
        self.app.set_setting("walkthrough", False)

    def _stop(self) -> None:
        self.active = False
        self.steps = []
        if self._present_after is not None:
            self.app.after_cancel(self._present_after)
            self._present_after = None
        self._hide_windows()

    def _hide_windows(self) -> None:
        self.shade.hide()
        self.bubble.hide()

    def _on_screen(self, widget) -> bool:
        """Laid out and on the screen that's showing. Goes by geometry managers rather than
        winfo_ismapped, which is false for everything while the window is hidden (the tests)"""
        widget = getattr(widget, "_parent_frame", widget)  # scrollable frames pack their outer frame
        try:
            if not widget.winfo_exists():
                return False
            current = widget
            while current is not None and current.master is not None:
                if not current.winfo_manager():
                    return False
                current = current.master
        except tk.TclError:
            return False
        return self.app._on_screen(widget)

    def _follow_window(self) -> None:
        if not self.active or self._present_after is not None or self._following:
            return
        self._following = True

        def follow() -> None:
            self._following = False
            self._present(animate=False)

        self.app.after_idle(follow)

    def _present(self, animate: bool = True) -> None:
        self._present_after = None
        if not self.active or not self.app.winfo_viewable():
            return
        widget, title, text = self.steps[self.index]
        widget = getattr(widget, "_parent_frame", widget)
        try:
            self.app.update_idletasks()
            x = widget.winfo_rootx() - self.app.winfo_rootx()
            y = widget.winfo_rooty() - self.app.winfo_rooty()
            hole = (x - HOLE_PAD, y - HOLE_PAD, x + widget.winfo_width() + HOLE_PAD,
                    y + widget.winfo_height() + HOLE_PAD)
        except tk.TclError:  # torn down under us, e.g. a list reloading
            self._stop()
            return
        self.shade.show(hole, animate)
        self.bubble.show(title, text, self.index, len(self.steps), hole)


class Shade:
    """The dimmed layer over the app, with a lit, outlined hole in it"""

    def __init__(self, app) -> None:
        self.app = app
        self.window = tk.Toplevel(app)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.transient(app)
        self.window.configure(bg=SHADE)
        self.window.attributes("-alpha", SHADE_ALPHA)
        self.window.attributes("-transparentcolor", KEY)
        self.canvas = tk.Canvas(self.window, bg=SHADE, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.hole_item = self.canvas.create_polygon(0, 0, 0, 0, fill=KEY, outline="")
        self.outline = Stroke(self.canvas)
        self.hole = (0.0, 0.0, 0.0, 0.0)
        self.drawable = _CanvasDrawable(self.canvas, self._redraw, amplitude=0.9)
        self.window.bind("<Escape>", lambda _e: app.coach.skip())

    def show(self, hole: tuple, animate: bool) -> None:
        app = self.app
        self.window.geometry(
            f"{app.winfo_width()}x{app.winfo_height()}+{app.winfo_rootx()}+{app.winfo_rooty()}"
        )
        first = self.window.state() == "withdrawn"
        if first:
            self.window.deiconify()
            keep_above(self.window, app)
            self.window.lift()
        start = self.hole
        if first or not animate or not any(start):
            self.hole = hole
            self._redraw()
            self.drawable.draw_on()
            return

        def step(t: float) -> None:
            self.hole = tuple(a + (b - a) * t for a, b in zip(start, hole))
            self._redraw()

        Animator.of(self.canvas).tween(MOVE_MS, step, ease_out_expo, key=(id(self), "move"))

    def hide(self) -> None:
        self.window.withdraw()
        self.hole = (0.0, 0.0, 0.0, 0.0)

    def _redraw(self) -> None:
        x0, y0, x1, y1 = self.hole
        if x1 - x0 < 2:
            return
        radius = min(18.0, (y1 - y0) / 2)
        points = rounded_outline(x0, y0, x1, y1, radius)
        self.canvas.coords(self.hole_item, *[v for point in points for v in point])
        gap = OUTLINE_GAP
        ring = rounded_outline(x0 - gap, y0 - gap, x1 + gap, y1 + gap, radius + gap)
        samples = resample(ring, 5, extra=14)
        drawable = self.drawable
        coords = stroke_points(samples, drawable.jitter, drawable.amplitude(1.1),
                               drawable.frame(), drawable.reveal)
        # still only once it has stopped moving: every frame of the slide is a new shape
        moving = any(t["key"] == (id(self), "move") for t in Animator.of(self.canvas).tweens)
        self.outline.draw(coords, config.COLOR_ACCENT, 2.6, drawable.settled() and not moving)


class Bubble:
    """The step's speech bubble: progress, title, text and the buttons"""

    def __init__(self, app, coach: Coach) -> None:
        self.app = app
        self.shade_window = coach.shade.window  # owns the bubble, so it stays above the shade
        self.window = tk.Toplevel(app)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.transient(app)
        self.window.configure(bg=KEY)
        self.window.attributes("-transparentcolor", KEY)

        card = self.card = ctk.CTkFrame(
            self.window, fg_color=config.COLOR_BG, bg_color=KEY,
            corner_radius=config.RADIUS_CARD, border_width=0, border_color=config.COLOR_ACCENT,
            width=BUBBLE_WIDTH,
        )
        card.pack()
        sketch(card, width=1.8, color=config.COLOR_ACCENT_SOFT)
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=22, pady=(16, 0))
        self.dots = tk.Canvas(top, width=120, height=12, bg=config.COLOR_BG,
                              highlightthickness=0, bd=0)
        self.dots.pack(side="left")
        self.count_label = ctk.CTkLabel(top, text="", font=config.FONT_SMALL,
                                        text_color=config.COLOR_TEXT_MUTED, height=16)
        self.count_label.pack(side="right")
        self.title_label = ctk.CTkLabel(card, text="", font=config.FONT_HEADING,
                                        text_color=config.COLOR_ACCENT_SOFT, anchor="w")
        self.title_label.pack(anchor="w", padx=22, pady=(6, 0))
        self.text_label = ctk.CTkLabel(
            card, text="", font=config.FONT_BODY, text_color=config.COLOR_TEXT, justify="left",
            anchor="w", wraplength=BUBBLE_WIDTH - 44,
        )
        self.text_label.pack(anchor="w", padx=22, pady=(2, 12))

        buttons = ctk.CTkFrame(card, fg_color="transparent")
        buttons.pack(fill="x", padx=16, pady=(0, 6))
        self.next_btn = ui.primary_button(buttons, "Next", coach.next, width=84, height=34)
        self.next_btn.pack(side="right")
        self.back_btn = ui.secondary_button(buttons, "Back", coach.back, width=74, height=34)
        self.back_btn.pack(side="right", padx=(0, 8))
        self.skip_btn = ui.link_button(buttons, "Skip tour", coach.skip, font=config.FONT_SMALL)
        self.skip_btn.configure(text_color=config.COLOR_TEXT_MUTED)
        self.skip_btn.pack(side="left")
        self.off_btn = ui.link_button(card, "Don't show tours", coach.turn_off,
                                      font=config.FONT_SMALL)
        self.off_btn.configure(text_color=config.COLOR_TEXT_MUTED)
        self.off_btn.pack(anchor="w", padx=16, pady=(0, 12))

        for key, action in (("<Escape>", coach.skip), ("<Right>", coach.next),
                            ("<Return>", coach.next), ("<Left>", coach.back)):
            self.window.bind(key, lambda _e, a=action: a())

    def show(self, title: str, text: str, index: int, total: int, hole: tuple) -> None:
        self.title_label.configure(text=title)
        self.text_label.configure(text=text)
        self.count_label.configure(text=f"{index + 1} of {total}")
        self.next_btn.configure(text="Done" if index + 1 == total else "Next")
        if index == 0:
            self.back_btn.pack_forget()
        elif not self.back_btn.winfo_manager():
            # after=, not before=: with side="right" the first packed sits rightmost
            self.back_btn.pack(side="right", padx=(0, 8), after=self.next_btn)
        self._draw_dots(index, total)

        self.window.update_idletasks()
        width, height = self.window.winfo_reqwidth(), self.window.winfo_reqheight()
        x, y = self._place(hole, width, height)
        first = self.window.state() == "withdrawn"
        self.window.geometry(f"+{self.app.winfo_rootx() + x}+{self.app.winfo_rooty() + y}")
        if first:
            self.window.deiconify()
            keep_above(self.window, self.shade_window)
        self.window.lift()
        if first or index == 0:
            self.card._sketch.draw_on()

    def hide(self) -> None:
        self.window.withdraw()

    def _draw_dots(self, index: int, total: int) -> None:
        self.dots.delete("all")
        scale = ctk.ScalingTracker.get_widget_scaling(self.card)
        for i in range(total):
            x = (6 + i * 16) * scale
            r = (4.5 if i == index else 3) * scale
            color = config.COLOR_ACCENT if i <= index else config.COLOR_BORDER
            self.dots.create_oval(x - r, 6 * scale - r, x + r, 6 * scale + r, fill=color,
                                  outline="")

    def _place(self, hole: tuple, width: int, height: int) -> tuple[int, int]:
        """Below the hole if it fits, else above, else beside it; always inside the window"""
        x0, y0, x1, y1 = hole
        area_w, area_h = self.app.winfo_width(), self.app.winfo_height()
        margin = 12
        middle_x = (x0 + x1) / 2 - width / 2
        middle_y = (y0 + y1) / 2 - height / 2

        def clamp(value: float, size: int, limit: int) -> int:
            return int(max(margin, min(value, limit - size - margin)))

        if y1 + GAP + height <= area_h - margin:
            return clamp(middle_x, width, area_w), int(y1 + GAP)
        if y0 - GAP - height >= margin:
            return clamp(middle_x, width, area_w), int(y0 - GAP - height)
        if x1 + GAP + width <= area_w - margin:
            return int(x1 + GAP), clamp(middle_y, height, area_h)
        if x0 - GAP - width >= margin:
            return int(x0 - GAP - width), clamp(middle_y, height, area_h)
        # a big panel fills the window: sit over its bottom right corner
        return area_w - width - margin, area_h - height - margin
