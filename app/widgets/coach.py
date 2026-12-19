# Guided walkthrough tours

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

# Warning, transparent key, never drawn
KEY = "#010203"
SHADE = "#000000"
SHADE_ALPHA = 0.6
HOLE_PAD = 8  # Hole padding px
OUTLINE_GAP = 5  # Outline offset px
GAP = 16  # Hole to bubble gap
BUBBLE_WIDTH = 340
START_DELAY_MS = 260  # Wait for layout
MOVE_MS = 320

Target = Callable[[object, object], object]


def view_attr(name: str) -> Target:
    return lambda app, view: getattr(view, name, None)


def app_attr(name: str) -> Target:
    return lambda app, view: getattr(app, name, None)


def field(name: str) -> Target:
    return lambda app, view: getattr(view, "fields", {}).get(name)


# Target inside set mode
def mode_attr(mode: str, name: str) -> Target:
    return lambda app, view: getattr(getattr(view, "modes", {}).get(mode), name, None)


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

# Tour steps per screen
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
         "Study is your study desk: sets, plans, notes and the focus timer. Updates shows "
         "what's new: assignments, grades. Your classes live in Courses. Your scores live in "
         "Grades."),
        *CALENDAR_STEPS,
        (app_attr("logout_btn"), "Log out",
         "Signs you out. Next time you open ThinkFirst, you'll need your password."),
    ],
    "TeacherDashboardView": [
        (view_attr("tab_bar"), "Your dashboard",
         "Study is where you build study sets and assign them. Updates is where you see what "
         "students turned in. Over in Courses you set up your classes. And Grades? That's your "
         "gradebook."),
        (view_attr("composer"), "Share an update",
         "Once you've picked a course, write your note and hit Post. Then it shows up in "
         "Updates for everyone enrolled in that course."),
        *CALENDAR_STEPS,
        (app_attr("logout_btn"), "Log out",
         "Signs you out. Next time you open ThinkFirst, you'll need your password."),
    ],
    "StudyView:student": [
        (view_attr("tab_bar"), "Your study desk",
         "This is where ThinkFirst opens. Sets holds your study sets. Plans makes a day-by-day "
         "roadmap to a test. Notes is your sticky-note board, Focus is the timer, and "
         "Diagrams draws graphs from text."),
        (view_attr("new_set_btn"), "Make a study set",
         "Paste your notes, open a Markdown, text, PDF or Word file, or just name a topic. "
         "ThinkFirst turns it into terms you can study with flashcards, Learn and practice "
         "tests. You can also type every term yourself."),
        (view_attr("create_row"), "Shortcuts",
         "Each tile opens a new set already set up for that: paste notes, upload a file, "
         "name a topic, or start an empty set and type the terms."),
        (view_attr("search_entry"), "Find a set",
         "Type part of a title to narrow the library below."),
        (view_attr("stat_tiles"), "How you're doing",
         "Your streak counts days in a row you studied. Due for review is how many cards are "
         "ready to see again: click it to start on them. Mastered is the share of all your "
         "terms you've got down. The last tile counts assignments you still have to finish."),
        (view_attr("assigned_list"), "Assigned to you",
         "Study sets your teachers assigned, with the due date and what counts as done. The "
         "tag says where you are: Not started, In progress, Complete or Overdue. Click one to "
         "start on it."),
        (view_attr("jump_row"), "Jump back in",
         "The sets you studied last. If cards are due, the card says how many and opens "
         "straight on flashcards; otherwise it picks up where you were."),
        (view_attr("filter_switch"), "Your library",
         "Every set you can study. Show all of them, only the ones you made, the ones from "
         "your classes, or only sets with cards due for review."),
        (view_attr("mine_grid"), "Your sets",
         "Every set you made. The bar shows how much of it you've mastered, and the last line "
         "says how many cards are due for review. Only you can see these."),
        (view_attr("shared_grid"), "From your classes",
         "Sets your teachers shared with your classes. Study them the same way; your "
         "progress is yours alone."),
        (view_attr("side"), "Today",
         "Cards due for review, today's study plan sessions, and your next reminders. Click a "
         "set here to review its due cards right away."),
        (view_attr("replay_btn"), "See this again",
         "Plays this tutorial from the start, including the tours of the set page, each "
         "study mode, and the screen for making a set."),
        (view_attr("back_btn"), "Back", "Takes you to your dashboard: updates, courses and grades."),
    ],
    "StudyView:teacher": [
        (view_attr("tab_bar"), "Your study desk",
         "This is where ThinkFirst opens. Sets holds the study sets you build for your "
         "classes. Plans, Notes, Focus and Diagrams are your own study tools."),
        (view_attr("new_set_btn"), "Build a study set",
         "Paste a lesson, open a Markdown, text, PDF or Word file, or name a topic, and "
         "ThinkFirst writes the terms, definitions and wrong answers for quizzes. Or start "
         "empty and type every term yourself. You can edit anything it writes."),
        (view_attr("create_row"), "Shortcuts",
         "Start a set from a lesson's notes, a file, a topic, or an empty list in one click."),
        (view_attr("stat_tiles"), "At a glance",
         "Your own streak, cards due and mastery, if you study your sets too, and how many "
         "study assignments you've made."),
        (view_attr("assigned_list"), "Your assignments",
         "Every study assignment you've given, with its class and due date. Click one to see "
         "who has finished, who's behind, and which terms the class misses most."),
        (view_attr("filter_switch"), "Your library",
         "All your sets, with search above. Filter to your own sets, sets from other "
         "teachers' classes, or sets with cards due."),
        (view_attr("mine_grid"), "Your sets",
         "Open a set to edit its terms, share it with classes, assign it, or see results. "
         "Students only see a set once you share or assign it."),
        (view_attr("side"), "Today",
         "Cards due for review, study plan sessions and your next reminders."),
        (view_attr("replay_btn"), "See this again",
         "Plays this tutorial from the start, including the tours for building, assigning "
         "and checking results."),
        (view_attr("back_btn"), "Back", "Takes you to your dashboard: updates, courses and grades."),
    ],
    "StudyView": [
        (view_attr("tab_bar"), "Your study desk",
         "Sets holds your study sets. Plans holds a study plan for each test or project. Notes "
         "is your sticky-note board. Focus has the timer and the work you still have to hand "
         "in. Diagrams is where you write graphs and diagrams as text and see them drawn."),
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
    "CreateStudySetView": [
        (view_attr("source_switch"), "Where it comes from",
         "Paste notes, open a file, or just name a topic. Pick one here and the box below "
         "changes to match."),
        (view_attr("notes_box"), "Your notes",
         "Paste anything: class notes, a chapter, a study guide. Markdown works, and so does "
         "math written as LaTeX, like $x^2$. The preview on the right shows it rendered."),
        (view_attr("file_btn"), "Open a file",
         "Choose a Markdown (.md), text, PDF or Word file. Headings, lists and math in a "
         "Markdown file come through as written, so it's the best way to bring in notes from "
         "another app. Long files are trimmed to fit, and the note under the button says so."),
        (view_attr("topic_entry"), "Just a topic",
         "No notes? Name a topic, like \"the causes of World War I\", and it writes a set from "
         "what it knows. Check it over, since there's no source to stay true to."),
        (view_attr("title_entry"), "Title",
         "Optional. Leave it empty and the set is named after your file, topic or the start "
         "of your notes."),
        (view_attr("form"), "How it's made",
         "Make sets up terms for Learn or a flashcard deck. Level sets how hard the wrong "
         "answers and questions are. Count is how many terms. Language is what it's written "
         "in. Focus on lets you name the parts that matter most."),
        (view_attr("preview_panel"), "Preview",
         "What you pasted or opened, rendered the way it'll look while you study."),
        (view_attr("submit_btn"), "Make my set",
         "Usually takes under a minute. You'll see each stage as it happens: reading, "
         "picking ideas, writing terms, checking them. If something goes wrong, you can try "
         "again without losing your notes."),
        (view_attr("manual_btn"), "Type it yourself",
         "Starts an empty set and opens the editor, so you can add every term and definition "
         "by hand."),
    ],
    "StudySetView:student": [
        (view_attr("terms_panel"), "The terms",
         "Every term in the set with its definition. The bar shows how many you've seen, "
         "know well and have mastered. Star a term to study just the starred ones in "
         "Flashcards. In your own sets, Edit and Delete sit beside each term."),
        (view_attr("add_btn"), "Add a term",
         "Opens the editor at the top of the list. Markdown and LaTeX work here too."),
        (view_attr("assignment_banner"), "Your assignment",
         "If a teacher assigned this set, this says what counts as done, when it's due, and "
         "how far along you are. It updates as you study."),
        (view_attr("tab_bar"), "Three ways to study",
         "Flashcards to flip and rate, Learn to quiz you until every term sticks, and "
         "Practice test for a marked test with a score at the end."),
        (view_attr("delete_btn"), "Delete",
         "Deletes the set for good. Click twice to be sure. Only sets you made have this."),
        (view_attr("back_btn"), "Back", "Your progress saves as you go."),
    ],
    "StudySetView:teacher": [
        (view_attr("terms_panel"), "The terms",
         "Every term in the set. Click Edit to fix a definition or the wrong answers "
         "Learn uses; changes reach students the next time they open the set."),
        (view_attr("add_btn"), "Add a term", "Opens the editor at the top of the list."),
        (view_attr("publish_panel"), "Share with classes",
         "Tick a class to let everyone in it study this set. Untick to take it back. "
         "Assigning the set also shares it with the classes you pick."),
        (view_attr("assign_btn"), "Assign it",
         "Give it to whole classes or chosen students, with a due date and time and what "
         "counts as done: review every flashcard, master every term in Learn, or score a "
         "minimum on a practice test."),
        (view_attr("results_btn"), "Results",
         "See each assignment's progress: who has finished, who's overdue, test scores and "
         "the terms the class misses most."),
        (view_attr("tab_bar"), "Try it as a student",
         "Flashcards, Learn and Practice test work for you too, so you can check the set "
         "before you assign it."),
        (view_attr("delete_btn"), "Delete",
         "Deletes the set and its assignments for everyone. Click twice to be sure."),
        (view_attr("back_btn"), "Back", "Back to your study desk."),
    ],
    "StudySetView:flashcards": [
        (mode_attr("flashcards", "card"), "The card",
         "Click it, or press Space, to flip between the term and its definition. Use the left "
         "and right arrow keys to move between cards."),
        (mode_attr("flashcards", "rating_row"), "How well did you know it?",
         "Again, Hard, Good or Easy (or keys 1 to 4). Each button shows when you'd see the "
         "card next. Again brings it back in a few cards; Easy pushes it out for days. That "
         "spacing is what makes it stick."),
        (mode_attr("flashcards", "starred_box"), "Starred only",
         "Study just the terms you starred. Press S to star the card that's showing."),
        (mode_attr("flashcards", "shuffle_btn"), "Shuffle", "Mixes up the order of the deck."),
        (mode_attr("flashcards", "edit_btn"), "Fix a card",
         "Edit the card that's showing without leaving the deck. Only in sets you made."),
    ],
    "StudySetView:learn": [
        (mode_attr("learn", "bar"), "Familiar and mastered",
         "Every term starts new. Get it right in multiple choice and it's recognised, then "
         "true or false makes it familiar, and typing the answer masters it. A wrong answer "
         "moves it back a step."),
        (mode_attr("learn", "box"), "The question",
         "Click an answer or press 1 to 4. For true or false, press T or F. For typed "
         "answers, press Enter to check. Small typos still count, and when it's close but "
         "not exact, ThinkFirst checks whether you meant the same thing."),
        (mode_attr("learn", "round_label"), "Rounds",
         "A round is a handful of terms. Missed terms come back in the same round. Between "
         "rounds you'll see what you got and what's next."),
    ],
    "StudySetView:test": [
        (mode_attr("test", "setup"), "Set up a test",
         "Pick how many questions, which kinds (multiple choice, true or false, matching, "
         "short answer, written), and a timer if you want one. Written answers are marked by "
         "AI against the set."),
        (mode_attr("test", "ai_radio"), "Where questions come from",
         "Fresh questions written from the set, or quick ones built straight from the terms. "
         "The second works offline and starts right away."),
        (mode_attr("test", "start_btn"), "Start",
         "After you submit, you get your score, each question with the right answer, your "
         "weak topics, and a button to make a new test on just those."),
    ],
    "StudyAssignView": [
        (view_attr("name_entry"), "Title", "What students see on their study desk and calendar."),
        (view_attr("instructions_box"), "Instructions", "Optional. Anything students should know."),
        (view_attr("course_list"), "Classes",
         "Tick the classes to assign it to. The set is shared with each one."),
        (view_attr("student_list"), "Whole class or some students",
         "Leave it on the whole class, or pick students: useful for extra practice or a "
         "catch-up set."),
        (view_attr("score_entry"), "What counts as done",
         "Tick the modes students have to finish. For a practice test, set the score they "
         "need."),
        (view_attr("calendar"), "Due date", "Click the day it's due."),
        (view_attr("time_entry"), "Due time", "In 24-hour time, like 17:30."),
        (view_attr("submit_btn"), "Assign",
         "Students see it right away. Then you're taken to its results."),
    ],
    "StudyAnalyticsView": [
        (view_attr("picker"), "Which assignment", "Switch between the assignments for this set."),
        (view_attr("tiles"), "The class at a glance",
         "How many have finished, the average best test score, and how many are in progress "
         "or overdue."),
        (view_attr("students_panel"), "Every student",
         "Each student's status, how many terms they've mastered, and their best test score. "
         "It updates when students study."),
        (view_attr("missed_panel"), "Missed most",
         "The terms students get wrong most often. A good place to start the next lesson."),
        (view_attr("delete_btn"), "Delete assignment",
         "Deletes the assignment. The set stays. Click twice to be sure."),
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


# Keep window above owner
def keep_above(window: tk.Toplevel, owner) -> None:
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


# Run screen tours
class Coach:

    def __init__(self, app) -> None:
        self.app = app
        self.dismissed: set[str] = set()
        self.key = ""
        self.steps: list[tuple[object, str, str]] = []
        self.index = 0
        self.active = False
        self._present_after: str | None = None
        self._following = False
        # Replayed screens
        self.forced: tuple[str, ...] = ()
        self.shade = Shade(app)
        self.bubble = Bubble(app, self)
        # Window-only configure events
        app.bind("<Configure>", lambda e: self._follow_window() if e.widget is app else None,
                 add="+")
        app.bind("<Unmap>", lambda e: self._hide_windows() if e.widget is app else None, add="+")
        app.bind("<Map>", lambda e: self._present(animate=False) if e.widget is app else None,
                 add="+")
        app.bind("<Escape>", lambda _e: self.skip() if self.active else None, add="+")

    # Read by tests and buttons
    @property
    def step_title(self) -> str:
        return self.steps[self.index][1] if self.active else ""

    def target(self):
        return self.steps[self.index][0] if self.active else None

    def show_for(self, key: str) -> None:
        if key == self.key and self.active:
            self._present(animate=False)  # Follow redrawn screen
            return
        if self.active:
            # Don't replay half-done tour
            self.dismissed.add(self.key)
        self._stop()
        self.key = key
        if key in self.dismissed or not (settings.current.walkthrough or self._forced(key)):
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

    # Replay every tour
    def reset(self) -> None:
        self.dismissed.clear()
        self.key = ""

    # Replay given screens
    def replay(self, prefixes: tuple[str, ...]) -> None:
        self.forced = tuple(prefixes)
        self.dismissed = {k for k in self.dismissed if not self._forced(k)}
        self._stop()
        self.key = ""

    def _forced(self, key: str) -> bool:
        return key.split(":")[0] in self.forced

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

    # Finish or chain tour
    def finish(self) -> None:
        finished = self.key
        self.dismissed.add(finished)
        self._stop()
        view = self.app.views.get(self.app.current_view or "")
        follow_on = view.coach_key() if view is not None else ""
        if follow_on and follow_on != finished:
            self.show_for(follow_on)

    # Skip every part
    def skip(self) -> None:
        base = self.key.split(":")[0]
        self.dismissed.update(k for k in TOURS if k.split(":")[0] == base)
        self.dismissed.add(self.key)
        self._stop()

    def turn_off(self) -> None:
        self.forced = ()
        self._stop()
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

    # Check laid out on screen
    def _on_screen(self, widget) -> bool:
        widget = getattr(widget, "_parent_frame", widget)  # Outer frame of scrollables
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
        except tk.TclError:  # Widget torn down
            self._stop()
            return
        self.shade.show(hole, animate)
        self.bubble.show(title, text, self.index, len(self.steps), hole)


# Dimmed shade layer
class Shade:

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
        # Redraw once stopped
        moving = any(t["key"] == (id(self), "move") for t in Animator.of(self.canvas).tweens)
        self.outline.draw(coords, config.COLOR_ACCENT, 2.6, drawable.settled() and not moving)


# Tour speech bubble
class Bubble:

    def __init__(self, app, coach: Coach) -> None:
        self.app = app
        self.shade_window = coach.shade.window  # Owned by shade window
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
            # Order matters, after not before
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

    # Place bubble near hole
    def _place(self, hole: tuple, width: int, height: int) -> tuple[int, int]:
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
        # Corner over big panels
        return area_w - width - margin, area_h - height - margin
