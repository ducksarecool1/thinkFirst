# Study sandbox checks
from __future__ import annotations

import time
import traceback
from datetime import date, timedelta

from app import settings
from app.services import SupabaseError
from app.views import study_view
from study_sandbox import engine
from study_sandbox.backend import DB

NOTES = """# Quadratics

**Vertex**: the highest or lowest point of a parabola
- **Axis of symmetry** - the vertical line through the vertex
- Roots: where the graph crosses the x axis
| Term | Meaning |
|---|---|
| Discriminant | b^2 - 4ac, the number of real roots |
"""


def run_now(work, on_done):
    try:
        result = work()
    except SupabaseError as exc:
        on_done(None, exc)
        return
    on_done(result, None)


class Failed(AssertionError):
    pass


def expect(condition, message: str) -> None:
    if not condition:
        raise Failed(message)


# Fresh app per check
def fresh_app():
    import study
    engine.STAGE_DELAY = 0
    study_view.PLAY_INTRO = False
    study_view.MIN_LOADING_MS = 0
    app = study.build(tours=False)
    settings.current.animations = False
    app.withdraw()
    app.run_in_background = run_now
    return app, study


def signed_in(app, study, name: str):
    study.sign_in_as(app, study.user_named(name))
    # Teachers start on their dashboard
    if app.current_view == "TeacherDashboardView":
        app.views["TeacherDashboardView"]._open_study()
    expect(app.current_view == "StudyView", f"{name} should land on Study, got {app.current_view}")
    return app.views["StudyView"]


def learn_until_mastered(learn) -> None:
    for _ in range(200):
        if learn.run.finished:
            return
        q = learn.question
        if q is None or learn.actions.winfo_manager():
            learn.continue_btn.invoke()
            continue
        if q.kind == "mc":
            learn.pick(q.answer)
        elif q.kind == "tf":
            learn.pick_tf(q.statement_true)
        else:
            learn.typed_var.set(q.answer)
            learn.submit_typed()
        if learn._next_after is not None:
            learn.after_cancel(learn._next_after)
            learn._next_after = None
            learn.advance()
    raise Failed("Learn never finished")


def make_set(app, study_desk, source: str, text: str, make: str = "learn"):
    study_desk.new_set_btn.invoke()
    create = app.views["CreateStudySetView"]
    create.source_var.set(source)
    create._sync_source()
    if source == "Write notes":
        create.notes_box.insert("1.0", text)
    else:
        create.topic_var.set(text)
    create.make_var.set(make)
    create.submit_btn.invoke()
    return create


def check_teacher_desk(app, study):
    desk = signed_in(app, study, "msrivera")
    titles = sorted(s.title for s in desk.study_sets)
    expect(titles == ["Algebra vocab", "Cell organelles", "Photosynthesis",
                      "World War 2 key terms"], f"teacher's sets: {titles}")
    expect(len(desk.study_assignments) == 3, f"assignments: {len(desk.study_assignments)}")
    expect(desk.coach_key() == "StudyView:teacher", desk.coach_key())
    expect(desk.current_tab == "Materials", desk.current_tab)
    made = desk.material_values["All"].cget("text")
    expect(made == "4", f"sets made: {made}")
    expect(desk.material_values["Not shared"].cget("text") == "1", "Algebra vocab is loose")


def check_course_materials(app, study):
    desk = signed_in(app, study, "msrivera")
    algebra = next(s for s in desk.study_sets if s.title == "Algebra vocab")
    course = next(c for c in desk.courses if c.title == "Algebra II")
    desk.put_in_course(algebra, course, True)
    expect({"set_id": int(algebra.id), "course_id": int(course.id)} in DB["links"], "added")
    app.log_out()
    signed_in(app, study, "zoe")
    page = app.views["CourseView"]
    page.set_course(course)
    app.show_view("CourseView")
    page.show_tab("Materials")
    expect(algebra.id in page.material_rows, f"zoe's materials: {list(page.material_rows)}")
    page.open_material(page.course_sets[0])
    expect(app.current_view == "StudySetView", app.current_view)


def check_results_for_cells(app, study):
    desk = signed_in(app, study, "msrivera")
    cells = next(a for a in desk.study_assignments if a.set_title == "Cell organelles")
    desk.open_assignment(cells)
    expect(app.current_view == "StudyAnalyticsView", app.current_view)
    report = app.views["StudyAnalyticsView"].report
    expect(len(report.students) == 8, f"8 Biology students, got {len(report.students)}")
    expect(report.count("complete") == 2, f"complete: {report.count('complete')}")
    expect(report.count("not_started") == 3, f"not started: {report.count('not_started')}")
    expect(report.missed, "missed terms should be listed")


def check_overdue_and_targeted(app, study):
    desk = signed_in(app, study, "msrivera")
    photo = next(a for a in desk.study_assignments if a.set_title == "Photosynthesis")
    desk.open_assignment(photo)
    report = app.views["StudyAnalyticsView"].report
    expect(report.count("overdue") >= 4, f"overdue: {report.count('overdue')}")
    ww2 = next(a for a in desk.study_assignments if a.set_title == "World War 2 key terms")
    desk.open_assignment(ww2)
    report = app.views["StudyAnalyticsView"].report
    expect(len(report.students) == 4, f"WW2 is for 4 students, got {len(report.students)}")


def check_teacher_makes_publishes_assigns(app, study):
    desk = signed_in(app, study, "msrivera")
    make_set(app, desk, "Write notes", NOTES)
    expect(app.current_view == "StudySetView", f"after making: {app.current_view}")
    page = app.views["StudySetView"]
    terms = [i.term for i in page.items]
    expect(terms == ["Vertex", "Axis of symmetry", "Roots", "Discriminant"], f"terms: {terms}")
    expect(page.assign_btn.winfo_manager(), "teacher sees Assign")
    page.set_published("3", True)
    expect({"set_id": int(page.study_set.id), "course_id": 3} in DB["links"], "published")
    page.assign_btn.invoke()
    assign = app.views["StudyAssignView"]
    for cid, var in assign.course_vars.items():
        var.set(cid == "3")
    assign._on_pick(date.today() + timedelta(days=2))
    assign.submit_btn.invoke()
    expect(app.current_view == "StudyAnalyticsView", f"after assigning: {app.current_view}")
    report = app.views["StudyAnalyticsView"].report
    expect(report.count("not_started") == 5, f"Algebra II has 5 students: {report.count('not_started')}")
    return page.study_set.id


def check_student_completes_it(app, study):
    set_id = check_teacher_makes_publishes_assigns(app, study)
    app.log_out()
    desk = signed_in(app, study, "zoe")
    mine = [a for a in desk.study_assignments if a.set_id == set_id]
    expect(mine, "zoe should see the new Algebra assignment")
    desk.open_assignment(mine[0])
    page = app.views["StudySetView"]
    expect(page.mode == "learn", f"opens on Learn, got {page.mode}")
    learn = page.modes["learn"]
    learn_until_mastered(learn)
    learn.leave()
    page.flush()
    row = next(r for r in DB["study_submissions"] if r["student_id"] == "student-zoe"
               and str(r["assignment_id"]) == mine[0].id)
    expect(row["status"] == "complete", f"zoe's status: {row['status']}")
    app.log_out()
    desk = signed_in(app, study, "msrivera")
    desk.open_assignment(next(a for a in desk.study_assignments if a.set_id == set_id))
    report = app.views["StudyAnalyticsView"].report
    expect(report.count("complete") == 1, f"teacher sees 1 complete: {report.count('complete')}")


def check_topic_set_flashcards_and_test(app, study):
    desk = signed_in(app, study, "msrivera")
    make_set(app, desk, "Just a topic", "Photosynthesis, 9th grade", make="flashcards")
    page = app.views["StudySetView"]
    expect(len(page.items) == 10, f"photosynthesis bank: {len(page.items)}")
    page.show_mode("flashcards")
    cards = page.modes["flashcards"]
    for _ in range(30):
        if cards.run.finished:
            break
        cards.flip()
        cards.rate("good")
    expect(cards.run.finished, "flashcard pass should finish")
    page.show_mode("test")
    test = page.modes["test"]
    test.start({"count": 5, "types": ["mc", "tf", "short"], "minutes": 5, "source": "ai",
                "weak_topics": [], "focus_ids": []})
    expect(len(test.questions) == 5, f"test questions: {len(test.questions)}")
    test.submit()
    expect(any(a["user_id"] == "teacher-rivera" for a in DB["attempts"]), "attempt saved")


def check_engine_failure(app, study):
    desk = signed_in(app, study, "msrivera")
    create = make_set(app, desk, "Write notes", "Cells: tiny units #fail\nAtom: smallest unit of matter here")
    expect(app.current_view == "CreateStudySetView", app.current_view)
    expect(create.loader.failed, "loader should show the failure")


def check_student_desk(app, study):
    desk = signed_in(app, study, "maya")
    titles = sorted(s.title for s in desk.study_sets)
    expect(titles == ["Cell organelles", "Chemistry basics", "Photosynthesis", "Spanish basics"],
           f"maya's sets: {titles}")
    expect(desk.coach_key() == "StudyView:student", desk.coach_key())
    expect(not any(s.title == "World War 2 key terms" for s in desk.study_sets), "not maya's class")


def check_search_filters_and_quick_create(app, study):
    desk = signed_in(app, study, "maya")
    expect(desk.greeting_label.cget("text").endswith("maya"), desk.greeting_label.cget("text"))
    expect([s.title for s in desk._recent_sets()][0], "jump back in should list sets")
    desk.search_entry.insert(0, "cell")
    desk._fill_library()
    expect(sorted(desk.set_cards) == [s.id for s in desk.study_sets if s.title == "Cell organelles"],
           f"search 'cell' shows {len(desk.set_cards)} cards")
    desk.search_entry.delete(0, "end")
    desk.filter_var.set("Mine")
    desk._fill_library()
    mine = [s.title for s in desk.study_sets if s.id in desk.set_cards]
    expect(mine == ["Spanish basics"], f"Mine filter: {mine}")
    desk.filter_var.set("From classes")
    desk._fill_library()
    expect(len(desk.set_cards) == 3, f"From classes: {len(desk.set_cards)}")
    desk.new_set("topic")
    create = app.views["CreateStudySetView"]
    expect(app.current_view == "CreateStudySetView" and create.source_kind == "topic",
           f"topic tile opens {app.current_view} on {create.source_kind}")


def check_no_network():
    import urllib.request
    try:
        urllib.request.urlopen("https://example.com")
    except RuntimeError:
        return
    raise Failed("network calls should be blocked")


CHECKS = [check_teacher_desk, check_course_materials, check_results_for_cells, check_overdue_and_targeted,
          check_teacher_makes_publishes_assigns, check_student_completes_it,
          check_topic_set_flashcards_and_test, check_engine_failure, check_student_desk,
          check_search_filters_and_quick_create]


# Part of the checks, for running side by side
def run(part: int = 0, parts: int = 1) -> int:
    failures = 0
    check_no_network()
    checks = CHECKS[part::parts]
    for check in checks:
        started = time.monotonic()
        app, study = fresh_app()
        try:
            check(app, study)
            print(f"ok    {check.__name__} ({time.monotonic() - started:.1f}s)")
        except Exception as exc:
            failures += 1
            print(f"FAIL  {check.__name__}: {exc}")
            if not isinstance(exc, Failed):
                traceback.print_exc()
        finally:
            app.destroy()
    print(f"{len(checks) - failures} of {len(checks)} sandbox checks passed")
    return 1 if failures else 0
