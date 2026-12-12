"""The guided walkthrough: one short tip per screen, in a speech bubble at the bottom right"""

import customtkinter as ctk

from app import config, settings
from app.widgets.sketch import Animator, sketch, spring

TIPS = {
    "HomeView:choose": "Start by picking who you are. Students hand in work. Teachers set it and grade it.",
    "HomeView:login": "Sign in with the email you signed up with. New here? Choose Create an account.",
    "SignUpView": "Pick student or teacher, then fill in every box. Passwords need 6 characters or more.",
    "VerifyEmailView": "Type the code from the email we just sent you. It checks itself once every box is full.",
    "DashboardView": "Updates shows new work and your grades. The calendar on the right shows what is due and what is late.",
    "TeacherDashboardView": "Updates shows who handed in what. Open Courses to make a course, then add students and assignments inside it.",
    "CourseView": "Folders and assignments are under Materials. Open an assignment to hand in work or see the dropbox.",
    "AssignmentView": "Students hand in a file or a comment here. Teachers see every hand-in, download it and type a grade.",
    "CalendarView": "Days with work due are outlined in cyan. Pick a day to see what is due then.",
    "CreateCourseView": "A title is enough to start. You can add students once the course exists.",
    "CreateAssignmentView": "Give it a title, pick the due date on the calendar and choose a folder if you like.",
    "AddStudentView": "Add each student who should see this course. They appear on their dashboard straight away.",
}
BUBBLE_WIDTH = 300
TAIL = 18


class Coach(ctk.CTkFrame):
    def __init__(self, app) -> None:
        super().__init__(app, fg_color=config.COLOR_BG, corner_radius=config.RADIUS_CARD,
                         border_width=0, border_color=config.COLOR_ACCENT, width=BUBBLE_WIDTH)
        self.app = app
        self.dismissed: set[str] = set()
        self.key = ""
        sketch(self, width=1.8, tail=TAIL, color=config.COLOR_ACCENT_SOFT)
        self.text_label = ctk.CTkLabel(
            self, text="", font=config.FONT_BODY, text_color=config.COLOR_TEXT,
            justify="left", wraplength=BUBBLE_WIDTH - 44, anchor="w",
        )
        self.text_label.pack(anchor="w", padx=22, pady=(16, 6))
        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(fill="x", padx=14, pady=(0, 14 + TAIL))
        self.got_it_btn = ctk.CTkButton(
            buttons, text="Got it", command=self.dismiss, width=70, height=28,
            font=config.FONT_SMALL, fg_color="transparent", hover_color=config.COLOR_HOVER,
            text_color=config.COLOR_ACCENT_SOFT, corner_radius=config.RADIUS_BUTTON,
        )
        self.got_it_btn.pack(side="right")
        self.stop_btn = ctk.CTkButton(
            buttons, text="Stop showing tips", command=self.turn_off, width=70, height=28,
            font=config.FONT_SMALL, fg_color="transparent", hover_color=config.COLOR_HOVER,
            text_color=config.COLOR_TEXT_MUTED, corner_radius=config.RADIUS_BUTTON,
        )
        self.stop_btn.pack(side="right", padx=(0, 4))

    def show_for(self, key: str) -> None:
        self.key = key
        text = TIPS.get(key) or TIPS.get(key.split(":")[0])
        if not settings.current.walkthrough or not text or key in self.dismissed:
            self.place_forget()
            return
        self.text_label.configure(text=text)
        self.place(relx=1.0, rely=1.0, x=-22, y=-34, anchor="se")
        self.lift()
        self._sketch.draw_on()

        def step(t: float) -> None:
            self.place(y=-34 + 14 * (1 - t))

        Animator.of(self).tween(520, step, spring, key=(id(self), "enter"))

    def dismiss(self) -> None:
        self.dismissed.add(self.key)
        self.place_forget()

    def turn_off(self) -> None:
        self.app.set_setting("walkthrough", False)
