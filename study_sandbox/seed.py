# Mock school data
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from study_sandbox import backend
from study_sandbox.backend import DB, PASSWORD
from study_sandbox.engine import TOPICS

TEACHER = "teacher-rivera"
OTHER_TEACHER = "teacher-okafor"
STUDENTS = {
    "student-maya": "maya", "student-leo": "leo", "student-priya": "priya",
    "student-sam": "sam", "student-ava": "ava", "student-noah": "noah",
    "student-zoe": "zoe", "student-omar": "omar", "student-lena": "lena",
    "student-kai": "kai",
}


def _at(days: float = 0, hours: float = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days, hours=hours)).isoformat()


def _profile(user: str, username: str, role: str) -> None:
    DB["profiles"][user] = {"username": username, "role": role,
                            "email": f"{username}@study.test", "password": PASSWORD}


def _course(cid: int, title: str, description: str, teacher: str, students: list[str]) -> None:
    DB["courses"].append({"id": cid, "title": title, "description": description,
                          "teacher_id": teacher})
    for s in students:
        DB["enrollments"].add((cid, s))


def _assignment(cid: int, title: str, days: float, instructions: str) -> int:
    aid = backend.next_id("assignments")
    DB["assignments"].append({"id": aid, "course_id": cid, "title": title,
                              "instructions": instructions, "due_at": _at(days), "points": 100,
                              "folder_id": None, "created_at": _at(-14)})
    return aid


def _hand_in(aid: int, student: str, days: float, grade: float | None) -> None:
    DB["submissions"].append({"assignment_id": aid, "student_id": student,
                              "file_path": "", "file_name": "", "comment": "Done!",
                              "grade": grade, "submitted_at": _at(days)})


def _set(owner: str, title: str, bank: str, description: str, kind: str = "topic",
         days_old: float = 5) -> int:
    sid = backend.next_id("sets")
    DB["sets"].append({"id": sid, "owner_id": owner, "title": title, "description": description,
                       "language": "Spanish" if bank == "spanish" else "", "source_kind": kind,
                       "source_name": bank.title() if kind == "topic" else "",
                       "created_at": _at(-days_old), "updated_at": _at(-days_old / 2)})
    terms = TOPICS[bank]
    for position, (term, definition, topic) in enumerate(terms):
        others = [d for _t, d, _p in terms if d != definition]
        random.Random(sid * 100 + position).shuffle(others)
        DB["items"].append({"id": backend.next_id("items"), "set_id": sid, "position": position,
                            "term": term, "definition": definition, "answers": [],
                            "distractors": others[:3], "explanation": f"{term}: {definition}.",
                            "topic": topic, "source_ref": ""})
    return sid


def _study_assignment(sid: int, cid: int, title: str, due_days: float, modes: list[str],
                      min_score: float = 80, student_ids: list[str] | None = None,
                      instructions: str = "") -> dict:
    row = {"id": backend.next_id("study_assignments"), "set_id": sid, "course_id": cid,
           "title": title, "instructions": instructions, "due_at": _at(due_days),
           "student_ids": student_ids, "modes": modes, "min_score": min_score,
           "created_at": _at(-6)}
    DB["study_assignments"].append(row)
    return row


def _progress(student: str, sid: int, share: float, mastery: int, rng: random.Random,
              days_ago: float = 1) -> None:
    items = [i for i in DB["items"] if i["set_id"] == sid]
    for item in items[: round(len(items) * share)]:
        right = rng.randint(2, 6)
        wrong = rng.randint(0, 3)
        DB["progress"].append({
            "user_id": student, "set_id": sid, "item_id": item["id"],
            "mastery": mastery,
            "starred": rng.random() < 0.15, "ease": 2.5, "interval_days": 1.0,
            "due_at": _at(rng.choice([-1, -0.2, 1, 3])), "reps": rng.randint(1, 4),
            "lapses": rng.randint(0, 1), "correct": right, "wrong": wrong,
            "last_seen": _at(-days_ago)})
    if share:
        DB["sessions"].append({"user_id": student, "set_id": sid, "mode": "learn",
                               "answered": 20, "correct": 16, "started_at": _at(-days_ago)})


def _attempt(student: str, sid: int, score: float, days_ago: float) -> None:
    DB["attempts"].append({"user_id": student, "set_id": sid, "test_id": None,
                           "score": score, "correct": round(score / 10), "total": 10,
                           "answers": [], "weak_topics": [], "finished_at": _at(-days_ago)})


def _sync(assignment: dict) -> None:
    students = assignment["student_ids"] or [
        s for c, s in DB["enrollments"] if c == assignment["course_id"]]
    for s in students:
        row = backend.submission_for(assignment, s)
        if row["status"] != "not_started":
            DB["study_submissions"].append(row)


def seed() -> None:
    backend.reset()
    rng = random.Random(7)

    # Sample people
    _profile(TEACHER, "msrivera", "teacher")
    _profile(OTHER_TEACHER, "mrokafor", "teacher")
    for user, name in STUDENTS.items():
        _profile(user, name, "student")
    everyone = list(STUDENTS)

    # Sample classes
    _course(1, "Biology 101", "Cells, energy and living systems", TEACHER, everyone[:8])
    _course(2, "World History", "The twentieth century, 1900 to 1950", TEACHER,
            everyone[2:8])
    _course(3, "Algebra II", "Functions, quadratics and graphs", TEACHER, everyone[5:])
    _course(4, "Chemistry", "Atoms, bonds and reactions", OTHER_TEACHER, everyone[:5])

    # Ordinary coursework
    lab = _assignment(1, "Cell model lab report", -2, "Photograph your model and label 8 organelles.")
    for i, s in enumerate(everyone[:6]):
        _hand_in(lab, s, -2.5 + i * 0.2, [92, 85, 78, None, 88, None][i])
    _assignment(1, "Photosynthesis worksheet", 4, "Answer questions 1 to 12.")
    essay = _assignment(2, "Causes of WWII essay", 6, "800 words, three causes, one source each.")
    _hand_in(essay, "student-priya", -0.5, None)
    _assignment(3, "Quadratics problem set", 2, "Problems 4 to 30, even numbers.")
    _assignment(4, "Bonding quiz prep", 3, "Read chapter 4.")
    for cid, body, days in [
        (1, "Lab coats on Thursday, we're looking at onion cells under the microscope.", -1),
        (1, "New study set: Cell organelles. It's assigned, have Learn finished by Friday.", -3),
        (2, "Essay rubric is in the Materials folder.", -2),
        (3, "Test on quadratics next week, use the Algebra vocab set to warm up.", -0.3),
    ]:
        DB["posts"].append({"id": backend.next_id("posts"), "course_id": cid, "body": body,
                            "created_at": _at(days)})

    # Teacher's study sets
    cells = _set(TEACHER, "Cell organelles", "cell", "Every organelle on the unit test.")
    photo = _set(TEACHER, "Photosynthesis", "photosynthesis", "Light reactions and the Calvin cycle.")
    ww2 = _set(TEACHER, "World War 2 key terms", "world war", "Causes, alliances and turning points.")
    _set(TEACHER, "Algebra vocab", "algebra", "Draft: not shared with a class yet.", days_old=1)
    DB["links"] += [{"set_id": cells, "course_id": 1}, {"set_id": photo, "course_id": 1},
                    {"set_id": ww2, "course_id": 2}]

    # Sets by other owners
    chem = _set(OTHER_TEACHER, "Chemistry basics", "chemistry", "Atoms and bonding.")
    DB["links"].append({"set_id": chem, "course_id": 4})
    _set("student-maya", "Spanish basics", "spanish", "My own vocab list.", kind="manual")

    # Cell organelles, due soon
    a1 = _study_assignment(cells, 1, "Cell organelles: master the terms", 3, ["learn", "test"],
                           instructions="Finish Learn, then score 80% or more on a practice test.")
    plan = {"student-maya": (1, 3, 95), "student-leo": (1, 3, 88), "student-priya": (1, 3, 70),
            "student-sam": (0.6, 2, None), "student-ava": (0.3, 1, None), "student-noah": (0, 0, None)}
    for s, (share, mastery, score) in plan.items():
        _progress(s, cells, share, mastery, rng)
        if score is not None:
            _attempt(s, cells, score, 1)

    # Photosynthesis, flashcards, already overdue
    a2 = _study_assignment(photo, 1, "Photosynthesis flashcards", -1, ["flashcards"])
    for s, share in {"student-maya": 1, "student-leo": 1, "student-sam": 0.5,
                     "student-zoe": 0.2}.items():
        _progress(s, photo, share, 1, rng, days_ago=2)

    # WW2, only some students
    a3 = _study_assignment(ww2, 2, "WW2 vocab before the essay", 7, ["flashcards", "learn"],
                           student_ids=["student-priya", "student-sam", "student-ava", "student-zoe"])
    _progress("student-priya", ww2, 1, 3, rng)
    _progress("student-ava", ww2, 0.4, 2, rng)

    # Other teacher's assignment
    a4 = _study_assignment(chem, 4, "Bonding terms", 5, ["learn"])
    _progress("student-maya", chem, 0.5, 2, rng)
    for a in (a1, a2, a3, a4):
        _sync(a)

    # Teacher streak and due cards
    for day in range(4):
        DB["sessions"].append({"user_id": TEACHER, "set_id": cells, "mode": "flashcards",
                               "answered": 10, "correct": 8, "started_at": _at(-day, -1)})
    _progress(TEACHER, cells, 0.6, 2, rng)
    _progress("student-maya", cells, 0, 0, rng)

    # Plans with a level path
    _plan("student-maya", "Cells unit test", 1)
    _plan(TEACHER, "Cells unit test", 1)


# Study plan, two levels done
def _plan(user: str, title: str, course_id: int) -> None:
    from datetime import date

    today = date.today()
    cards = [{"front": t, "back": d} for t, d, *_ in TOPICS["cell"][:8]]
    questions = [{"question": f"What does the {t.lower()} do?", "choices": [d, "Stores fat",
                  "Makes bone", "Carries oxygen"], "answer": 0} for t, d, *_ in TOPICS["cell"][:4]]
    # Matches the mixed level modes
    sessions = [
        {"title": "Meet the organelles", "mode": "learn", "tasks": ["Learn the first 4 parts"]},
        {"title": "Name that part", "mode": "flashcards",
         "tasks": ["Flip all 8 cards once", "Star the ones you miss"]},
        {"title": "Energy makers", "mode": "learn", "tasks": ["Mitochondria and chloroplasts"]},
        {"title": "Quick check", "mode": "test", "tasks": ["Score 70% or more"]},
        {"title": "Membranes and transport", "mode": "flashcards",
         "tasks": ["Review starred cards", "Explain diffusion out loud"]},
        {"title": "Second check", "mode": "test", "tasks": ["Redo what you missed last time"]},
        {"title": "Starred cards", "mode": "flashcards", "tasks": ["Only the starred ones"]},
        {"title": "Full practice test", "mode": "test", "tasks": ["Score 85% or more"]},
    ]
    DB["plans"].append({
        "id": backend.next_id("plans"), "user_id": user, "title": title, "topic": "Cells",
        "kind": "test", "start_date": (today - timedelta(days=4)).isoformat(),
        "due_date": (today + timedelta(days=9)).isoformat(), "days_per_week": 4,
        "minutes": 25, "pace": "steady", "modes": ["flashcards", "learn", "test"],
        "course_id": course_id, "progress": {"done": [0, 1]},
        "materials": {"summary": "Eight short levels from first look to a full practice test.",
                      "sessions": sessions, "flashcards": cards, "practice_test": questions},
        "created_at": _at(-4),
    })
