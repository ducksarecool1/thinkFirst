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
WINDOW_ONLY = "ThinkFirstWindow"  # Bind tag of the window alone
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
     "A ring marks a day with work due. A pink ring means some of that work is late."),
    (view_attr("day_heading"), "What's due",
     "Click a day to see what's due. Overdue work and your next four assignments are listed "
     "below it."),
    (view_attr("calendar_btn"), "The full calendar",
     "Opens a bigger calendar with the due dates from all your courses."),
]

TOURS: dict[str, list[tuple[Target, str, str]]] = {
    "HomeView:choose": [
        (view_attr("student_btn"), "I'm a student",
         "Pick this if you hand in work and get grades."),
        (view_attr("teacher_btn"), "I'm a teacher",
         "Pick this if you set assignments and grade them."),
        (view_attr("walkthrough_switch"), "This tour",
         "Turn this off to stop the tours. You can also use Guided walkthrough in the View menu."),
    ],
    "HomeView:login": [
        (view_attr("email_entry"), "Your email", "Type the email address you signed up with."),
        (view_attr("password_entry"), "Password", "Type your password and press Enter to log in."),
        (view_attr("remember_box"), "Keep me signed in",
         "Tick this to stay signed in the next time you open ThinkFirst."),
        (view_attr("signup_btn"), "New here?",
         "Create an account here. It takes a username, an email and a password."),
        (view_attr("login_btn"), "Log in", "Fill in both boxes, then click here."),
    ],
    "SignUpView": [
        (view_attr("student_radio"), "Student or teacher",
         "Choose the kind of account you want."),
        (field("username"), "Username",
         "Your username appears at the top of the screen and next to work you hand in."),
        (field("email"), "Email", "You'll use this address to log in."),
        (field("password"), "Password",
         "Use at least 6 characters, and type the same password in both boxes."),
        (view_attr("submit_btn"), "Create account",
         "Click this and ThinkFirst opens your new account."),
    ],
    "VerifyEmailView": [
        (view_attr("code_entry"), "The code",
         "Type the 6 digits from the email. ThinkFirst checks the code after the last one."),
        (view_attr("resend_btn"), "No email?",
         "Check your spam folder. If the email isn't there, click here for a new code."),
        (view_attr("confirm_btn"), "Confirm", "Click here if ThinkFirst hasn't checked your code."),
    ],
    "DashboardView": [
        (view_attr("tab_bar"), "Your dashboard",
         "Study has your sets, plans, notes and focus timer. Updates shows new assignments and "
         "grades. Courses has your classes, and Grades has your scores."),
        *CALENDAR_STEPS,
        (app_attr("logout_btn"), "Log out",
         "Signs you out. You'll need your password the next time you open ThinkFirst."),
    ],
    "TeacherDashboardView": [
        (view_attr("tab_bar"), "Your dashboard",
         "Make study sets and give them to your classes in Materials. Updates shows what students handed in. Set up "
         "your classes in Courses, and score their work in Grades."),
        (view_attr("composer"), "Share an update",
         "Click here, pick a course and write your note. Everyone in the course sees it in "
         "Updates."),
        *CALENDAR_STEPS,
        (app_attr("logout_btn"), "Log out",
         "Signs you out. You'll need your password the next time you open ThinkFirst."),
    ],
    "StudyView:student": [
        (view_attr("sidebar"), "Your study desk",
         "ThinkFirst opens here. Home has your sets and shortcuts for new ones. Plans gives you "
         "a day-by-day roadmap to a test, and Library lists all your sets. You'll find sticky "
         "notes in Notes and a timer in Focus."),
        (view_attr("new_set_btn"), "Make a study set",
         "Write or paste your notes, open a Word, PDF, text or Markdown file, or name a topic. "
         "ThinkFirst writes the terms, and you study them with flashcards, Learn and practice "
         "tests. You can also type the cards yourself."),
        (view_attr("create_row"), "Shortcuts",
         "Each tile starts a new set: write notes, upload a file, name a topic or make the cards"
         " yourself."),
        (view_attr("search_entry"), "Find a set",
         "Type part of a title to search the library below."),
        (view_attr("stat_tiles"), "Your numbers",
         "Day Streak counts the days in a row you've studied. Due for Review counts the cards "
         "it's time to see again: ones you miss come back within minutes, and ones you know wait "
         "days. Click it to review them. Terms Mastered is the share you know, and the last tile "
         "counts the assignments you have left."),
        (view_attr("assigned_list"), "Assigned to you",
         "Study sets from your teachers, with the due date and what you need to finish. The tag "
         "shows your status: Not started, In progress, Complete or Overdue. Click a set to start"
         " it."),
        (view_attr("jump_row"), "Jump back in",
         "The sets you studied last. A set with cards to review opens on its flashcards. Any other set"
         " opens where you left off."),
        (view_attr("filter_switch"), "Your library",
         "All the sets you can study. Filter them to the ones you made, the ones from your "
         "classes or the ones with cards to review."),
        (view_attr("mine_grid"), "Your sets",
         "The sets you made. The bar shows how much you've mastered, and the last line counts "
         "the cards it's time to review. Only you can see these."),
        (view_attr("shared_grid"), "From your classes",
         "Sets your teachers shared with your classes. You study them like your own, and your "
         "progress stays separate from your classmates'."),
        (view_attr("side"), "Today",
         "Due for Review lists the sets with cards it's time to see again. Click one to review it. "
         "Below it are today's study sessions, which cross off when you tick them, and your next "
         "reminders."),
        (view_attr("replay_btn"), "See this again",
         "Replays this tutorial, with the tours of the set page, the study modes and the page "
         "for making a set."),
        (view_attr("back_btn"), "Back", "Go to your dashboard for updates, courses and grades."),
    ],
    "StudyView:teacher": [
        (view_attr("sidebar"), "Your materials",
         "Home is where you make things. The library lists your sets by whether they're in a "
         "course, Assigned shows what you've given out, and Notes holds your sticky notes and "
         "reminders."),
        (view_attr("material_create"), "Make something",
         "Write a lesson, upload a Word, PDF, text or Markdown file, or name a topic, and "
         "ThinkFirst writes the terms and quiz questions. You can edit them all. A class study "
         "plan covers the days up to a test."),
        (view_attr("material_stats"), "Where your sets are",
         "How many sets you've made, how many are in a course, how many times you've assigned "
         "one, and how many aren't in a course yet. Click a number to see the list."),
        (view_attr("recent_row"), "Give them to students",
         "Add to course puts a set on the course page for the whole class. Assign gives it a due "
         "date and a goal. Click the card to edit its terms."),
        (view_attr("class_plans_row"), "Class study plans",
         "Drafts stay with you until you share them. Open one to preview it, share it or see how "
         "far each student has got."),
        (view_attr("side"), "Coming up",
         "The sets due next and how many students have finished. Click one for the results."),
        (view_attr("materials_replay_btn"), "See this again",
         "Replays this tutorial, with the tours for making sets, assigning them and checking "
         "results."),
        (view_attr("back_btn"), "Back", "Go to your dashboard for updates, courses and grades."),
    ],
    "StudyView:teacher-tools": [
        (view_attr("assigned_list"), "What you've assigned",
         "Each set with its class, due date and how many students have finished. Click one to see "
         "who's behind and which terms the class misses most."),
        (view_attr("filter_switch"), "Find a set",
         "Show all your sets, the ones in a course, or the ones that aren't in a course yet."),
        (view_attr("side"), "Coming up", "The sets due next, and your next reminders."),
        (view_attr("back_btn"), "Back", "Go back to your dashboard."),
    ],
    "StudyView": [
        (view_attr("sidebar"), "Your study desk",
         "Home has your study sets, and Plans has a study plan for each test or project. Notes "
         "is your sticky-note board. Focus has a timer and the work you still have to hand in."),
        (view_attr("new_plan_btn"), "New plan",
         "Say what the test covers and when it is. You get a day-by-day roadmap, flashcards, a "
         "practice test and Learn mode, made from your course materials."),
        (view_attr("side"), "Today",
         "Today's study sessions, the ones you missed and your next reminders. Tick off a "
         "session when you finish it."),
        (view_attr("back_btn"), "Back", "Go back to your dashboard."),
    ],
    "StudyPlanView": [
        (view_attr("level_path"), "Your path",
         "Each study day is one level: Learn, Flashcards or a practice test. Topics come back on"
         " later days so you remember them, and the path ends with a mastery check. Click a "
         "level to study it, and scroll to see the rest."),
        (view_attr("section_card"), "Where you are",
         "This shows the week on screen and how much of it you've done. If you scroll away from "
         "your level, click the button here to go back to it."),
        (view_attr("roadmap_panel"), "Road to mastery",
         "See how far you've got and what the next level covers, or pick another way to study."),
        (view_attr("back_btn"), "Back", "ThinkFirst saves your progress as you study."),
    ],
    "ClassPlanView": [
        (view_attr("levels_panel"), "What students will study",
         "Each level is one study day. Select Preview to try the cards and questions yourself."),
        (view_attr("share_btn"), "Share with class",
         "Gives each student in the course their own copy. Students you add before the due date "
         "get it too."),
        (view_attr("students_panel"), "Progress",
         "After you share the plan, see how many levels each student has finished."),
    ],
    "CreateStudyPlanView": [
        (view_attr("topic_box"), "What's on it",
         "List chapters, units and ideas you're unsure about. Your course materials fill in the "
         "rest."),
        (view_attr("pick_switch"), "Dates",
         "Pick the test date on the calendar. To begin later than today, switch to Start date."),
        (view_attr("submit_btn"), "Make my plan",
         "You can watch each step as it's written, which usually takes a minute or two. The "
         "plan opens when it's done."),
    ],
    "CreateStudySetView": [
        (view_attr("source_switch"), "Pick a source",
         "Write notes, open a file, name a topic or make the cards yourself. The page below "
         "changes to match."),
        (view_attr("notes_box"), "Your notes",
         "Type or paste class notes, a chapter or a study guide. Use the bar on top to style it,"
         " or press Ctrl+B, Ctrl+I and Ctrl+U. The x² button turns typing into math."),
        (view_attr("file_btn"), "Open a file",
         "Choose a Word, PDF, text or Markdown file. It opens on the page below, so you can edit"
         " it before you make the set. ThinkFirst trims long files to fit."),
        (view_attr("topic_entry"), "Just a topic",
         "Name a topic, like \"the causes of World War I\", and the AI writes a set without your "
         "notes. Check the terms, because the AI can get facts wrong."),
        (view_attr("card_maker"), "Make cards",
         "Type the term, press Tab, type the definition, then press Tab again for the next card."
         " Drag a card by its edge to swipe. You can study these cards in Flashcards, Learn and "
         "Practice test."),
        (view_attr("title_entry"), "Title",
         "Optional. If you leave it empty, ThinkFirst names the set after your file, your topic "
         "or the start of your notes."),
        (view_attr("form"), "Set options",
         "Make: terms for Learn, or a flashcard deck. Level: how hard the questions and wrong "
         "answers are. Count: how many terms. Language: what the set is written in. Focus on: "
         "the parts you want more of."),
        (view_attr("submit_btn"), "Make my set",
         "This usually takes under a minute, and you can watch each stage. If something goes "
         "wrong, try again. You won't lose your notes."),
    ],
    "StudySetView:student": [
        (view_attr("terms_panel"), "The terms",
         "The terms in this set and their definitions. The bar shows how many you've seen, know "
         "well and have mastered. Star a term to study only starred ones in Flashcards. In sets "
         "you made, you can edit or delete terms here."),
        (view_attr("add_btn"), "Add a term",
         "Opens the editor at the top of the list."),
        (view_attr("assignment_banner"), "Your assignment",
         "If your teacher assigned this set, you'll see what you need to finish, when it's due "
         "and how far you've got."),
        (view_attr("tab_bar"), "Three ways to study",
         "Flip and rate cards in Flashcards, answer questions in Learn until you know each term,"
         " or take a Practice test for a score."),
        (view_attr("delete_btn"), "Delete",
         "Deletes the set for good. Click twice to confirm. You'll only see this on sets you "
         "made."),
        (view_attr("back_btn"), "Back", "ThinkFirst saves your progress as you study."),
    ],
    "StudySetView:teacher": [
        (view_attr("terms_panel"), "The terms",
         "The terms in this set. Click Edit to fix a definition or the wrong answers Learn uses."
         " Students see your changes the next time they open the set."),
        (view_attr("add_btn"), "Add a term", "Opens the editor at the top of the list."),
        (view_attr("publish_panel"), "Share with classes",
         "Tick a class to let its students study this set, and untick it to stop sharing. When "
         "you assign the set, you also share it with the classes you pick."),
        (view_attr("assign_btn"), "Assign it",
         "Assign the set to whole classes or chosen students. Set a due date and what counts as "
         "done: reviewing all the flashcards, mastering the terms in Learn, or reaching a score "
         "on a practice test."),
        (view_attr("results_btn"), "Results",
         "See who has finished, who's overdue, test scores and the terms the class misses most."),
        (view_attr("tab_bar"), "Try it as a student",
         "Open Flashcards, Learn or Practice test to check the set before you assign it."),
        (view_attr("delete_btn"), "Delete",
         "Deletes the set and its assignments for everyone. Click twice to confirm."),
        (view_attr("back_btn"), "Back", "Go back to your study desk."),
    ],
    "StudySetView:flashcards": [
        (mode_attr("flashcards", "card"), "The card",
         "Click the card or press Space to flip it. Use the left and right arrow keys to change "
         "cards."),
        (mode_attr("flashcards", "rating_row"), "How well did you know it?",
         "Rate the card Again, Hard, Good or Easy, or press 1 to 4. Each button shows when "
         "you'll see the card next: Again brings it back in a few cards, and Easy waits for "
         "days. Spacing your reviews out helps you remember."),
        (mode_attr("flashcards", "starred_box"), "Starred only",
         "Study only the terms you starred. Press S to star the card on screen."),
        (mode_attr("flashcards", "shuffle_btn"), "Shuffle", "Mixes up the order of the deck."),
        (mode_attr("flashcards", "edit_btn"), "Fix a card",
         "Edit the card on screen without leaving the deck. You can do this in sets you made."),
    ],
    "StudySetView:learn": [
        (mode_attr("learn", "bar"), "Familiar and mastered",
         "A new term becomes recognised when you get it right in multiple choice, familiar after"
         " true or false, and mastered once you type the answer. A wrong answer moves it back a "
         "step."),
        (mode_attr("learn", "box"), "The question",
         "Click an answer or press 1 to 4. For true or false, press T or F. For typed answers, "
         "press Enter to check. Small typos still count, and if your wording is different, "
         "ThinkFirst checks whether you meant the same thing."),
        (mode_attr("learn", "round_label"), "Rounds",
         "Each round has a few terms, and the ones you miss come back before it ends. Between "
         "rounds you see your score and what's next."),
    ],
    "StudySetView:test": [
        (mode_attr("test", "setup"), "Set up a test",
         "Pick how many questions you want, which kinds, and a timer if you like. The AI marks "
         "written answers against the set."),
        (mode_attr("test", "ai_radio"), "Where questions come from",
         "The AI can write new questions from the set, or you can use quick ones built from its "
         "terms. The quick ones work offline and start right away."),
        (mode_attr("test", "start_btn"), "Start",
         "After you submit, you see your score, the right answers and your weak topics. You can "
         "then make a new test on those topics."),
    ],
    "StudyAssignView": [
        (view_attr("name_entry"), "Title", "Students see this title on their study desk and "
                                           "calendar."),
        (view_attr("instructions_box"), "Instructions", "Optional. Add anything students should "
                                                        "know."),
        (view_attr("course_list"), "Classes",
         "Tick the classes to assign it to. This also shares the set with them."),
        (view_attr("who_row"), "Whole class or some students",
         "Assign it to the whole class, or pick students for extra practice or a catch-up set."),
        (view_attr("score_entry"), "What counts as done",
         "Tick the modes students have to finish. For a practice test, set the score they need."),
        (view_attr("calendar"), "Due date", "Click the day it's due."),
        (view_attr("time_entry"), "Due time", "In 24-hour time, like 17:30."),
        (view_attr("submit_btn"), "Assign",
         "Students see it right away, and you go to its results."),
    ],
    "StudyAnalyticsView": [
        (view_attr("picker"), "Which assignment", "Switch between the assignments for this set."),
        (view_attr("tiles"), "Class results",
         "See how many students have finished, are in progress or are overdue, and their average"
         " best test score."),
        (view_attr("students_panel"), "Every student",
         "Each student's status, mastered terms and best test score. The numbers update as "
         "students study."),
        (view_attr("missed_panel"), "Missed most",
         "The terms students get wrong most often. You could start your next lesson with these."),
        (view_attr("delete_btn"), "Delete assignment",
         "Deletes the assignment and keeps the set. Click twice to confirm."),
    ],
    "CourseView:Upcoming": [
        (view_attr("tab_bar"), "Around the course",
         "Upcoming has announcements and new work. Classwork has every assignment, sorted into "
         "folders. Materials has the study sets for this course."),
        (view_attr("composer"), "Announce something",
         "Click here to write to the whole class. Students see it in this tab and in their "
         "Updates."),
        (view_attr("left_contrast_box"), "Due Soon",
         "The next few deadlines in this course. View all opens Classwork."),
        (view_attr("plans_panel"), "Study plans",
         "Open a plan for this course, or start a new one."),
        (view_attr("grades_btn"), "Grades", "Opens the scores for this course."),
        (view_attr("calendar_btn"), "Calendar",
         "Opens a calendar with the due dates for this course."),
    ],
    "CourseView:Classwork": [
        (view_attr("folder_list"), "Classwork",
         "Open an assignment to hand in work. If you're the teacher, open it to see and score "
         "what students handed in."),
        (view_attr("folder_controls"), "Adding work",
         "Click a folder first and the new assignment or folder goes inside it."),
    ],
    "CourseView:Materials": [
        (view_attr("material_list"), "Study sets for this course",
         "Everyone in the course can study these with flashcards, Learn and practice tests. "
         "Click one to open it."),
        (view_attr("add_material_btn"), "Add a set",
         "Pick one of the sets you've already made."),
        (view_attr("new_material_btn"), "New set",
         "Make a set and put it straight into this course."),
    ],
    "CourseView:People": [
        (view_attr("people_panel"), "Your students",
         "Everyone in the course, with their grade so far and any missing work."),
        (view_attr("add_students_btn"), "Add students",
         "Add students here, and the course appears on their dashboards."),
    ],
    "AssignmentView": [
        (view_attr("title_label"), "The assignment", "Read the instructions and the deadline "
                                                     "here."),
        (view_attr("panel"), "Hand-ins",
         "Students upload a file or write a comment to hand in work. The teacher sees each "
         "submission, can download it and gives it a grade."),
        (view_attr("back_btn"), "Back", "Go back to the page you came from."),
    ],
    "CalendarView": [
        (view_attr("calendar"), "Pick a day",
         "A ring marks a day with work due. Click it to see what's due."),
        (view_attr("summary_panel"), "This month",
         "See how many assignments are due this month and when the next deadline is."),
        (view_attr("lists_panel"), "What's due",
         "Pick a day to see what's due then and what's coming next. Click an assignment to open "
         "it."),
    ],
    "CreateCourseView": [
        (view_attr("title_entry"), "Title",
         "Your course needs a title before you can create it."),
        (view_attr("description_box"), "Description",
         "Optional. Write a sentence or two about what the course covers."),
        (view_attr("preview_card"), "Preview",
         "This is how the course looks on dashboards. It updates as you type."),
        (view_attr("submit_btn"), "Create course",
         "After you create the course, open it to add students and assignments."),
    ],
    "CreateAssignmentView": [
        (view_attr("title_entry"), "Title",
         "Students see this name in Classwork and on their calendar."),
        (view_attr("instructions_box"), "Instructions",
         "Tell students what to do. They see this on the assignment page."),
        (view_attr("calendar"), "Due date", "Click the day it's due."),
        (view_attr("time_entry"), "Due time", "In 24-hour time, like 17:30."),
        (view_attr("folder_menu"), "Folder", "Pick the Classwork folder to put it in."),
        (view_attr("submit_btn"), "Create assignment",
         "Students in the course see it as soon as you click this."),
    ],
    "AddStudentView": [
        (view_attr("list_frame"), "Students",
         "This lists all the students with accounts. Click Add next to the ones in this course."),
        (view_attr("done_btn"), "Done", "Go back to the course page."),
    ],
}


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
        for event, run in (("<Configure>", self._follow_window), ("<Unmap>", self._hide_windows),
                           ("<Map>", lambda: self._present(animate=False))):
            app.bind_class(WINDOW_ONLY, event, lambda _e, run=run: run(), add="+")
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

    def reset(self) -> None:
        self.dismissed.clear()
        self.key = ""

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

    def finish(self) -> None:
        finished = self.key
        self.dismissed.add(finished)
        self._stop()
        view = self.app.views.get(self.app.current_view or "")
        follow_on = view.coach_key() if view is not None else ""
        if follow_on and follow_on != finished:
            self.show_for(follow_on)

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
            if first:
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
        if first:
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
