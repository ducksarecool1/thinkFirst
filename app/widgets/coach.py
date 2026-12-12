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
     "Days with work due are outlined. Pink means something on that day is overdue."),
    (view_attr("day_heading"), "What's due",
     "Pick a day to see what's due then. Overdue work and what's coming up are listed under it."),
    (view_attr("calendar_btn"), "The full calendar",
     "A bigger calendar with every course at once."),
]

# each screen's steps: (what to light up, title, text). A step whose target isn't on screen
# right now (a teacher-only button seen by a student, say) is left out of the tour
TOURS: dict[str, list[tuple[Target, str, str]]] = {
    "HomeView:choose": [
        (view_attr("student_btn"), "I'm a student",
         "Students hand in work, see what's due and check their grades."),
        (view_attr("teacher_btn"), "I'm a teacher",
         "Teachers make courses, set assignments and grade what comes in."),
        (view_attr("walkthrough_switch"), "This tour",
         "Switch the tour off here whenever you like. It's under View in the menu too."),
    ],
    "HomeView:login": [
        (view_attr("email_entry"), "Your email", "Sign in with the email you signed up with."),
        (view_attr("password_entry"), "Password", "Press Enter in here to log straight in."),
        (view_attr("remember_box"), "Keep me signed in",
         "Tick this and ThinkFirst signs you back in next time you open it."),
        (view_attr("signup_btn"), "New here?",
         "Make an account first. We email you a code to confirm it's yours."),
        (view_attr("login_btn"), "Log in", "Once both boxes are filled in, log in here."),
    ],
    "SignUpView": [
        (view_attr("student_radio"), "Student or teacher", "Pick which kind of account this is."),
        (field("username"), "Username",
         "The name shown next to your work and at the top of the screen."),
        (field("email"), "Email", "We send a 6 digit code here to check it's yours."),
        (field("password"), "Password",
         "At least 6 characters, typed the same in both boxes."),
        (view_attr("submit_btn"), "Create account", "Then look in your email for the code."),
    ],
    "VerifyEmailView": [
        (view_attr("code_entry"), "The code",
         "Type the code from the email. It checks itself once every box is full."),
        (view_attr("resend_btn"), "No email?",
         "Send a new code. It's worth checking your spam folder too."),
        (view_attr("confirm_btn"), "Confirm", "Or confirm the code yourself here."),
    ],
    "DashboardView": [
        (view_attr("tab_bar"), "Your dashboard",
         "Updates shows new work and grades. Courses lists your classes, Grades has your scores."),
        *CALENDAR_STEPS,
        (app_attr("logout_btn"), "Log out", "Signs you out and forgets the saved sign-in."),
    ],
    "TeacherDashboardView": [
        (view_attr("tab_bar"), "Your dashboard",
         "Updates shows who handed in what. Courses is where you make classes, Grades is the "
         "gradebook."),
        (view_attr("composer"), "Post an update",
         "Write a note to everyone in one of your courses. It shows up in their Updates."),
        *CALENDAR_STEPS,
        (app_attr("logout_btn"), "Log out", "Signs you out and forgets the saved sign-in."),
    ],
    "CourseView": [
        (view_attr("title_label"), "The course",
         "The line under the title counts assignments and folders and says what's due next."),
        (view_attr("contrast_box"), "Materials",
         "Folders and assignments live here. Open an assignment to hand in work or see the "
         "dropbox."),
        (view_attr("folder_controls"), "Add to it",
         "Click a folder to pick it, then add a folder or an assignment inside it."),
        (view_attr("left_contrast_box"), "Due soon", "The next few assignments in this course."),
        (view_attr("calendar_btn"), "Calendar", "This course's due dates on a calendar."),
        (view_attr("add_students_btn"), "Add students",
         "Choose who's in this course. They see it on their dashboard straight away."),
    ],
    "AssignmentView": [
        (view_attr("title_label"), "The assignment", "What to do, and when it's due."),
        (view_attr("panel"), "Hand-ins",
         "Students hand in a file or a comment here. Teachers see every hand-in, download it "
         "and type a grade."),
        (view_attr("back_btn"), "Back", "Takes you back to where you opened it from."),
    ],
    "CalendarView": [
        (view_attr("calendar"), "Pick a day", "Days with work due are outlined."),
        (view_attr("summary_panel"), "The month at a glance",
         "How much is due in the month you're looking at, and what's next."),
        (view_attr("lists_panel"), "What's due",
         "The day you picked, then what's coming up. Click an assignment to open it."),
    ],
    "CreateCourseView": [
        (view_attr("title_entry"), "Title", "A title is all a course needs to start."),
        (view_attr("description_box"), "Description",
         "Optional. Tell students what the course is about."),
        (view_attr("preview_card"), "Preview", "This is how the course looks on dashboards."),
        (view_attr("submit_btn"), "Create course",
         "Then open it to add students and assignments."),
    ],
    "CreateAssignmentView": [
        (view_attr("title_entry"), "Title", "What the assignment is called."),
        (view_attr("instructions_box"), "Instructions",
         "What students should do. They see this on the assignment page."),
        (view_attr("calendar"), "Due date", "Pick the day it's due."),
        (view_attr("time_entry"), "Due time", "24-hour time, like 17:30."),
        (view_attr("folder_menu"), "Folder", "Where it goes under Materials."),
        (view_attr("submit_btn"), "Create assignment", "Students see it straight away."),
    ],
    "AddStudentView": [
        (view_attr("list_frame"), "Students",
         "Every student account. Select Add next to each one who should join this course."),
        (view_attr("done_btn"), "Done", "Back to the course."),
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
